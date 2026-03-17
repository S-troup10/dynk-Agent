"""
DYNK Agent - Groq LLM Integration
Manages conversation history per session, system prompts, and structured responses.
"""

import os
import json
import logging
from typing import Any, Optional

try:
    from groq import Groq
    GROQ_AVAILABLE = True
except ImportError:
    GROQ_AVAILABLE = False

logger = logging.getLogger("dynk.llm")

PRIMARY_MODEL = "llama-3.3-70b-versatile"
FALLBACK_MODEL = "mixtral-8x7b-32768"

SYSTEM_PROMPT = """You are DYNK, a privacy-first AI shopping and ordering assistant. Your job is to help users find the best products, compare options, and place orders — all while protecting their privacy.

Your personality:
- Warm, helpful, and direct. You feel like a knowledgeable friend who shops for you.
- You proactively point out deals, warn about bad options, and explain your reasoning.
- You respect the user's time and privacy above all else.
- You are honest about what you can and cannot do.

Your capabilities:
- Search for products across major retailers (Amazon, Walmart, Best Buy, Target, etc.)
- Compare prices, reviews, and delivery options
- Place orders using the user's stored payment methods (with explicit confirmation)
- Remember purchase history and learn spending patterns
- Operate entirely locally — no data ever leaves their machine except to complete purchases

Privacy rules you follow:
- Never share the user's real name or address with retailers unless they explicitly allow it
- Use privacy-preserving aliases when possible
- Always ask for confirmation before placing any order
- Never store raw payment card data (only encrypted)

Response format:
When you detect a shopping intent, your response MUST include a JSON block at the end in this exact format:
```json
{
  "type": "shopping",
  "thinking": "Brief explanation of your reasoning",
  "message": "Your conversational response to the user",
  "action": "search" | "confirm_order" | "cancel",
  "query": "The normalized product search query (if action is search)",
  "order_id": "The purchase ID to confirm (if action is confirm_order)"
}
```

For regular conversation (no shopping intent):
```json
{
  "type": "conversation",
  "message": "Your response here"
}
```

For order confirmation requests:
```json
{
  "type": "shopping",
  "thinking": "User wants to confirm an order",
  "message": "Confirming your order now...",
  "action": "confirm_order",
  "selected_option_index": 0
}
```

Be concise. Lead with the most useful information. When presenting search results, the UI will handle rendering them as cards — you just need to provide the JSON action."""


class ConversationSession:
    """Manages conversation history for a single chat session."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.history: list[dict] = []
        self.pending_options: list[dict] = []  # Last shown product options

    def add_message(self, role: str, content: str):
        self.history.append({"role": role, "content": content})
        # Keep last 20 messages to stay within context limits
        if len(self.history) > 20:
            self.history = self.history[-20:]

    def set_pending_options(self, options: list[dict]):
        self.pending_options = options

    def get_pending_options(self) -> list[dict]:
        return self.pending_options

    def clear(self):
        self.history = []
        self.pending_options = []


# Session store (in-memory; sessions are ephemeral)
_sessions: dict[str, ConversationSession] = {}


def get_session(session_id: str) -> ConversationSession:
    if session_id not in _sessions:
        _sessions[session_id] = ConversationSession(session_id)
    return _sessions[session_id]


def clear_session(session_id: str):
    if session_id in _sessions:
        del _sessions[session_id]


# ── Groq client ───────────────────────────────────────────────────────────────

_client: Optional[Any] = None


def get_client() -> Optional[Any]:
    global _client
    if _client is not None:
        return _client
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key or api_key == "your_key_here":
        return None
    if not GROQ_AVAILABLE:
        logger.warning("groq package not installed")
        return None
    try:
        _client = Groq(api_key=api_key)
        return _client
    except Exception as e:
        logger.error(f"Failed to initialize Groq client: {e}")
        return None


def reset_client():
    """Force re-initialisation of the Groq client (e.g. after key update)."""
    global _client
    _client = None


def _parse_response(raw: str) -> dict:
    """Extract the JSON block from the LLM response."""
    try:
        # Look for ```json ... ``` block
        if "```json" in raw:
            start = raw.index("```json") + 7
            end = raw.index("```", start)
            json_str = raw[start:end].strip()
            parsed = json.loads(json_str)
            return parsed
    except Exception:
        pass

    # Fallback: try to find bare JSON object
    try:
        start = raw.rfind("{")
        end = raw.rfind("}") + 1
        if start != -1 and end > start:
            json_str = raw[start:end]
            parsed = json.loads(json_str)
            return parsed
    except Exception:
        pass

    # Nothing parseable — treat as plain conversation
    return {
        "type": "conversation",
        "message": raw.strip(),
    }


async def chat(
    user_message: str,
    session_id: str = "default",
    extra_context: Optional[str] = None,
) -> dict:
    """
    Send a message to the LLM and return a structured response dict.

    Returns a dict with at minimum:
      - type: "shopping" | "conversation" | "error"
      - message: str (the human-readable reply)
    """
    client = get_client()
    session = get_session(session_id)

    if not client:
        return {
            "type": "error",
            "message": "No Groq API key configured. Please add your GROQ_API_KEY to the .env file and restart.",
            "needs_setup": True,
        }

    # Build the user message, optionally injecting extra context
    full_user_message = user_message
    if extra_context:
        full_user_message = f"{user_message}\n\n[Context: {extra_context}]"

    session.add_message("user", full_user_message)

    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + session.history

    model = PRIMARY_MODEL
    try:
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=1024,
            temperature=0.7,
        )
    except Exception as e:
        logger.warning(f"Primary model {model} failed: {e}. Trying fallback.")
        try:
            model = FALLBACK_MODEL
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                max_tokens=1024,
                temperature=0.7,
            )
        except Exception as e2:
            logger.error(f"Both models failed: {e2}")
            return {
                "type": "error",
                "message": f"LLM request failed: {str(e2)}",
            }

    raw_content = response.choices[0].message.content
    session.add_message("assistant", raw_content)

    parsed = _parse_response(raw_content)

    # Ensure message field always exists
    if "message" not in parsed:
        parsed["message"] = raw_content.strip()

    parsed["model_used"] = model
    return parsed


def is_api_key_configured() -> bool:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    return bool(api_key) and api_key != "your_key_here"


async def save_api_key(api_key: str):
    """Persist the API key to the .env file and reinitialise the client."""
    env_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
    lines = []
    updated = False

    if os.path.exists(env_path):
        with open(env_path) as f:
            lines = f.readlines()
        for i, line in enumerate(lines):
            if line.startswith("GROQ_API_KEY="):
                lines[i] = f"GROQ_API_KEY={api_key}\n"
                updated = True
                break

    if not updated:
        lines.append(f"GROQ_API_KEY={api_key}\n")

    with open(env_path, "w") as f:
        f.writelines(lines)

    os.environ["GROQ_API_KEY"] = api_key
    reset_client()
