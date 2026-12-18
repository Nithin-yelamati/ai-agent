"""Language helpers: spotting speech-to-text that clearly misheard."""



def test_garbled_speech_is_spotted():
    from app.voice.languages import looks_garbled

    langs = ["en-IN", "te-IN", "hi-IN"]
    assert looks_garbled("تايمر", langs)  # a short Telugu clip heard as Arabic
    assert looks_garbled("привет таймер", langs)
    assert looks_garbled("...", langs) and looks_garbled("", langs)
    assert not looks_garbled("remind me at 5 to call Amma", langs)
    assert not looks_garbled("YouTube ఓపెన్ చెయ్యి", langs)  # Telugu with English words
    assert not looks_garbled("अम्मा को कॉल करो", langs)
    assert not looks_garbled("café at 5", langs)  # accented Latin is fine
    assert looks_garbled("अम्मा को कॉल करो", ["en-IN", "te-IN"])  # Hindi when only English/Telugu are on
