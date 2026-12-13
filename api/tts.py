from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import os
import json
import httpx

FISH_API_KEY = os.environ.get("FISH_API_KEY", "")
DEFAULT_VOICE_ID = os.environ.get("FISH_VOICE_ID", "")
ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "*")
MAX_TEXT_LENGTH = 500

class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(200)
        self._set_cors_headers()
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        # Если открыта главная страница "/" без параметров — отдаем index.html
        if parsed.path == "/" and not query:
            try:
                with open("index.html", "rb") as f:
                    html = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
            except Exception as e:
                self._send_json(500, {"error": f"Cannot load index.html: {e}"})
            return

        action = query.get('action', ['tts'])[0]

        if not FISH_API_KEY:
            self._send_json(500, {"error": "FISH_API_KEY is not set in Vercel Environment Variables"})
            return

        # Режим 1: Поиск голосов из базы Fish Audio
        if action == 'voices':
            search = query.get('q', [''])[0]
            lang = query.get('lang', ['ru'])[0]
            try:
                params = {"page_size": 24, "sort_by": "task_count"}
                if lang:
                    params["language"] = lang
                if search:
                    params["title"] = search
                with httpx.Client(timeout=15.0) as client:
                    res = client.get(
                        "https://fish.audio",
                        headers={"Authorization": f"Bearer {FISH_API_KEY}"},
                        params=params
                    )
                self._send_json(res.status_code, res.json())
            except Exception as e:
                self._send_json(500, {"error": str(e)})
            return

        # Режим 2: Озвучка текста (TTS)
        if ALLOWED_ORIGIN != "*":
            origin = self.headers.get("Origin", "")
            referer = self.headers.get("Referer", "")
            host = self.headers.get("Host", "")
            if not (origin.startswith(ALLOWED_ORIGIN) or referer.startswith(ALLOWED_ORIGIN) or host in referer):
                self._send_json(403, {"error": "Forbidden: Invalid origin"})
                return

        text = query.get('text', [''])[0].strip()
        voice_id = query.get('voice', [DEFAULT_VOICE_ID])[0].strip()
        speed = float(query.get('speed', ['1.0'])[0])
        volume = int(query.get('volume', ['0'])[0])

        if not text:
            self._send_json(400, {"error": 'Missing "text" parameter'})
            return
        if len(text) > MAX_TEXT_LENGTH:
            self._send_json(400, {"error": f'Text too long (max {MAX_TEXT_LENGTH} chars)'})
            return

        payload = {
            "text": text,
            "format": "mp3",
            "latency": "balanced",
            "prosody": {
                "speed": max(0.5, min(2.0, speed)),
                "volume": max(-20, min(20, volume))
            }
        }
        if voice_id:
            payload["reference_id"] = voice_id

        try:
            with httpx.Client(timeout=25.0) as client:
                res = client.post(
                    "https://fish.audio",
                    headers={
                        "Authorization": f"Bearer {FISH_API_KEY}",
                        "Content-Type": "application/json",
                        "model": "s3-pro-free",
                    },
                    json=payload,
                )

            if res.status_code != 200:
                self._send_json(res.status_code, {"error": f"Fish API Error: {res.text}"})
                return

            audio_bytes = res.content
            self.send_response(200)
            self._set_cors_headers()
            self.send_header('Content-Type', 'audio/mpeg')
            self.send_header('Content-Length', str(len(audio_bytes)))
            self.end_headers()
            self.wfile.write(audio_bytes)
        except Exception as e:
            self._send_json(500, {"error": str(e)})

    def _send_json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self._set_cors_headers()
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _set_cors_headers(self):
        self.send_header('Access-Control-Allow-Origin', ALLOWED_ORIGIN)
        self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
