from http.server import BaseHTTPRequestHandler
import os
import re
import json
import time
import hmac
import httpx

# Секреты берутся ТОЛЬКО из Environment Variables Vercel, в коде их нет.
FISH_API_KEY = os.environ.get("FISH_API_KEY", "")
TTS_SECRET = os.environ.get("TTS_SECRET", "")  # общий секрет с Cloudflare Worker
FISH_LATENCY = os.environ.get("FISH_LATENCY", "balanced")
PCM_RATE = 24000
CLIENT = httpx.Client(timeout=25.0)

MAX_TEXT_LENGTH = 500
MAX_BODY_BYTES = 4096
TTS_ENDPOINT = "https://api.fish.audio/v1/tts"
VOICE_RE = re.compile(r"^[0-9a-f]{32}$")

# Настройки стабильности голоса: ниже температура = меньше «плавающего» тембра и проглоченных букв.
# Если Fish вдруг не примет какой-то параметр (400/422), запрос автоматически повторяется без них.
TUNING = {
    "temperature": 0.4,
    "top_p": 0.7,
    "chunk_length": 200,
    "normalize": True,
}
CAPS_RE = re.compile(r"\b[A-ZА-ЯЁІЇЄҐ]{5,}\b")


def prepare_text(text: str) -> str:
    """Чистим текст перед озвучкой: капс, ссылки, разметка, повторы знаков."""
    t = re.sub(r"https?://\S+", " ", text)
    t = re.sub(r"[*_`#>~|]+", " ", t)
    t = re.sub(r"\s*/\s*", " или ", t)
    t = re.sub(r"(\d)\.(?=\d)", r"\1 точка ", t)
    # СЛОВА КАПСОМ модель читает плохо (ОГРАБЛЕНИЯ -> орабления), приводим к строчным
    t = CAPS_RE.sub(lambda m: m.group(0).lower(), t)
    t = re.sub(r"([!?.,…])\1+", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip()
    # без точки в конце голос иногда «проваливается» по тону
    if t and t[-1] not in ".!?…,;:—–":
        t += "."
    return t


class handler(BaseHTTPRequestHandler):
    server_version = "srv"
    sys_version = ""

    def log_message(self, *args):
        pass

    # ---------- вспомогательное ----------
    def _send(self, code, body=b"", ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _stream(self, res, ctype):
        try:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Robots-Tag", "noindex, nofollow")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            for chunk in res.iter_bytes():
                self.wfile.write(chunk)
                self.wfile.flush()
        except Exception as e:
            print("stream failed:", type(e).__name__)
        finally:
            res.close()

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _not_found(self):
        self._json(404, {"error": "not found"})

    # ---------- всё, кроме POST, выглядит как пустая страница ----------
    def do_GET(self):
        self._not_found()

    do_HEAD = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_GET

    # ---------- единственный рабочий вход ----------
    def do_POST(self):
        # Нет секрета в настройках или он не совпал: отвечаем как будто страницы нет.
        got = self.headers.get("X-Tts-Secret", "")
        if not TTS_SECRET or not hmac.compare_digest(got.encode("utf-8"), TTS_SECRET.encode("utf-8")):
            self._not_found()
            return

        if not FISH_API_KEY:
            print("FISH_API_KEY is not set")
            self._json(503, {"error": "unavailable"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY_BYTES:
            self._json(400, {"error": "bad request"})
            return

        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            text = str(data.get("text", "")).strip()
            voice = str(data.get("voice", "")).strip().lower()
            speed = float(data.get("speed", 1.0))
        except Exception:
            self._json(400, {"error": "bad request"})
            return

        if not text or len(text) > MAX_TEXT_LENGTH or not VOICE_RE.match(voice):
            self._json(400, {"error": "bad request"})
            return

        text = prepare_text(text)
        if not re.search(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ0-9]", text):
            self._json(400, {"error": "bad request"})
            return

        pcm = data.get("format") == "pcm"
        base = {
            "text": text,
            "format": "pcm" if pcm else "mp3",
            "latency": FISH_LATENCY,
            "reference_id": voice,
            "prosody": {"speed": max(0.5, min(2.0, speed)), "volume": 0},
        }
        if pcm:
            base["sample_rate"] = PCM_RATE
        headers = {
            "Authorization": f"Bearer {FISH_API_KEY}",
            "Content-Type": "application/json",
            "model": "s3-pro-free",
        }

        def call(payload):
            req = CLIENT.build_request("POST", TTS_ENDPOINT, headers=headers, json=payload)
            return CLIENT.send(req, stream=True)

        def reject(res):
            res.read()
            detail = res.text[:200]
            res.close()
            return detail

        try:
            res = call({**base, **TUNING})
            if res.status_code in (400, 422):
                print("fish rejected tuning:", res.status_code, reject(res))
                res = call(base)
            if res.status_code in (429, 500, 502, 503, 504):
                reject(res)
                time.sleep(0.5)
                res = call({**base, **TUNING})
            if res.status_code != 200:
                print("fish error", res.status_code, reject(res))
                self._json(502, {"error": "upstream error"})
                return
        except Exception as e:
            print("fish request failed:", type(e).__name__)
            self._json(502, {"error": "upstream error"})
            return

        self._stream(res, f"audio/pcm;rate={PCM_RATE}" if pcm else "audio/mpeg")
