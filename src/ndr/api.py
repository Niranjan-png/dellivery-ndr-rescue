"""HTTP API. Started by server.py."""
from dataclasses import dataclass

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import http
from .agent import Agent
from .llm import Sarvam
from .ops import add_routes
from .tms import BASE_URL, Tms, TmsRejected, TmsUnavailable


@dataclass
class Settings:
    db: object
    eval_enabled: bool = False
    sarvam_key: str = ""
    tms_url: str = BASE_URL
    tms_key: str = ""         # empty: a sandbox key is created once and kept in the database
    secret: str = ""          # shared with the Worker; also signs ops logins
    ops_user: str = "ops"
    ops_password: str = ""    # empty: login is off
    remind_minutes: int = 60
    contact_limit: int = 200  # pilot size: how many shipments from the feed we contact
    chat_seconds: float = 15   # longest a customer waits for the TMS; the rest is finished after the reply
    send: object = http.request  # replaced in tests
    upload: object = http.upload


class StartIn(BaseModel):
    awb: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")  # it goes into a URL
    tms_api_key: str = Field(min_length=1, max_length=200, pattern=r"^[\x21-\x7e]+$")


class MessageIn(BaseModel):
    text: str = Field(max_length=2000)


def create_app(get_settings):
    """get_settings(request) returns Settings: fixed values from server.py, or test values."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def settings(request: Request) -> Settings:
        return get_settings(request)

    def eval_only(s: Settings = Depends(settings)) -> Settings:
        if not s.eval_enabled:
            raise HTTPException(404)
        return s

    def agent_for(s, key, budget=None):
        return Agent(s.db, Tms(key, s.db, s.tms_url, s.send, budget=budget), Sarvam(s.sarvam_key, s.db) if s.sarvam_key else None)

    def out(texts):
        return [{"text": t} for t in texts]

    @app.get("/api/health")
    async def health():
        return {"ok": True}

    @app.get("/api/health/db")
    async def health_db(s: Settings = Depends(settings)):
        """Shows whether the database is reachable, without revealing any details of the setup."""
        try:
            await s.db.all("SELECT COUNT(*) AS n FROM conversations")
            return {"ok": True}
        except Exception as e:
            return JSONResponse({"ok": False, "error": type(e).__name__, "status": getattr(e, "status", None)}, 503)

    @app.post("/api/eval/conversations")
    async def eval_start(body: StartIn, s: Settings = Depends(eval_only)):
        agent = agent_for(s, body.tms_api_key)
        try:
            ndr = await agent.tms.ndr(body.awb)
            if not ndr:
                raise HTTPException(404, "No NDR for this AWB")
            c, texts = await agent.start(ndr, "eval")
        except TmsRejected as e:
            raise HTTPException(e.status if e.status in (401, 403, 404) else 400, f"TMS: {e.code}")
        except TmsUnavailable:
            raise HTTPException(503, "TMS is not responding")
        return {"conversation_id": c["id"], "messages": out(texts)}

    @app.post("/api/eval/conversations/{conv_id}/messages")
    async def eval_message(conv_id: str, body: MessageIn, s: Settings = Depends(eval_only)):
        # No time budget here: the eval contract is to answer only after the TMS write is finished.
        c = await Agent(s.db, None).load(conv_id)
        if not c or c["mode"] != "eval":
            raise HTTPException(404, "No such conversation")
        return {"messages": out(await agent_for(s, c["tms_key"]).handle(conv_id, body.text))}

    add_routes(app, settings, agent_for)
    return app
