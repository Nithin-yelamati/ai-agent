"""The remember tool never stores a password, PIN, OTP or card / Aadhaar number."""

import asyncio

import pytest

from app.brain.memory import holds_secret


@pytest.mark.parametrize("text", [
    "my bank PIN is 4321", "my wifi password is hunter2", "wifi password: Sunflower@99", "my UPI pin 123456",
    "my card is 4242 4242 4242 4242", "OTP 482913", "Aadhaar 2345 6789 0124", "netflix password = qwerty!",
])
def test_secrets_are_refused(text):
    assert holds_secret(text)


@pytest.mark.parametrize("text", [
    "my wifi password is on the fridge", "the password is written in my diary", "I prefer Telugu",
    "my sister's birthday is 3 May", "my PIN code is 500032", "my pincode is 500032",
    "Pin the window to the top", "my phone number is 9876543210", "my locker pin is the same as my birth year",
])
def test_ordinary_facts_are_kept(text):
    assert not holds_secret(text)


def test_the_remember_tool_refuses_and_saves_nothing():
    from app.brain.memory import Memory, memory_tools

    saved = []

    class Store(Memory):
        def __init__(self):
            pass

        async def remember(self, user_id, text):
            saved.append(text)

            class F:
                pass

            f = F()
            f.text = text
            return f

    tools = {t.name: t for t in memory_tools(Store(), "u")}
    out = asyncio.run(tools["remember"].handler(fact="my bank PIN is 4321"))
    assert "don't save" in out["error"] and saved == []
    assert asyncio.run(tools["remember"].handler(fact="I prefer Telugu")) == {"remembered": "I prefer Telugu"}
