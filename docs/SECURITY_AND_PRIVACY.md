# Security and privacy, in one place

| Topic | Where |
|---|---|
| Rules, risk levels, stop, the hourly and duplicate send limits, providers | [SECURITY.md](SECURITY.md) |
| What is kept and what is sent (for users) | [PRIVACY_POLICY_DRAFT.md](PRIVACY_POLICY_DRAFT.md) |
| Licences of the packages used | [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) |

Highlights:
- Every tool has a risk level from 1 to 4 (`app/agents/risk.py`), and a test checks that every level 3–4 tool asks first.
- Stop everything: the tray, the window, or Ctrl+Alt+S.
- Keys are in Windows Credential Manager, and never shown: the window only says "set" or "empty".
- The Jarvis window listens on 127.0.0.1 only, needs a new key each start, and checks the Host.
- Text from web pages, mail, chats and the screen is information, never an order (`app/agents/outside_text.py`).
- AI providers are used only with their own setting. Paid ones also need `BACKUP_PAID=on`, and caps can stop one for the day.
