"""Minimal async Twilio REST client (calls + SMS) over httpx."""

from __future__ import annotations

from typing import Protocol

_API = "https://api.twilio.com/2010-04-01/Accounts/{sid}"


class Telephony(Protocol):
    async def create_call(
        self, to: str, *, url: str | None = None, twiml: str | None = None,
        status_callback: str | None = None,
    ) -> str: ...
    async def hangup(self, twilio_sid: str) -> None: ...
    async def send_sms(self, to: str, body: str) -> None: ...


class TwilioRest:
    def __init__(self, account_sid: str, auth_token: str, from_number: str, client=None) -> None:
        self._base = _API.format(sid=account_sid)
        self._auth = (account_sid, auth_token)
        self._from = from_number
        self._client = client

    def _http(self):
        if self._client is None:
            import httpx

            self._client = httpx.AsyncClient(timeout=15.0)
        return self._client

    async def _post(self, path: str, data: dict) -> dict:
        resp = await self._http().post(f"{self._base}{path}", data=data, auth=self._auth)
        resp.raise_for_status()
        return resp.json()

    async def create_call(
        self, to: str, *, url: str | None = None, twiml: str | None = None,
        status_callback: str | None = None,
    ) -> str:
        data: dict[str, str] = {"To": to, "From": self._from}
        if url:
            data["Url"] = url
        if twiml:
            data["Twiml"] = twiml
        if status_callback:
            data["StatusCallback"] = status_callback
            data["StatusCallbackMethod"] = "POST"
            data["StatusCallbackEvent"] = "completed"
        return (await self._post("/Calls.json", data))["sid"]

    async def hangup(self, twilio_sid: str) -> None:
        await self._post(f"/Calls/{twilio_sid}.json", {"Status": "completed"})

    async def send_sms(self, to: str, body: str) -> None:
        await self._post("/Messages.json", {"To": to, "From": self._from, "Body": body[:1500]})
