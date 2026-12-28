# Third-party packages and their licences

Jarvis's own code is the project's. It uses these packages, installed by `pip` from `requirements.txt` (the server)
and `requirements-desktop.txt` (the laptop). The licences were read from each installed package's own data on
24 Dec 2026. Check them again before distributing Jarvis.

| Package | Version | Licence | Used for |
|---|---|---|---|
| fastapi | 0.165.0 | MIT | the server and Jarvis's window |
| uvicorn | 0.55.0 | BSD-3-Clause | running them |
| python-multipart | 0.0.34 | Apache-2.0 | Twilio's form posts |
| httpx | 0.28.1 | BSD-3-Clause | web requests |
| websockets | 17.4 | BSD-3-Clause | live speech |
| firebase-admin | 7.8.0 | Apache-2.0 | Firestore (optional) |
| python-dotenv | 1.2.4 | BSD-3-Clause | reading .env |
| google-genai | 3.6.1 | Apache-2.0 | Gemini |
| sounddevice | 0.5.6 | MIT | microphone and speaker |
| numpy | 2.5.5 | BSD-3-Clause and others (0BSD, MIT, Zlib, CC0) | sound |
| openwakeword | 0.6.0 | Apache-2.0 | "Hey Jarvis" |
| Pillow | 13.0.0 | MIT-CMU | screenshots, the tray icon |
| pystray | 0.19.5 | **LGPL-3.0** | the tray icon |
| google-api-python-client | 2.203.0 | Apache-2.0 | Gmail and Calendar |
| google-auth-oauthlib | 1.5.0 | Apache-2.0 | the Google sign-in |
| playwright | 1.65.2 | Apache-2.0 | web forms, PDFs |
| edge-tts | 7.4.2 | **LGPL-3.0** and MIT | the free voice |
| miniaudio | 1.73 | MIT | playing the free voice |
| piper-tts | 1.9.2 | **GPL-3.0-or-later** | Telugu and Hindi voice with no internet |
| kokoro-onnx (optional) | 0.7.0 | MIT; the model Apache-2.0; needs phonemizer and espeak-ng (**GPL-3.0**) | a more natural English voice, off by default |
| pycaw | 20251023 | not stated in its package data: **to check** | other apps' volume |
| pypdf | 7.4.2 | BSD-3-Clause | reading PDFs |
| psutil | 7.2.2 | BSD-3-Clause | Jarvis's own processor and memory use |

**Before selling or giving Jarvis out:**
- **piper-tts is GPL**. Shipping it inside a product brings GPL obligations for that product. Keep it an optional
  download the user installs, or replace it.
- pystray and edge-tts are LGPL: fine to use as installed packages; their own source must stay available.
- pycaw's licence must be confirmed from its project.
- The AI services (Gemini, Groq, Deepgram, ElevenLabs) are used under their own terms with the owner's own keys.
  Nothing of theirs is bundled.
