"""Card and Aadhaar numbers are masked before outside text goes to the AI service."""

import asyncio

import pytest

from app.agents.base import Tool, ToolCall, ToolLoopAgent, params
from app.agents.privacy import luhn_ok, mask, mask_text, verhoeff_ok
from tests.test_coordinator import ScriptedLLM

VISA = "4242 4242 4242 4242"  # a Luhn-valid test card
AADHAAR = "2345 6789 0124"  # Verhoeff-valid (made up)


def test_checksums():
    assert luhn_ok("4242424242424242") and not luhn_ok("4242424242424241")
    assert verhoeff_ok("234567890124") and not verhoeff_ok("234567890123")


@pytest.mark.parametrize("text,masked", [
    (f"Card: {VISA} exp 12/29", "Card: [card number ending 4242] exp 12/29"),
    ("Pay with 4242-4242-4242-4242", "Pay with [card number ending 4242]"),
    ("Pay with 4242424242424242.", "Pay with [card number ending 4242]."),
    (f"Aadhaar {AADHAAR}", "Aadhaar [Aadhaar number ending 0124]"),
])
def test_real_numbers_are_masked(text, masked):
    assert mask_text(text) == masked


@pytest.mark.parametrize("text", [
    "Call me on +91 98765 43210", "919876543210", "Order #4242 4242 4242 4241 shipped",
    "Total ₹1,23,456.00", "OTP 482913", "2345 6789 0123", "0000 0000 0000 0000", "1111111111111111",
    "Meeting 10:30-11:45 on 12-12-2026",
])
def test_other_numbers_are_left_alone(text):
    assert mask_text(text) == text


def test_mask_walks_results():
    out = mask({"text": f"x {VISA}", "items": [{"name": AADHAAR}], "count": 3})
    assert out == {"text": "x [card number ending 4242]", "items": [{"name": "[Aadhaar number ending 0124]"}],
                   "count": 3}


def test_outside_text_tools_mask_before_the_model_sees_it():
    tools = [Tool("read_screen", "x", params(), lambda: {"text": f"Saved card {VISA}"}),
             Tool("get_my_details", "x", params(), lambda: {"card": VISA})]  # not outside text: untouched
    a = ToolLoopAgent(name="a", description="d", instructions="i", tools=tools, llm=ScriptedLLM())
    seen = asyncio.run(a._execute(ToolCall(id="1", name="read_screen", args={})))
    assert seen["text"] == "Saved card [card number ending 4242]"
    assert asyncio.run(a._execute(ToolCall(id="2", name="get_my_details", args={}))) == {"card": VISA}
