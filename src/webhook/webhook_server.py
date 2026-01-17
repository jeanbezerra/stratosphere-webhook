from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
import uvicorn

# ======================================================================
# API
# ======================================================================
app = FastAPI(
    title="Tech4 Webhook Receiver",
    version="1.0.0",
    description=(
        "Webhook para receber callbacks da Tech4.ai (Conversation Management) e "
        "expor endpoints simples para validação E2E via Locust."
    ),
)

# ======================================================================
# In-memory store (troque por Redis depois)
# Key: session_id
# Value: último evento recebido
# ======================================================================
WEBHOOK_STORE: Dict[str, Dict[str, Any]] = {}


# ======================================================================
# Models (ajudam no Swagger / clareza)
# ======================================================================
class Tech4Text(BaseModel):
    body: Optional[str] = None


class Tech4ContentItem(BaseModel):
    type: str
    text: Optional[Tech4Text] = None


class Tech4Response(BaseModel):
    content: List[Tech4ContentItem] = Field(default_factory=list)


class Tech4WebhookPayload(BaseModel):
    session_id: str
    status: Optional[str] = None
    response: Optional[Tech4Response] = None
    metadata: Optional[Dict[str, Any]] = None


class StoredWebhookEvent(BaseModel):
    session_id: str
    text: str = ""
    received_at: str
    raw: Dict[str, Any]


# ======================================================================
# Helpers
# ======================================================================
def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def extract_text(payload: Dict[str, Any]) -> str:
    """
    Extrai texto da estrutura:
    payload.response.content[] -> itens type='text' -> text.body
    """
    response = payload.get("response") or {}
    content = response.get("content") or []
    texts: List[str] = []

    for item in content:
        if (item or {}).get("type") == "text":
            body = ((item or {}).get("text") or {}).get("body")
            if body:
                texts.append(body)

    return " ".join(texts)


def get_latest_event_or_404(session_id: str) -> Dict[str, Any]:
    data = WEBHOOK_STORE.get(session_id)
    if not data:
        raise HTTPException(status_code=404, detail="session_id not found")
    return data


# ======================================================================
# Home (página principal)
# ======================================================================
@app.get("/", tags=["Docs"], include_in_schema=False)
async def home():
    """
    Página principal com "documentação humana" e links úteis.
    (A doc técnica completa continua em /docs)
    """
    return {
        "service": "tech4-webhook-receiver",
        "now_utc": utc_now_iso(),
        "endpoints": {
            "POST /webhooks/tech4": "Endpoint que a Tech4 chama (webhook_url)",
            "GET  /sessions/{session_id}/latest": "Último evento recebido (para Locust)",
            "GET  /health": "Healthcheck",
            "GET  /docs": "Swagger UI",
            "GET  /redoc": "ReDoc",
        },
        "example_webhook_url": "https://SEU_HOST/webhooks/tech4",
        "locust_example_poll": "GET https://SEU_HOST/sessions/{session_id}/latest",
    }


# ======================================================================
# Healthcheck
# ======================================================================
@app.get("/health", tags=["Ops"])
async def health():
    return {"status": "up", "now_utc": utc_now_iso()}


# ======================================================================
# Webhook (Tech4 -> você)
# ======================================================================
@app.post("/webhooks/tech4", tags=["Tech4 Webhook"], summary="Recebe callback da Tech4")
async def tech4_webhook(payload: Tech4WebhookPayload, request: Request):
    """
    Tech4 chama este endpoint. Você configura no open_conversation:

    {
      "config": {
        "webhook_url": "https://SEU_HOST/webhooks/tech4"
      }
    }
    """
    raw = await request.json()
    text = extract_text(raw)

    stored = StoredWebhookEvent(
        session_id=payload.session_id,
        text=text,
        raw=raw,
        received_at=utc_now_iso(),
    ).model_dump()

    WEBHOOK_STORE[payload.session_id] = stored

    # Log bem explícito
    print(f"[TECH4_WEBHOOK] session_id={payload.session_id} | text={text}")

    # Responder rápido (200 OK)
    return {"status": "ok"}


# ======================================================================
# Sessões (para Locust / debug)
# ======================================================================
@app.get(
    "/sessions/{session_id}/latest",
    tags=["Sessions"],
    summary="Retorna o último evento recebido para a session_id",
)
async def get_latest_session_event(session_id: str):
    """
    Usado pelo Locust para validar critério de sucesso:
    - Aguardar até o texto conter 'transferência para corretor', etc.
    """
    return get_latest_event_or_404(session_id)


@app.delete(
    "/sessions/{session_id}",
    tags=["Sessions"],
    summary="Apaga a sessão do store (útil em testes)",
)
async def delete_session(session_id: str):
    if session_id in WEBHOOK_STORE:
        del WEBHOOK_STORE[session_id]
        return {"status": "deleted", "session_id": session_id}
    raise HTTPException(status_code=404, detail="session_id not found")


@app.get(
    "/sessions",
    tags=["Sessions"],
    summary="Lista session_ids armazenadas (debug)",
)
async def list_sessions(limit: int = 50):
    keys = list(WEBHOOK_STORE.keys())[: max(1, min(limit, 500))]
    return {"count": len(keys), "session_ids": keys}


# ======================================================================
# Main (dev)
# ======================================================================
if __name__ == "__main__":
    uvicorn.run(
        "webhook_server:app",
        host="0.0.0.0",
        port=8080,
        reload=True,
    )