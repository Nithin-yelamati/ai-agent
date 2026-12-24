# Test report (24 Dec 2026)

| | |
|---|---|
| Test files | 110 in `tests/` |
| Windows, `.venv` (Python 3.12) | 2,905 passed, 152 skipped (they need things this laptop doesn't have) |
| CI setup, `.venv-ci` | 2,881 passed, 176 skipped (no Windows-only extras) |
| Lint | `ruff check .` clean |
| GitHub CI | green on every push |

Run: `python -m pytest -q`.

## What the tests can't do (`tests/conftest.py`)

On 19 Dec a test raised the laptop's real volume, so every test now runs with these switched off:
- real keys, mouse, volume, brightness, locking and power: Windows' own functions do nothing;
- real windows and folders: none are read, switched or brought to the front;
- real data: each test gets its own empty data folder;
- the Jarvis window's server, the global shortcuts and Credential Manager: off, or replaced by stand-ins.

The full runs were also watched for any change of the real volume, and none happened.

## New tests for the master prompt

| File | Checks |
|---|---|
| test_benchmark.py | the log is read right; numbers only, unless asked |
| test_more_local_rules.py, test_negations.py | commands from real use; "don't …" is never done |
| test_ai_usage.py | counts per day, warning, caps, cost, providers only with their settings |
| test_no_double_send.py | the same message isn't sent twice; an interrupted send can still go |
| test_risk.py, test_groups.py | every risky tool asks first; every tool is in one group |
| test_emergency_stop.py, test_talk_key.py | Stop everything from the tray, the window and Ctrl+Alt+S |
| test_memory_choices.py | memory off, forgetting after N days, export |
| test_routine_retry.py, test_workflows.py | checkpoints: nothing that worked is done twice |
| test_diagnostics.py | startup apps and the health score, in 3 languages |
| test_office_and_career.py | invoices report, sheet totals, Word files, resume match, job ranking |
| test_social.py | a button named by Windows is pressed without the mouse |
| test_whatsapp_delete.py | only the owner's own message; never quietly "for me" |
| test_panel.py | every screen of the window; refused without its key or from another host |
| test_setup.py, test_updates.py | keys in Credential Manager; updates only as a fast-forward |
| test_cache.py | weather and news kept briefly, never an error |

Live checks done outside the tests, read-only or with test data:
- the startup check on this laptop;
- the window's server and headless pictures of every screen;
- a Credential Manager save, read and delete with a test name;
- the installer's dry run.
