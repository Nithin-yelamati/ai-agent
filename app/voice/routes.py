"""HTTP + WebSocket endpoints for the voice layer.

Twilio console -> your phone number -> Voice:
    "A call comes in"  -> POST {PUBLIC_BASE_URL}/voice/incoming
    "Call status"      -> POST {PUBLIC_BASE_URL}/voice/status
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel

from app.voice.calls import TERMINAL, OutboundRequest
from app.voice.container import VoiceContainer, get_container
from app.voice.security import is_valid_twilio_request

log = logging.getLogger(__name__)

router = APIRouter()


def _xml(body: str) -> Response:
    return Response(content=body, media_type="application/xml")


async def twilio_params(request: Request, c: VoiceContainer = Depends(get_container)) -> dict:
    """Parse the webhook form and reject requests not signed by Twilio."""
    params = {k: str(v) for k, v in (await request.form()).items()}
    if c.settings.validate_twilio_signature:
        url = c.settings.public_base_url + request.url.path
        if request.url.query:
            url += "?" + request.url.query
        sig = request.headers.get("X-Twilio-Signature")
        if not is_valid_twilio_request(c.settings.twilio_auth_token, url, params, sig):
            raise HTTPException(status_code=403, detail="invalid Twilio signature")
    return params


def require_api_key(x_api_key: str = Header(default=""), c: VoiceContainer = Depends(get_container)) -> None:
    if not c.settings.api_key or x_api_key != c.settings.api_key:
        raise HTTPException(status_code=401, detail="invalid API key")


# ---- Twilio webhooks -----------------------------------------------------

@router.post("/voice/incoming")
async def incoming(p: dict = Depends(twilio_params), c: VoiceContainer = Depends(get_container)):
    call_id = await c.register_inbound(p["CallSid"], p.get("From", ""), p.get("To", ""))
    return _xml(await c.answer(call_id))


@router.post("/voice/answer")
async def answer(cid: str, p: dict = Depends(twilio_params), c: VoiceContainer = Depends(get_container)):
    await c.store.update_call(cid, twilio_sid=p.get("CallSid"))
    return _xml(await c.answer(cid))


@router.post("/voice/simple/turn")
async def simple_turn(
    cid: str, silent: int = 0, p: dict = Depends(twilio_params),
    c: VoiceContainer = Depends(get_container),
):
    return _xml(await c.simple.turn(cid, p.get("SpeechResult"), silent))


@router.post("/voice/status")
async def status(
    p: dict = Depends(twilio_params), cid: str | None = None,
    c: VoiceContainer = Depends(get_container),
):
    call_id = cid or p.get("CallSid", "")
    call_status = p.get("CallStatus", "")
    if call_status in TERMINAL:
        await c.finalizer.finalize(call_id, call_status)
    else:
        await c.store.update_call(call_id, status=call_status)
    return Response(status_code=204)


@router.websocket("/voice/stream")
async def stream(ws: WebSocket):
    c = get_container()
    await ws.accept()
    session = c.new_realtime_session(send=lambda m: ws.send_text(json.dumps(m)))
    try:
        while True:
            await session.handle(json.loads(await ws.receive_text()))
    except WebSocketDisconnect:
        pass
    except PermissionError as exc:
        log.warning("rejected media stream: %s", exc)
        await ws.close(code=1008)
    finally:
        await session.close()


# ---- App API (used by the frontend and by tools) -------------------------

class OutboundCallIn(BaseModel):
    to: str
    task: str
    language: str | None = None
    report_to: str | None = None
    report_via: str = "sms"
    mode: str | None = None


@router.post("/calls", dependencies=[Depends(require_api_key)])
async def place_call(body: OutboundCallIn, c: VoiceContainer = Depends(get_container)):
    rec = await c.outbound.place_call(OutboundRequest(**body.model_dump()))
    return {"call_id": rec.call_id, "status": rec.status, "mode": rec.mode}


@router.get("/calls/{call_id}", dependencies=[Depends(require_api_key)])
async def get_call(call_id: str, c: VoiceContainer = Depends(get_container)):
    rec = await c.store.get_call(call_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="call not found")
    turns = await c.store.get_turns(call_id)
    return {"call": rec.__dict__, "transcript": [t.__dict__ for t in turns]}
