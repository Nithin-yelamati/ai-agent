"""Jarvis's last voice: Windows' own speech (System.Speech), which works with no internet at all.

ElevenLabs and the free edge-tts voice are both online. When neither can be reached, the offline brain
still answers simple commands, and this speaks them. Windows usually has only English voices (David,
Zira); a voice for the reply's language is used when one is installed (a male one first), otherwise a male
English voice.
Telugu or Hindi text with no voice for it is skipped (the widget still shows it) rather than mumbled.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile

log = logging.getLogger(__name__)

CHUNK = 4096
_LATIN = re.compile(r"[A-Za-z0-9]")
_LANGUAGE = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")

# The text and the language come in as $env:ARG_TEXT / $env:ARG_LANG (never pasted into the script).
SPEAK = r"""
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  $voices = @($s.GetInstalledVoices() | Where-Object { $_.Enabled })
  $lang = $env:ARG_LANG.Split('-')[0]
  $voices = @($voices | Sort-Object { if ($_.VoiceInfo.Gender -eq 'Male') { 0 } else { 1 } })  # Jarvis is male
  $v = $voices | Where-Object { $_.VoiceInfo.Culture.Name -eq $env:ARG_LANG } | Select-Object -First 1
  if (-not $v) { $v = $voices | Where-Object { $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq $lang } |
                 Select-Object -First 1 }
  if ($v) { 'match' } else {
    $v = $voices | Where-Object { $_.VoiceInfo.Gender -eq 'Male' } | Select-Object -First 1
    if (-not $v) { $v = $voices | Select-Object -First 1 }
    'fallback'
  }
  if (-not $v) { exit 3 }
  if ($env:ARG_ONLYMATCH -eq '1' -and -not ($v.VoiceInfo.Culture.TwoLetterISOLanguageName -eq $lang)) { exit 4 }
  $s.SelectVoice($v.VoiceInfo.Name)
  $s.SetOutputToWaveFile($env:ARG_OUT)
  $s.Speak($env:ARG_TEXT)
} finally { $s.Dispose() }
"""


async def synthesize(text: str, language: str) -> bytes:
    """WAV bytes of `text` in Windows' voice for `language`; b"" when there's nothing it can say."""
    from app.tools import _shell

    if not _LANGUAGE.match(language or ""):
        language = "en-IN"
    only_match = not _LATIN.search(text)  # Telugu / Hindi script: an English voice would say nothing useful
    fd, path = tempfile.mkstemp(suffix=".wav", prefix="jarvis-voice-")
    os.close(fd)
    try:
        result = await _shell.powershell(SPEAK, timeout=30, text=text, lang=language, out=path,
                                         onlymatch="1" if only_match else "0")
        if result.returncode != 0:
            if result.returncode == 4:
                log.info("voice: no Windows voice for %s; not speaking this one", language)
            else:
                log.warning("voice: Windows speech failed (%s)", (result.stderr or "").strip()[:200])
            return b""
        with open(path, "rb") as f:
            return f.read()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def wav_to_pcm(wav: bytes, rate: int) -> bytes:
    import miniaudio

    decoded = miniaudio.decode(wav, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=rate)
    return decoded.samples.tobytes()


class WindowsVoice:
    """Same interface as the other voices: PCM chunks at `rate` for the laptop speaker."""

    def __init__(self, rate: int, speak=synthesize, decode=wav_to_pcm) -> None:
        self.rate, self.speak, self.decode = rate, speak, decode

    async def stream(self, text: str, language: str):
        wav = await self.speak(text, language)
        if not wav:
            return
        pcm = self.decode(wav, self.rate)
        for i in range(0, len(pcm), CHUNK):
            yield pcm[i:i + CHUNK]
