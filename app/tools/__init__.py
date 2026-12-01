"""Tools track (Jai Surya): laptop control, calendar, Gmail, reminders, WhatsApp, weather, ...

Contract 3 (docs/ARCHITECTURE.md): one module per area, each with

    def get_tools() -> list[Tool]        # Tool from app.agents.base

tests/test_tools_contract.py checks every module here automatically (app/tools/contract.py).
Tools that need to phone someone use the voice layer (Contract 2):

    from app.voice.calls import OutboundRequest
    from app.voice.container import get_container
    rec = await get_container().outbound.place_call(OutboundRequest(...))
"""
