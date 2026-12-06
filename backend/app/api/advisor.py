import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AdvisorMessage
from app.db.session import get_db
from app.services import advisor
from app.services.llm import LLMNotConfiguredError, get_driver, provider_status

router = APIRouter(prefix="/api/advisor", tags=["advisor"])


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


@router.post("/chat")
async def chat(payload: ChatIn, db: Session = Depends(get_db)):
    """SSE stream of advisor events: tool / delta / done / error."""
    try:
        driver = get_driver()
    except LLMNotConfiguredError as exc:
        detail = str(exc)  # the except-variable is cleared before the generator runs

        async def not_configured():
            yield _sse({"type": "error", "message": f"Advisor not configured: {detail}"})

        return StreamingResponse(not_configured(), media_type="text/event-stream")

    async def stream():
        async for event in advisor.run_chat(
            db, payload.message, conversation_id=payload.conversation_id, driver=driver
        ):
            yield _sse(event)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/conversations/{conversation_id}")
def conversation_history(conversation_id: str, db: Session = Depends(get_db)):
    rows = db.scalars(
        select(AdvisorMessage)
        .where(AdvisorMessage.conversation_id == conversation_id)
        .order_by(AdvisorMessage.id)
    ).all()
    return [
        {
            "role": r.role,
            "content": r.content,
            "tool_payload": r.tool_payload,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.get("/status")
def status():
    return provider_status()
