from app.config import Settings
from app.voice.languages import get_language
from app.voice.security import StreamTokens, compute_twilio_signature, is_valid_twilio_request
from app.voice.stt import Transcript, UtteranceEnd, parse_deepgram_message
from app.voice.text import SentenceChunker
from app.voice.twiml import gather_twiml, say_hangup_twiml, stream_twiml


def test_sentence_chunker_streams_sentences():
    c = SentenceChunker()
    assert c.feed("Hello there. How a") == ["Hello there."]
    assert c.feed("re you? I'm fine") == ["How are you?"]
    assert c.flush() == "I'm fine"


def test_sentence_chunker_hindi_danda():
    c = SentenceChunker()
    assert c.feed("नमस्ते। आप कैसे हैं") == ["नमस्ते।"]


def test_twiml_escapes_text_and_attributes():
    xml = say_hangup_twiml('Tom & "Jerry" <3', voice="Polly.Kajal-Neural", language="en-IN")
    assert "Tom &amp; \"Jerry\" &lt;3" in xml
    assert xml.endswith("<Hangup/></Response>")
    xml = stream_twiml("wss://x/voice/stream", {"token": 'a"b'})
    assert '<Parameter name="token" value=\'a"b\'/>' in xml
    xml = gather_twiml("Hi", voice="v", language="te-IN", action_url="https://x/t?cid=1&silent=0",
                       no_input_url="https://x/t?cid=1&silent=1")
    assert 'action="https://x/t?cid=1&amp;silent=0"' in xml
    assert 'language="te-IN"' in xml


def test_twilio_signature_roundtrip():
    params = {"CallSid": "CA1", "From": "+1", "To": "+2"}
    url = "https://example.com/voice/incoming"
    sig = compute_twilio_signature("token", url, params)
    assert is_valid_twilio_request("token", url, params, sig)
    assert not is_valid_twilio_request("token", url, {**params, "From": "+9"}, sig)
    assert not is_valid_twilio_request("token", url, params, None)


def test_stream_tokens_single_use():
    tokens = StreamTokens()
    t = tokens.issue("call-1")
    assert tokens.consume(t) == "call-1"
    assert tokens.consume(t) is None
    assert tokens.consume("bogus") is None
    expired = StreamTokens(ttl_seconds=-1)
    assert expired.consume(expired.issue("c")) is None


def test_parse_deepgram_messages():
    msg = '{"type":"Results","is_final":true,"speech_final":true,"channel":{"alternatives":[{"transcript":"hello"}]}}'
    assert parse_deepgram_message(msg) == Transcript("hello", True, True)
    assert isinstance(parse_deepgram_message('{"type":"UtteranceEnd"}'), UtteranceEnd)
    assert parse_deepgram_message('{"type":"Metadata"}') is None


def test_settings_ws_url_and_language_fallback():
    assert Settings(public_base_url="https://abc.ngrok.app").stream_ws_url == "wss://abc.ngrok.app/voice/stream"
    assert get_language("xx-XX").code == "en-IN"
    assert get_language("te-IN").stt_code == "te" and get_language("te-IN").stt_model == "nova-3"
    assert get_language("hi-IN").stt_model == "nova-3"  # nova-3: keyterm prompting for names


def test_telugu_and_hindi_send_keyterms_to_nova3():
    from urllib.parse import parse_qs

    from app.voice.stt import build_listen_query

    for code in ("te-IN", "hi-IN"):
        lang = get_language(code)
        q = parse_qs(build_listen_query(language=lang.stt_code, model=lang.stt_model, encoding="mulaw",
                                        sample_rate=8000, keyterms=["Hemanth"]))
        assert q["keyterm"] == ["Hemanth"] and q["language"] == [lang.stt_code]


def test_telugu_voice_uses_a_model_that_speaks_telugu():
    import asyncio

    from app.voice.tts import ElevenLabsTTS, tts_models_by_language

    class Resp:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def raise_for_status(self):
            pass

        async def aiter_bytes(self):
            yield b"audio"

    class Client:
        def __init__(self):
            self.models = []

        def stream(self, method, url, params, headers, json):
            self.models.append(json["model_id"])
            return Resp()

    settings = Settings()
    assert settings.elevenlabs_telugu_model == "eleven_v3"
    client = Client()
    tts = ElevenLabsTTS("k", "v", settings.elevenlabs_model, client=client,
                        models_by_language=tts_models_by_language(settings))

    async def say(language):
        return [c async for c in tts.stream("hi", language)]

    for code in ("en-IN", "hi-IN", "te-IN"):
        assert asyncio.run(say(code)) == [b"audio"]
    assert client.models == ["eleven_flash_v2_5", "eleven_flash_v2_5", "eleven_v3"]
    assert tts_models_by_language(Settings(elevenlabs_telugu_model="")) == {}


def test_deepgram_keyterms_query():
    from urllib.parse import parse_qs

    from app.voice.stt import MAX_KEYTERMS, build_listen_query

    q = parse_qs(build_listen_query(language="en-IN", model="nova-3", encoding="linear16", sample_rate=16000,
                                    keyterms=["Hemanth", "VS  Code", "hemanth", ""]))
    assert q["keyterm"] == ["Hemanth", "VS Code"] and "keywords" not in q
    q = parse_qs(build_listen_query(language="hi", model="nova-2", encoding="mulaw", sample_rate=8000,
                                    keyterms=["Hemanth"]))
    assert q["keywords"] == ["Hemanth:2"] and q["encoding"] == ["mulaw"]
    many = [f"name{i}" for i in range(80)]
    q = parse_qs(build_listen_query(language="en", model="nova-3", encoding="linear16", sample_rate=16000,
                                    keyterms=many))
    assert len(q["keyterm"]) == MAX_KEYTERMS


def test_elevenlabs_refusal_says_why():
    import asyncio

    import httpx
    import pytest

    from app.voice.tts import ElevenLabsTTS

    class Resp:
        status_code = 401
        request = httpx.Request("POST", "https://api.elevenlabs.io/v1/text-to-speech/v/stream")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def aread(self):
            return b""

        def json(self):
            return {"detail": {"code": "quota_exceeded", "message": "You have 0 credits remaining"}}

    class Client:
        def stream(self, *a, **kw):
            return Resp()

    tts = ElevenLabsTTS("k", "v", "m", client=Client())

    async def say():
        return [c async for c in tts.stream("hi", "en-IN")]

    with pytest.raises(httpx.HTTPStatusError) as err:
        asyncio.run(say())
    assert str(err.value) == "ElevenLabs refused (401) quota_exceeded: You have 0 credits remaining"
