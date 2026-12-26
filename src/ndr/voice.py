"""Speech through Sarvam: text to audio, and audio to text."""
import base64
import json
import re

from . import clock, http
from .masking import mask

SPEAK_URL, HEAR_URL = "https://api.sarvam.ai/text-to-speech", "https://api.sarvam.ai/speech-to-text"
VOICES = {"en": ("en-IN", "simran_en_customer"), "hinglish": ("hi-IN", "ritu_hi_customer"),
          "hi": ("hi-IN", "ritu_hi_customer"), "ta": ("ta-IN", "nila_ta_customer")}
RUPEES_PER_CHAR, RUPEES_PER_SECOND = 2 / 1000, 0.49 / 60
_cache = {}  # the same sentences come up often, and repeating them should be free


def speakable(text):
    """Removes what only makes sense on a screen: "(Yes/No)" and links."""
    text = re.sub(r"\([^)]*\)", "", text)
    text = re.sub(r"[^.।:!?]*:\s*https?://\S+|https?://\S+", "", text)
    return re.sub(r"\s+", " ", text).strip()


class Voice:
    def __init__(self, key, db, send=http.request, upload=http.upload):
        self.key, self.db, self.send, self.upload = key, db, send, upload

    async def _event(self, c, kind, **detail):
        await self.db.run("INSERT INTO events (conversation_id, awb, kind, detail, at) VALUES (?,?,?,?,?)",
                          c["id"], c["awb"], kind, json.dumps(detail), clock.iso())

    async def speak(self, c, text):
        """Returns MP3 as base64, or None. The page then uses the browser's own voice."""
        text = mask(speakable(text), c["customer"])
        lang, speaker = VOICES[c["lang"]]
        if (speaker, text) in _cache:
            return _cache[speaker, text]
        body = {"text": text, "language_code": lang, "model": "bulbul:v4-flash", "speaker": speaker, "output_audio_codec": "mp3"}
        try:
            status, _, raw = await self.send("POST", SPEAK_URL, {"api-subscription-key": self.key}, body, 15)
            if status != 200:
                raise ValueError(f"HTTP {status}")
            audio = "".join(json.loads(raw)["audios"])
        except (http.NetworkError, ValueError, KeyError, TypeError) as e:
            await self._event(c, "voice_failed", step="speak", error=str(e) if str(e).startswith("HTTP") else type(e).__name__)
            return None
        await self._event(c, "voice_used", step="speak", rupees=round(len(text) * RUPEES_PER_CHAR, 5))
        if len(_cache) >= 100:
            _cache.pop(next(iter(_cache)))
        _cache[speaker, text] = audio
        return audio

    async def hear(self, c, audio, content_type, seconds):
        """Returns what was said ("" if nothing), or None if the service failed."""
        # Short Tamil words are misheard when the language is guessed. Others may switch language, so it is detected.
        hint = VOICES[c["lang"]][0]
        langs = [hint] if c["lang"] == "ta" else ["unknown", hint]
        content_type = content_type.split(";")[0]  # browsers add ";codecs=opus", which Sarvam refuses
        text = ""
        for lang in langs:
            try:
                status, raw = await self.upload(HEAR_URL, {"api-subscription-key": self.key},
                                                {"model": "saaras:v4", "mode": "transcribe", "language_code": lang}, audio, content_type)
                if status != 200:
                    raise ValueError(f"HTTP {status}")
                res = json.loads(raw)
                text = (res.get("transcript") or "").strip()
            except (http.NetworkError, ValueError, AttributeError) as e:
                await self._event(c, "voice_failed", step="hear", error=str(e) if str(e).startswith("HTTP") else type(e).__name__)
                return None
            await self._event(c, "voice_used", step="hear", rupees=round(seconds * RUPEES_PER_SECOND, 5))
            if not text or res.get("language_code") in ("en-IN", "hi-IN", "ta-IN"):
                break
        return text
