# DYNK Agent — Phase 1

A privacy-first, locally-hosted AI shopping and ordering agent powered by Groq (Llama 3.3 70B).

## Quick Start

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure your Groq API key
Copy the example and add your key:
```bash
cp .env.example .env
# Edit .env and set GROQ_API_KEY=gsk_...
```
Or enter your key in the setup screen that appears on first launch.

Get a free key at https://console.groq.com (no credit card required).

### 3. Run
```bash
python main.py
```
Then open http://localhost:8000

## File Structure
```
dynk-agent/
├── main.py              — FastAPI server + API routes
├── agent/
│   ├── core.py          — Orchestrator (routing, shopping logic)
│   ├── llm.py           — Groq client, conversation sessions
│   ├── memory.py        — SQLite persistence layer
│   ├── browser.py       — Playwright stub (Phase 1: mock data)
│   └── payments.py      — Encrypted card vault (Fernet)
├── ui/
│   ├── index.html       — Chat interface
│   ├── settings.html    — Settings + card management
│   └── static/
│       ├── style.css    — Dark glassmorphism theme
│       └── app.js       — Frontend logic
├── config/
│   └── settings.json    — Default preferences
└── db/                  — Created at runtime (SQLite + key file)
```

## Phase 1 Status
- [x] Groq LLM integration (Llama 3.3 70B)
- [x] Polished dark chat UI
- [x] Product option cards (3-up comparison)
- [x] Mock product search (realistic data)
- [x] Order placement simulation
- [x] Purchase history (SQLite)
- [x] Encrypted card storage (Fernet + machine ID)
- [x] Settings page with privacy toggles
- [x] Spending limits
- [ ] Real Playwright browser automation (Phase 2)
- [ ] Real retailer scraping (Phase 2)
- [ ] Real payment processing (Phase 2)
