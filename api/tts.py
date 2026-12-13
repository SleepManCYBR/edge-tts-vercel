from http.server import BaseHTTPRequestHandler
import os
import re
import json
import hmac
import httpx

# Секреты берутся ТОЛЬКО из Environment Variables Vercel, в коде их нет.
FISH_API_KEY = os.environ.get("FISH_API_KEY", "")
TTS_SECRET = os.environ.get("TTS_SECRET", "")  # общий секрет с Cloudflare Worker

MAX_TEXT_LENGTH = 500
MAX_BODY_BYTES = 4096
TTS_ENDPOINT = "https://api.fish.audio/v1/tts"
VOICE_RE = re.compile(r"^[0-9a-f]{32}$")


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

        payload = {
            "text": text,
            "format": "mp3",
            "latency": "balanced",
            "reference_id": voice,
            "prosody": {"speed": max(0.5, min(2.0, speed)), "volume": 0},
        }

        try:
            with httpx.Client(timeout=25.0) as client:
                res = client.post(
                    TTS_ENDPOINT,
                    headers={
                        "Authorization": f"Bearer {FISH_API_KEY}",
                        "Content-Type": "application/json",
                        "model": "s3-pro-free",
                    },
                    json=payload,
                )
        except Exception as e:
            print("fish request failed:", type(e).__name__)
            self._json(502, {"error": "upstream error"})
            return

        if res.status_code != 200:
            # подробности только в логах Vercel, наружу не отдаём
            print("fish error", res.status_code, res.text[:200])
            self._json(502, {"error": "upstream error"})
            return

        self._send(200, res.content, "audio/mpeg")
