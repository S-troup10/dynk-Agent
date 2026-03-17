"""
DYNK Agent - FastAPI Entry Point
Serves the UI and exposes the REST API for the frontend.
"""

import os
import json
import logging
import uuid
from contextlib import asynccontextmanager
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# Load .env before importing agent modules so GROQ_API_KEY is available
load_dotenv()

from agent import memory, llm, payments, accounts, recommendations
from agent.core import process_message, get_history, get_settings, save_settings
from agent.browser import browser_agent

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(name)s  %(levelname)s  %(message)s",
)
logger = logging.getLogger("dynk.main")

UI_DIR = os.path.join(os.path.dirname(__file__), "ui")
STATIC_DIR = os.path.join(UI_DIR, "static")


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("DYNK Agent starting up...")
    memory.init_db()
    logger.info("Database initialised")
    await browser_agent.start()
    logger.info("Browser agent ready")
    logger.info("DYNK Agent is live at http://localhost:8000")
    yield
    logger.info("DYNK Agent shutting down...")
    await browser_agent.stop()


app = FastAPI(
    title="DYNK Agent",
    description="Privacy-first locally-hosted AI shopping agent",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static assets
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ── Request / Response models ─────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None


class SettingsUpdate(BaseModel):
    settings: dict


class ApiKeyRequest(BaseModel):
    api_key: str


class AddCardRequest(BaseModel):
    label: str
    number: str
    expiry: str
    cvv: str
    card_type: Optional[str] = "Visa"
    make_default: Optional[bool] = False


class AccountRequest(BaseModel):
    site: str
    email: str
    password: str


# ── UI Routes ─────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def serve_index():
    path = os.path.join(UI_DIR, "index.html")
    with open(path, encoding="utf-8") as f:
        return HTMLResponse(f.read())


@app.get("/settings", response_class=HTMLResponse)
async def serve_settings():
    path = os.path.join(UI_DIR, "settings.html")
    with open(path, encoding="utf-8") as f:
        return HTMLResponse(f.read())


# ── API Routes ────────────────────────────────────────────────────────────────

@app.get("/api/status")
async def status():
    return {
        "status": "ok",
        "api_key_configured": llm.is_api_key_configured(),
        "agent_name": "DYNK",
    }


@app.post("/api/chat")
async def chat_endpoint(req: ChatRequest):
    session_id = req.session_id or str(uuid.uuid4())
    try:
        response = await process_message(req.message, session_id=session_id)
        response["session_id"] = session_id
        return JSONResponse(content=response)
    except Exception as e:
        logger.exception("Error processing chat message")
        return JSONResponse(
            status_code=500,
            content={"type": "error", "message": f"Internal error: {str(e)}"},
        )


@app.get("/api/history")
async def history_endpoint():
    try:
        items = await get_history()
        return {"history": items}
    except Exception as e:
        logger.exception("Error fetching history")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/settings")
async def get_settings_endpoint():
    try:
        settings = await get_settings()
        return settings
    except Exception as e:
        logger.exception("Error fetching settings")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/settings")
async def update_settings_endpoint(req: SettingsUpdate):
    try:
        await save_settings(req.settings)
        return {"success": True, "message": "Settings saved"}
    except Exception as e:
        logger.exception("Error saving settings")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/setup/api-key")
async def save_api_key_endpoint(req: ApiKeyRequest):
    key = req.api_key.strip()
    if not key or len(key) < 10:
        raise HTTPException(status_code=400, detail="Invalid API key")
    try:
        await llm.save_api_key(key)
        return {"success": True, "message": "API key saved. DYNK is ready!"}
    except Exception as e:
        logger.exception("Error saving API key")
        raise HTTPException(status_code=500, detail=str(e))


# ── Payment Routes ────────────────────────────────────────────────────────────

@app.get("/api/payments")
async def list_cards():
    try:
        cards = payments.get_cards()
        return {"cards": cards}
    except Exception as e:
        logger.exception("Error listing cards")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/payments")
async def add_card(req: AddCardRequest):
    try:
        card = payments.add_card(
            label=req.label,
            number=req.number,
            expiry=req.expiry,
            cvv=req.cvv,
            card_type=req.card_type or "Visa",
            make_default=req.make_default or False,
        )
        return {"success": True, "card": card}
    except Exception as e:
        logger.exception("Error adding card")
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/payments/{payment_id}")
async def delete_card(payment_id: int):
    try:
        payments.remove_card(payment_id)
        return {"success": True}
    except Exception as e:
        logger.exception("Error deleting card")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/payments/{payment_id}/default")
async def set_default_card(payment_id: int):
    try:
        payments.set_default_card(payment_id)
        return {"success": True}
    except Exception as e:
        logger.exception("Error setting default card")
        raise HTTPException(status_code=500, detail=str(e))


# ── Accounts Routes ───────────────────────────────────────────────────────────

@app.get("/api/accounts")
async def list_accounts():
    try:
        sites = accounts.list_accounts()
        return {"accounts": [{"site": s} for s in sites]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/accounts")
async def save_account(req: AccountRequest):
    try:
        accounts.save_account(req.site, req.email, req.password)
        return {"success": True, "message": f"Account for {req.site} saved."}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/accounts/{site}")
async def delete_account(site: str):
    try:
        accounts.delete_account(site)
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── History Routes ────────────────────────────────────────────────────────────

@app.get("/history", response_class=HTMLResponse)
async def serve_history():
    path = os.path.join(UI_DIR, "history.html")
    with open(path, encoding="utf-8") as f:
        return HTMLResponse(f.read())


@app.delete("/api/history/{purchase_id}")
async def delete_purchase(purchase_id: int):
    try:
        memory.delete_purchase(purchase_id)
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/history")
async def clear_all_history():
    try:
        memory.delete_all_purchases()
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/history/stats")
async def purchase_stats():
    try:
        return memory.get_purchase_stats()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── Recommendations Routes ─────────────────────────────────────────────────────

@app.get("/api/suggestions")
async def get_suggestions():
    try:
        suggestions = recommendations.get_proactive_suggestions()
        return {"suggestions": suggestions}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/analyse")
async def run_analysis():
    try:
        patterns = recommendations.analyse_purchase_history()
        return {"patterns": len(patterns), "success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/patterns")
async def get_patterns():
    try:
        patterns = memory.get_patterns()
        return {"patterns": patterns}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False, log_level="info")
