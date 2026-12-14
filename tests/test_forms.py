"""Web forms (Jai Surya). Logic tests use a fake browser; one end-to-end test drives a real
headless Chrome and is skipped where Playwright or Chrome isn't installed (e.g. CI)."""

import asyncio

import pytest

from app.agents.base import Task
from app.agents.laptop import LaptopAgent
from app.tools import forms
from tests.test_agents import ScriptedLLM, call


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path))


FIELDS = [
    {"id": "f0", "kind": "text", "label": "Full name", "required": True, "value": "", "name": "name"},
    {"id": "f1", "kind": "email", "label": "Email address", "required": True, "value": "", "name": "email"},
    {"id": "f2", "kind": "password", "label": "Choose a password", "required": True, "value": "", "name": "pw"},
    {"id": "f3", "kind": "radio", "label": "Size", "value": "", "name": "size",
     "options": [{"id": "f3", "text": "Small"}, {"id": "f4", "text": "Medium"}, {"id": "f5", "text": "Extra large"}]},
    {"id": "f6", "kind": "text", "label": "Enter OTP", "required": False, "value": "", "name": "code"},
    {"id": "f7", "kind": "text", "label": "Card number", "required": False, "value": "", "name": "cc",
     "autocomplete": "cc-number"},
]


class FakeBrowser:
    def __init__(self):
        self.fields = [dict(f) for f in FIELDS]
        self.filled = {}
        self.submitted = False
        self._lock = asyncio.Lock()

    async def scan(self):
        for f in self.fields:
            if f["id"] in self.filled:
                f["value"] = self.filled[f["id"]]
        return {"title": "Sign up", "url": "https://example.com/signup", "fields": self.fields}

    async def fill(self, field, value):
        if field["kind"] == "radio":
            option = forms.pick_option(field["options"], value)
            if option is None:
                return "no option"
            value = option["text"]
        self.filled[field["id"]] = value
        return None

    async def open(self, url):
        self.opened = url

    async def submit(self):
        self.submitted = True
        return {"clicked": "Sign up", "page_changed": True}


@pytest.fixture
def browser(monkeypatch):
    fake = FakeBrowser()
    monkeypatch.setattr(forms, "BROWSER", fake)
    return fake


# ---- pure helpers -------------------------------------------------------------------------


def test_secret_fields_are_recognised():
    secret = {f["label"] for f in FIELDS if forms.is_secret(f)}
    assert secret == {"Choose a password", "Enter OTP", "Card number"}
    assert forms.is_secret({"kind": "text", "label": "UPI PIN"})
    assert not forms.is_secret({"kind": "text", "label": "Pincode"})  # an address field, not a PIN
    assert not forms.is_secret({"kind": "text", "label": "Spinning class"})


def test_pick_option_and_find_field():
    options = FIELDS[3]["options"]
    assert forms.pick_option(options, "medium")["text"] == "Medium"
    assert forms.pick_option(options, "extra")["text"] == "Extra large"
    assert forms.pick_option(options, "XL size") is None
    yes_no = [{"id": "", "text": "Yes"}, {"id": "", "text": "No"}]
    assert forms.pick_option(yes_no, "I don't know") is None  # "know" contains "no", but it isn't a no
    assert forms.pick_option(yes_no, "no thanks")["text"] == "No"
    gender = [{"id": "", "text": "Female"}, {"id": "", "text": "Male"}]
    assert forms.pick_option(gender, "emale") is None  # part of a word never picks an option
    city = [{"id": "", "text": "Hyderabad, Telangana"}, {"id": "", "text": "Delhi"}]
    assert forms.pick_option(city, "Telangana")["text"] == "Hyderabad, Telangana"
    assert forms.find_field(FIELDS, "f1")["label"] == "Email address"
    assert forms.find_field(FIELDS, "email")["id"] == "f1"
    assert forms.find_field(FIELDS, "nothing like it") is None


def test_spoken_checkbox_answers():
    for said in ["yes", "Yes.", "yes please", "Sure", "tick it", "I agree", "ok", "checked"]:
        assert forms.wants_ticked(said), said
    for said in ["no", "No thanks", "don't tick it", "", "untick", "on second thought no"]:
        assert not forms.wants_ticked(said), said


def test_for_llm_trims_and_flags():
    out = forms.for_llm({"title": "T", "url": "u", "fields": FIELDS})
    pw = next(f for f in out["fields"] if f["id"] == "f2")
    assert pw == {"id": "f2", "label": "Choose a password", "type": "password", "required": True, "secret": True}
    assert next(f for f in out["fields"] if f["id"] == "f3")["options"] == ["Small", "Medium", "Extra large"]
    assert forms.for_llm({"title": "T", "url": "u", "fields": []})["note"].startswith("No form fields")


# ---- tools -----------------------------------------------------------------------------------


def test_fill_skips_secrets_and_reports_what_is_left(browser):
    out = run(forms.fill_form([
        {"field": "Full name", "value": "Jai Surya"},
        {"field": "f2", "value": "hunter2"},
        {"field": "Size", "value": "medium"},
        {"field": "Shoe size", "value": "9"},
    ]))
    assert out["filled"] == ["Full name", "Size"]
    assert "hunter2" not in browser.filled.values()
    assert {"field": "Choose a password", "error": "secret field: the owner must type it"} in out["problems"]
    assert any(p["field"] == "Shoe size" for p in out["problems"])
    assert out["still_required"] == ["Email address"]  # the password is the owner's job, not "missing"
    assert out["owner_must_type"] == ["Choose a password", "Enter OTP", "Card number"]


def test_open_rejects_non_web_addresses(browser):
    assert "isn't a web address" in run(forms.open_form_page("file:///C:/Users"))["error"]
    out = run(forms.open_form_page("example.com/signup"))
    assert browser.opened == "https://example.com/signup" and out["title"] == "Sign up"


def test_my_details_never_store_secrets_or_ids():
    assert run(forms.save_my_details("Email", "jai@example.com")) == {"saved": "email"}
    assert run(forms.save_my_details("home address", "Hyderabad")) == {"saved": "home_address"}
    for name in ("password", "card number", "Aadhaar number", "PAN", "passport no", "UPI PIN"):
        assert "don't save" in run(forms.save_my_details(name, "x"))["error"]
    assert run(forms.get_my_details())["details"] == {"email": "jai@example.com", "home_address": "Hyderabad"}
    assert run(forms.forget_my_detail("Home Address")) == {"forgot": "home_address"}
    assert "Nothing saved" in run(forms.forget_my_detail("home address"))["error"]
    assert run(forms.save_my_details("my phone number", "98480 22338")) == {"saved": "phone_number"}
    assert run(forms.forget_my_detail("My phone number")) == {"forgot": "phone_number"}


def test_form_details_include_what_the_owner_asked_to_remember():
    import asyncio as aio

    from app.brain.memory import Fact, FileMemoryStore

    store = FileMemoryStore()
    for text in ("My college is CBIT, Hyderabad", "My father's name is Ramesh", "The wifi password is on the fridge",
                 "My PAN number is ABCDE1234F", "I like filter coffee", "My github is github.com/jai"):
        aio.run(store.save_fact("owner", Fact(text=text)))
    out = run(forms.get_my_details())
    assert sorted(out["remembered"]) == ["My college is CBIT, Hyderabad", "My father's name is Ramesh",
                                         "My github is github.com/jai"]  # no password, no PAN, no coffee
    assert "note" not in out


def test_no_details_anywhere_says_so():
    assert run(forms.get_my_details()) == {"details": {}, "note": "No details saved yet."}


def test_agent_submits_only_after_yes(browser):
    llm = ScriptedLLM(call(("submit_form", {})))
    result = run(LaptopAgent(llm).run(Task("submit the form")))
    assert result.needs_confirmation and "Submit the form now?" in result.summary
    assert browser.submitted is False


# ---- real browser (skipped without Playwright / Chrome) -------------------------------------

PAGE = """<html><head><title>Register</title></head><body>
<form onsubmit="event.preventDefault(); document.body.innerHTML='<h1>Registered!</h1>'">
 <label for=n>Full name</label><input id=n required>
 <label>City <select><option value="">Choose</option><option>Hyderabad</option><option>Chennai</option></select></label>
 <fieldset><legend>Size</legend><label><input type=radio name=s> Small</label>
   <label><input type=radio name=s> Medium</label></fieldset>
 <label><input type=checkbox required> I agree</label>
 <label>Password <input type=password></label>
 <div role=radiogroup aria-label="Heard from">
  <div role=radio aria-checked=false aria-label=Friend style="height:20px"
       onclick="this.setAttribute('aria-checked','true')">Friend</div></div>
 <button type=submit>Register</button></form></body></html>"""


def test_real_chrome_fills_and_submits():
    pytest.importorskip("playwright")

    async def scenario():
        real = forms.FormBrowser(headless=True)
        try:
            page = await real.page()
        except Exception as exc:  # no Chrome/Edge/bundled Chromium here
            pytest.skip(f"no browser: {exc}")
        forms.BROWSER = real
        try:
            await page.set_content(PAGE)
            seen = await forms.read_form()
            assert [f["type"] for f in seen["fields"]] == ["text", "select", "radio", "checkbox", "password", "radio"]
            out = await forms.fill_form([
                {"field": "Full name", "value": "Jai Surya"}, {"field": "City", "value": "hyderabad"},
                {"field": "Size", "value": "medium"}, {"field": "I agree", "value": "yes"},
                {"field": "Password", "value": "secret"}, {"field": "Heard from", "value": "friend"}])
            assert out["still_required"] == [] and out["owner_must_type"] == ["Password"]
            assert await page.evaluate("document.querySelector('input[type=password]').value") == ""
            done = await forms.submit_form()
            assert done["clicked"] == "Register" and done["page_says"] == "Registered!"
        finally:
            await real.close()

    saved = forms.BROWSER
    try:
        run(scenario())
    finally:
        forms.BROWSER = saved


CUSTOM = """<!doctype html><html><body><form>
 <label for=city>Current city</label>
 <input id=city role=combobox aria-controls=city-list aria-autocomplete=list required
   oninput="const l=document.getElementById('city-list'); l.innerHTML='';
     ['Hyderabad','Hubli','Pune'].filter(c=>c.toLowerCase().startsWith(this.value.toLowerCase().slice(0,1)))
     .forEach(c=>{const o=document.createElement('div'); o.setAttribute('role','option'); o.textContent=c;
       o.onclick=()=>{document.getElementById('city').value=c; l.innerHTML='';}; l.appendChild(o);});">
 <div id=city-list role=listbox></div>

 <span id=np>Notice period</span>
 <div role=combobox aria-labelledby=np aria-controls=np-list tabindex=0 id=np-box
   onclick="document.getElementById('np-list').hidden=false">Select...</div>
 <div id=np-list role=listbox hidden>
   <div role=option onclick="document.getElementById('np-box').textContent=this.textContent;
     this.parentElement.hidden=true">Immediate</div>
   <div role=option onclick="document.getElementById('np-box').textContent=this.textContent;
     this.parentElement.hidden=true">30 days</div>
   <div role=option onclick="document.getElementById('np-box').textContent=this.textContent;
     this.parentElement.hidden=true">60 days</div>
 </div>

 <button type=button id=up onclick="const i=document.createElement('input'); i.type='file';
   i.onchange=()=>{document.getElementById('got').textContent=i.files[0].name;}; i.click();">Upload resume</button>
 <span id=got></span>
</form></body></html>"""


def test_real_chrome_custom_dropdowns_and_upload_button(tmp_path):
    pytest.importorskip("playwright")
    resume = tmp_path / "Jai_Resume.pdf"
    resume.write_bytes(b"%PDF-1.4 test")
    forms.PROFILE.save({"details": {"resume": str(resume)}})

    async def scenario():
        real = forms.FormBrowser(headless=True)
        try:
            page = await real.page()
        except Exception as exc:
            pytest.skip(f"no browser: {exc}")
        forms.BROWSER = real
        try:
            await page.set_content(CUSTOM)
            seen = await forms.read_form()
            assert [(f["label"], f["type"]) for f in seen["fields"]] == [
                ("Current city", "combobox"), ("Notice period", "combobox")]
            assert "value" not in seen["fields"][1]  # "Select..." is not an answer
            out = await forms.fill_form([
                {"field": "Current city", "value": "hyderabad"}, {"field": "Notice period", "value": "30 days"},
                {"field": "resume", "value": "resume"}])
            assert out.get("problems") is None, out
            assert await page.input_value("#city") == "Hyderabad"
            assert await page.inner_text("#np-box") == "30 days"
            assert await page.inner_text("#got") == "Jai_Resume.pdf"
            assert out["still_required"] == []

            bad = await forms.fill_form([{"field": "Notice period", "value": "90 days"}])
            assert "Immediate" in bad["problems"][0]["error"]  # says what it can pick from
            assert await page.inner_text("#np-box") == "30 days"  # unchanged
        finally:
            await real.close()

    saved = forms.BROWSER
    try:
        run(scenario())
    finally:
        forms.BROWSER = saved
