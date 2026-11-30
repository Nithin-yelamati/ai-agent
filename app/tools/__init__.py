"""Tools track (Jai Surya): calendar, Gmail, reminders, WhatsApp/SMS, search, weather.

Each tool follows the interface the Brain track defines. Tools that need to
phone someone should use the voice layer's outbound API:

    from app.voice.container import get_container
    call_id = await get_container().outbound.place_call(OutboundRequest(...))
"""
