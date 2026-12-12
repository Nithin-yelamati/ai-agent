"""Job sites: searching, logging in, and applying with the form tools. The last test applies on a
fake job site in a real headless Chrome (skipped where there's no Playwright / Chrome, e.g. CI)."""

import asyncio

import pytest

from app.agents.laptop import LaptopAgent, laptop_tools
from app.tools import forms, jobs
from tests.test_agents import ScriptedLLM


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize(("said", "key"), [("Naukri", "naukri"), ("naukari", "naukri"), ("Linked In", "linkedin"),
                                           ("linkdin", "linkedin"), ("indeed", "indeed"), ("monster", None)])
def test_site_key(said, key):
    assert jobs.site_key(said) == key


def test_search_urls():
    assert jobs.search_url("naukri", "Python Developer", "Hyderabad", 0) == \
        "https://www.naukri.com/python-developer-jobs-in-hyderabad?experience=0"
    assert jobs.search_url("naukri", "data analyst fresher") == "https://www.naukri.com/data-analyst-jobs"
    assert jobs.search_url("linkedin", "Java developer", "Bengaluru", 0) == \
        "https://www.linkedin.com/jobs/search/?keywords=Java%20developer&location=Bengaluru&f_E=1%2C2"
    assert jobs.search_url("linkedin", "Java developer", years=5) == \
        "https://www.linkedin.com/jobs/search/?keywords=Java%20developer"
    assert jobs.search_url("indeed", "tester", "Pune", 0) == "https://in.indeed.com/jobs?q=tester%20fresher&l=Pune"


def test_search_jobs_checks_what_was_said():
    assert "Naukri, LinkedIn and Indeed" in run(jobs.search_jobs("tester", site="monster"))["error"]
    assert "Which job" in run(jobs.search_jobs("  "))["error"]


def test_resume_path(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path / "data"))
    cv = tmp_path / "Jai Resume.pdf"
    cv.write_bytes(b"%PDF-1.4")
    assert forms.resume_path("resume").startswith("!no resume saved")
    assert "isn't a file" in run(forms.save_my_details("resume", str(tmp_path / "missing.pdf")))["error"]
    photo = tmp_path / "me.png"
    photo.write_bytes(b"x")
    assert "isn't a document" in run(forms.save_my_details("cv", str(photo)))["error"]
    assert run(forms.save_my_details("my CV", f'"{cv}"')) == {"saved": "resume"}
    assert forms.resume_path("my resume") == str(cv)
    assert forms.resume_path(str(cv)) == str(cv)


ITEMS = [{"id": "c0", "text": "Python Developer", "kind": "link"},
         {"id": "c1", "text": "Senior Python Developer", "kind": "link"},
         {"id": "c2", "text": "Apply", "kind": "button"},
         {"id": "c3", "text": "Next", "kind": "button"}]


def test_find_clickable():
    assert forms.find_clickable(ITEMS, "c3")["text"] == "Next"
    assert forms.find_clickable(ITEMS, "python developer")["id"] == "c0"  # exact beats "Senior ..."
    assert forms.find_clickable(ITEMS, "senior")["id"] == "c1"
    several = forms.find_clickable(ITEMS[:2] + [{"id": "c9", "text": "Python Developer Intern", "kind": "link"}],
                                   "developer")
    assert isinstance(several, list) and len(several) == 3
    assert forms.find_clickable(ITEMS, "developer", number=2)["id"] == "c1"
    assert forms.find_clickable(ITEMS, "salary") is None


@pytest.mark.parametrize(("text", "sends"), [("Apply", True), ("Easy Apply", True), ("Submit application", True),
                                             ("Register now", True), ("Sign up", True), ("Next", False),
                                             ("Review", False), ("Continue with Google", False),
                                             ("Applied jobs", False)])
def test_which_buttons_send(text, sends):
    assert bool(forms.SENDS.search(text)) is sends
    assert forms.is_final(text) is sends


@pytest.mark.parametrize(("text", "final"), [
    ("Proceed to pay", True), ("Yes, delete", True), ("Delete account", True), ("Checkout", True),
    ("Book now", True), ("Remove", True), ("Confirm and transfer", True), ("Place your order", True),
    ("Senior Payments Engineer at Razorpay, Bengaluru, 0-2 years", False),
    ("Python developer - remove bugs, ship features, review code daily", False),
    ("Comments", False), ("Next", False), ("Save and continue", False)])
def test_click_on_page_catches_final_buttons_anywhere_in_short_texts(text, final):
    assert forms.is_final(text) is final


def test_laptop_agent_knows_jobs():
    names = {t.name for t in laptop_tools()}
    assert {"search_jobs", "open_job_site", "read_page", "click_on_page", "press_on_page"} <= names
    text = LaptopAgent(ScriptedLLM()).instructions
    assert "press_on_page \"Submit application\"" in text and "never guess or invent an answer" in text
    assert LaptopAgent.max_steps >= 20


JOB_SITE = """<!doctype html><html><head><title>Jobs</title></head><body>
<main id="list"><h1>Python jobs</h1>
  <a href="#" onclick="show('job'); return false">Python Developer - Acme</a>
  <a href="#" onclick="return false">Senior Python Developer - Beta</a></main>
<main id="job" hidden><h1>Python Developer at Acme</h1><p>Freshers welcome.</p>
  <button onclick="show('form')">Apply</button></main>
<div id="form" role="dialog" hidden>
  <div id="step1">
    <label>Full name <input name="name" required></label>
    <label>Email <input type="email" name="email" required></label>
    <label class="up">Upload resume <input type="file" id="cv" style="display:none" required></label>
    <label>Notice period <select name="notice" required><option value="">Select</option>
      <option>Immediately</option><option>15 days</option><option>1 month</option></select></label>
    <label><input type="checkbox" name="terms" required> I agree to the terms</label>
    <label><input type="checkbox" name="follow" checked> Follow Acme</label>
    <div contenteditable="true" aria-label="Why should we hire you"></div>
    <button onclick="document.getElementById('step1').hidden = true; document.getElementById('step2').hidden = false">
      Next</button>
  </div>
  <div id="step2" hidden>
    <label>Expected salary <input name="salary" required></label>
    <button onclick="document.body.innerHTML = '<main>Application submitted for ' +
      document.querySelector('[name=name]').value + ' with ' + document.getElementById('cv').files[0].name +
      '</main>'">Submit application</button>
  </div>
</div>
<script>function show(id) { for (const s of ['list', 'job']) document.getElementById(s).hidden = s !== id;
  if (id === 'form') document.getElementById('form').hidden = false; }</script>
</body></html>"""


def test_real_chrome_applies_for_a_job(tmp_path, monkeypatch):
    pytest.importorskip("playwright")
    monkeypatch.setenv("AGENT_DATA_DIR", str(tmp_path / "data"))
    cv = tmp_path / "Jai_Resume.pdf"
    cv.write_bytes(b"%PDF-1.4 resume")

    async def scenario():
        real = forms.FormBrowser(headless=True)
        try:
            page = await real.page()
        except Exception as exc:  # no Chrome/Edge/bundled Chromium here
            pytest.skip(f"no browser: {exc}")
        forms.BROWSER = real
        try:
            await page.set_content(JOB_SITE)
            await forms.save_my_details("resume", str(cv))
            listed = await forms.read_page()
            assert any("Python Developer - Acme" in c for c in listed["clickable"])
            opened = await forms.click_on_page("Python Developer - Acme")
            assert "Freshers welcome" in opened["page"]["text"]
            assert "press_on_page" in (await forms.click_on_page("Apply"))["error"]  # Apply needs the owner's yes
            await forms.press_on_page("Apply")
            fields = await forms.read_form()
            kinds = {f["label"]: f["type"] for f in fields["fields"]}
            assert kinds["Upload resume"] == "file" and kinds["Why should we hire you"] == "text"
            out = await forms.fill_form([
                {"field": "Full name", "value": "Jai Surya"}, {"field": "Email", "value": "jai@example.com"},
                {"field": "Upload resume", "value": "resume"}, {"field": "Notice period", "value": "immediately"},
                {"field": "I agree to the terms", "value": "yes"}, {"field": "Follow Acme", "value": "no"},
                {"field": "Why should we hire you", "value": "I learn fast."}])
            assert out["still_required"] == [] and "problems" not in out, out
            assert await page.evaluate("document.querySelector('[name=follow]').checked") is False
            assert await page.evaluate("document.querySelector('[contenteditable]').innerText") == "I learn fast."
            await forms.click_on_page("Next")
            step2 = await forms.read_form()
            assert [f["label"] for f in step2["fields"] if f.get("required") and not f.get("value")] == \
                ["Expected salary"]
            await forms.fill_form([{"field": "Expected salary", "value": "4 LPA"}])
            done = await forms.press_on_page("Submit application")
            assert done["page"]["text"] == "Application submitted for Jai Surya with Jai_Resume.pdf"
        finally:
            await real.close()

    saved = forms.BROWSER
    try:
        run(scenario())
    finally:
        forms.BROWSER = saved


def test_applied_jobs_are_remembered_once_per_job(monkeypatch):
    from datetime import datetime

    url = "https://www.naukri.com/job-listings-python-developer-acme-hyderabad-0-to-1-years-101?src=srp&x=1"
    jobs.note_application("Python Developer - Acme", url, "Apply", now=datetime(2026, 12, 12, 10, 0))
    jobs.note_application("ignored: first title wins", url.split("?")[0], "Submit application",
                          now=datetime(2026, 12, 12, 10, 5))
    jobs.note_application("Not a job press", "https://www.naukri.com/x", "Next")  # not Apply / Submit
    data = jobs.APPLIED.load()["jobs"]
    assert len(data) == 1 and data[0]["job"] == "Python Developer - Acme" and data[0]["pressed"] == "Submit application"
    assert jobs.applied_before("https://naukri.com/job-listings-python-developer-acme-hyderabad-0-to-1-years-101/")
    assert jobs.applied_before("https://www.naukri.com/job-listings-other-202") is None
    monkeypatch.setattr(jobs, "datetime", type("D", (datetime,), {"now": staticmethod(lambda: datetime(2026, 12, 20))}))
    out = asyncio.run(jobs.list_applied_jobs(30))
    assert out["total"] == 1 and out["jobs"][0] == {"job": "Python Developer - Acme", "site": "naukri.com",
                                                     "when": "2026-12-12 10:05", "pressed": "Submit application"}
    assert asyncio.run(jobs.list_applied_jobs(3))["jobs"] == []


def test_job_pages():
    assert jobs.is_job_page("https://www.linkedin.com/jobs/view/123/")
    assert jobs.is_job_page("https://careers.acme.com/jobs/42")
    assert not jobs.is_job_page("https://www.youtube.com/watch?v=x")
