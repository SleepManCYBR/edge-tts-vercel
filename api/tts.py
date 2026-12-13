from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import asyncio
import os
import edge_tts

ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "*")
MAX_TEXT_LENGTH = 500

class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(200)
        self._set_cors_headers()
        self.end_headers()

    def do_GET(self):
        query = parse_qs(urlparse(self.path).query)
        text = query.get('text', [''])[0].strip()
        voice = query.get('voice', ['ru-RU-SvetlanaNeural'])[0]
        rate = query.get('rate', ['+10%'])[0]   # Скорость: например +10% или -10%
        pitch = query.get('pitch', ['+4Hz'])[0]  # Высота голоса: например +5Hz или -5Hz

        if not text:
            self._send_error(400, 'Missing "text" parameter')
            return

        try:
            audio_bytes = asyncio.run(self._generate_audio(text, voice, rate, pitch))
            self.send_response(200)
            self._set_cors_headers()
            self.send_header('Content-Type', 'audio/mpeg')
            self.send_header('Content-Length', str(len(audio_bytes)))
            self.end_headers()
            self.wfile.write(audio_bytes)
        except Exception as e:
            self._send_error(500, str(e))

    async def _generate_audio(self, text, voice, rate, pitch):
        communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
        audio_data = bytearray()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_data.extend(chunk["data"])
        return bytes(audio_data)

    def _send_error(self, code, message):
        self.send_response(code)
        self._set_cors_headers()
        self.end_headers()
        self.wfile.write(message.encode('utf-8'))

    def _set_cors_headers(self):
        self.send_header('Access-Control-Allow-Origin', ALLOWED_ORIGIN)
        self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
