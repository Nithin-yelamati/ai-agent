"""HTTP + WebSocket endpoints for the voice layer.

Twilio console -> your phone number -> Voice:
    "A call comes in"  -> POST {PUBLIC_BASE_URL}/voice/incoming
    "Call status"      -> POST {PUBLIC_BASE_URL}/voice/status
"""

from __future__ import annotations

import hmac
import json
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel

from app.voice.calls import TERMINAL, OutboundRequest
from app.voice.container import VoiceContainer, get_container
from app.voice.live import StreamDone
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
    # compare_digest: the time taken never hints how much of a guessed key was right
    if not c.settings.api_key or not hmac.compare_digest(x_api_key.encode(), c.settings.api_key.encode()):
        raise HTTPException(status_code=401, detail="invalid API key")


# ---- Twilio webhooks -----------------------------------------------------

@router.post("/voice/incoming")
async def incoming(p: dict = Depends(twilio_params), c: VoiceContainer = Depends(get_container)):
    call_id = await c.register_inbound(p["CallSid"], p.get("From", ""), p.get("To", ""))
    return _xml(await c.answer_inbound(call_id))


@router.post("/voice/dial-result")
async def dial_result(cid: str, p: dict = Depends(twilio_params), c: VoiceContainer = Depends(get_container)):
    """Twilio reports how ringing the owner went: completed | busy | no-answer | failed | canceled."""
    return _xml(await c.after_dial(cid, p.get("DialCallStatus", "")))


@router.post("/voice/answer")
async def answer(cid: str, p: dict = Depends(twilio_params), c: VoiceContainer = Depends(get_container)):
    await c.store.update_call(cid, twilio_sid=p.get("CallSid"))
    return _xml(await c.answer(cid))


@router.post("/voice/simple/turn")
async def simple_turn(
    cid: str, silent: int = 0, p: dict = Depends(twilio_params),
    c: VoiceContainer = Depends(get_container),
):
    # keypad digits (PIN) arrive as Digits, speech as SpeechResult
    return _xml(await c.simple.turn(cid, p.get("SpeechResult") or p.get("Digits"), silent))


@router.post("/voice/simple/reply")
async def simple_reply(cid: str, p: dict = Depends(twilio_params), c: VoiceContainer = Depends(get_container)):
    # after a filler ("సరే..."), Twilio comes back here for the answer itself
    return _xml(await c.simple.reply(cid))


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
    session = c.new_stream_session(send=lambda m: ws.send_text(json.dumps(m)))
    try:
        while True:
            await session.handle(json.loads(await ws.receive_text()))
    except WebSocketDisconnect:
        pass
    except StreamDone:  # Gemini Live couldn't start: Twilio's <Redirect> carries the call on
        await ws.close()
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


# ---- Busy mode + messages (frontend / laptop) -----------------------------

class OwnerStatusIn(BaseModel):
    busy: bool
    minutes: float | None = None  # busy for this long; omit = until switched off
    note: str = ""


def _status_out(status) -> dict:
    return {"busy": status.is_busy(), "until": status.until, "note": status.note}


@router.get("/owner/status", dependencies=[Depends(require_api_key)])
async def get_owner_status(c: VoiceContainer = Depends(get_container)):
    return _status_out(await c.availability.get())


@router.put("/owner/status", dependencies=[Depends(require_api_key)])
async def set_owner_status(body: OwnerStatusIn, c: VoiceContainer = Depends(get_container)):
    return _status_out(await c.availability.set(body.busy, body.minutes, body.note))


@router.get("/messages", dependencies=[Depends(require_api_key)])
async def list_messages(limit: int = 20, c: VoiceContainer = Depends(get_container)):
    """Messages the assistant took, newest first."""
    recs = await c.store.list_calls("message", limit=max(1, min(limit, 100)))
    return [
        {
            "call_id": r.call_id,
            "from": r.from_number,
            "at": r.created_at,
            "summary": (r.result or {}).get("summary"),
            "message": (r.result or {}).get("data", {}).get("message"),
            "status": r.status,
        }
        for r in recs
    ]
