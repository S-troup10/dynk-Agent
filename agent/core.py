"""
DYNK Agent - Core Orchestrator
Decides routing (shopping vs conversation), coordinates LLM + browser + memory.
"""

import json
import logging
import re
from typing import Optional

from agent import llm, memory, payments
from agent.browser import browser_agent
from agent import recommendations

logger = logging.getLogger("dynk.core")

# Keywords that strongly suggest shopping intent
SHOPPING_KEYWORDS = [
    "buy", "purchase", "order", "get me", "find me", "shop", "price",
    "how much", "cheap", "best deal", "recommend", "suggestion", "looking for",
    "i need", "i want", "search for", "compare", "reviews", "product",
    "delivery", "shipping", "amazon", "walmart", "best buy", "target",
]

CONFIRM_KEYWORDS = [
    "yes", "confirm", "go ahead", "do it", "proceed", "place order",
    "buy it", "buy that", "purchase", "ok", "okay", "sure", "let's go",
    "yep", "yeah", "absolutely",
]

CANCEL_KEYWORDS = [
    "no", "cancel", "stop", "nevermind", "never mind", "don't", "forget it",
    "abort", "nope", "not now",
]


def _has_shopping_intent(message: str) -> bool:
    msg_lower = message.lower()
    return any(kw in msg_lower for kw in SHOPPING_KEYWORDS)


def _has_confirm_intent(message: str, session: llm.ConversationSession) -> bool:
    if not session.get_pending_options():
        return False
    msg_lower = message.lower().strip()
    # Short affirmative message when options are pending
    if len(msg_lower.split()) <= 5:
        return any(kw in msg_lower for kw in CONFIRM_KEYWORDS)
    return False


def _has_cancel_intent(message: str, session: llm.ConversationSession) -> bool:
    if not session.get_pending_options():
        return False
    msg_lower = message.lower().strip()
    if len(msg_lower.split()) <= 5:
        return any(kw in msg_lower for kw in CANCEL_KEYWORDS)
    return False


def _extract_option_index(message: str) -> int:
    """Try to extract which option (1, 2, 3) the user is referring to."""
    msg_lower = message.lower()

    # "option 2", "number 2", "the second one"
    ordinals = {"first": 0, "second": 1, "third": 2, "1st": 0, "2nd": 1, "3rd": 2}
    for word, idx in ordinals.items():
        if word in msg_lower:
            return idx

    # Bare digit
    match = re.search(r"\b([123])\b", message)
    if match:
        return int(match.group(1)) - 1

    return 0  # Default to first option


async def process_message(
    user_message: str,
    session_id: str = "default",
) -> dict:
    """
    Main entry point. Takes a raw user message and returns a structured
    response dict ready to be serialised as JSON for the frontend.

    Response shape:
    {
        "type": "conversation" | "shopping" | "order_confirmed" | "order_cancelled" | "error",
        "message": str,
        "options": [...] | None,      # Product cards (type=shopping)
        "order_result": {...} | None, # Order confirmation (type=order_confirmed)
        "needs_setup": bool,          # True if API key missing
    }
    """
    session = llm.get_session(session_id)

    # ── Handle confirmation / cancellation of pending order ───────────────────
    if _has_cancel_intent(user_message, session):
        session.set_pending_options([])
        return {
            "type": "order_cancelled",
            "message": "No problem! I've cancelled that. Let me know if there's anything else I can help you find.",
            "options": None,
        }

    if _has_confirm_intent(user_message, session):
        option_index = _extract_option_index(user_message)
        options = session.get_pending_options()

        if option_index >= len(options):
            option_index = 0

        selected = options[option_index]

        # Get default payment method for mock processing
        cards = payments.get_cards()
        payment = cards[0] if cards else {"label": "Demo Card", "last4": "0000"}

        # Place order (stub)
        order_result = await browser_agent.place_order(selected, payment)

        if order_result.get("success"):
            # Save to history
            if memory.get_preference("remember_purchases", True):
                memory.save_purchase(
                    query=selected.get("name", "Unknown"),
                    item=selected.get("name", "Unknown"),
                    retailer=selected.get("retailer", "Unknown"),
                    price=selected.get("price", 0.0),
                    status="placed",
                    metadata={
                        "order_id": order_result.get("order_id"),
                        "delivery": selected.get("delivery"),
                    },
                )

            # Re-analyse all patterns from updated history
            if memory.get_preference("learn_patterns", True):
                try:
                    recommendations.analyse_purchase_history()
                except Exception as e:
                    logger.warning(f"Pattern analysis failed: {e}")

        session.set_pending_options([])

        message = (
            f"Done! {order_result.get('message', 'Order placed.')}\n\n"
            f"**Order ID:** {order_result.get('order_id', 'N/A')}\n"
            f"**Estimated delivery:** {order_result.get('estimated_delivery', 'TBD')}"
        )

        return {
            "type": "order_confirmed",
            "message": message,
            "order_result": order_result,
            "options": None,
        }

    # ── Ask the LLM for intent classification + response ─────────────────────
    # Inject habit context so the LLM can give personalised advice
    habit_context = recommendations.get_context_for_llm()
    llm_response = await llm.chat(
        user_message, session_id=session_id,
        extra_context=habit_context if habit_context else None,
    )

    # Propagate API setup requirement
    if llm_response.get("needs_setup"):
        return llm_response

    action = llm_response.get("action")
    response_type = llm_response.get("type", "conversation")

    # ── Shopping intent → search for products ─────────────────────────────────
    if response_type == "shopping" and action == "search":
        query = llm_response.get("query") or _extract_query_from_message(user_message)

        try:
            results = await browser_agent.search_product(query, max_results=3)
        except Exception as e:
            logger.error(f"Product search failed: {e}")
            results = _fallback_results(query)

        session.set_pending_options(results)

        thinking = llm_response.get("thinking", "")
        base_message = llm_response.get("message", f"I found some great options for **{query}**! Here's what I recommend:")

        return {
            "type": "shopping",
            "message": base_message,
            "thinking": thinking,
            "options": results,
            "query": query,
        }

    # ── Confirm order action from LLM ─────────────────────────────────────────
    if response_type == "shopping" and action == "confirm_order":
        # Handled above via keyword detection; if LLM explicitly wants to confirm
        # re-route through the confirm flow
        option_index = llm_response.get("selected_option_index", 0)
        options = session.get_pending_options()
        if options:
            msg_override = f"confirm option {option_index + 1}"
            return await process_message(msg_override, session_id)

    # ── Regular conversation ───────────────────────────────────────────────────
    return {
        "type": "conversation",
        "message": llm_response.get("message", "I'm here to help! What are you looking for today?"),
        "options": None,
    }


def _extract_query_from_message(message: str) -> str:
    """Fallback query extractor when LLM doesn't provide one."""
    # Remove common filler phrases
    fillers = [
        "can you find me", "find me", "i need", "i want", "buy me",
        "get me", "search for", "look for", "order", "purchase",
        "looking for", "recommend", "suggest",
    ]
    query = message.lower()
    for filler in fillers:
        query = query.replace(filler, "").strip()
    # Capitalise and trim
    return query.strip().title() or message


def _fallback_results(query: str) -> list[dict]:
    """Return minimal mock results if browser search fails."""
    return [
        {
            "name": f"{query.title()} - Top Pick",
            "retailer": "Amazon",
            "price": 49.99,
            "price_formatted": "$49.99",
            "rating": 4.4,
            "reviews": 1500,
            "delivery": "Free 2-day delivery",
            "in_stock": True,
            "pros": ["Popular choice", "Fast shipping"],
            "cons": ["Limited availability"],
            "image_placeholder": "📦",
            "badge": "Recommended",
        }
    ]


async def get_history() -> list[dict]:
    return memory.get_purchase_history()


async def get_settings() -> dict:
    """Load settings from config file, merging DB preferences on top."""
    import os
    settings_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "config", "settings.json"
    )
    try:
        with open(settings_path) as f:
            settings = json.load(f)
    except Exception:
        settings = {}

    db_prefs = memory.get_all_preferences()
    # Merge flat DB preferences into the settings dict
    for key, value in db_prefs.items():
        keys = key.split(".")
        target = settings
        for k in keys[:-1]:
            target = target.setdefault(k, {})
        target[keys[-1]] = value

    return settings


async def save_settings(updates: dict):
    """Persist settings. Writes flat keys to DB and also updates the JSON file."""
    import os
    settings_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "config", "settings.json"
    )
    try:
        with open(settings_path) as f:
            settings = json.load(f)
    except Exception:
        settings = {}

    # Deep merge
    def deep_merge(base: dict, overlay: dict):
        for k, v in overlay.items():
            if isinstance(v, dict) and isinstance(base.get(k), dict):
                deep_merge(base[k], v)
            else:
                base[k] = v

    deep_merge(settings, updates)

    with open(settings_path, "w") as f:
        json.dump(settings, f, indent=2)

    # Also persist flat keys to DB for quick lookup
    def flatten(d: dict, prefix: str = "") -> dict:
        result = {}
        for k, v in d.items():
            full_key = f"{prefix}.{k}" if prefix else k
            if isinstance(v, dict):
                result.update(flatten(v, full_key))
            else:
                result[full_key] = v
        return result

    for key, value in flatten(updates).items():
        memory.set_preference(key, value)
