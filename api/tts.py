from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import asyncio
import edge_tts

class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(200)
        self._set_cors_headers()
        self.end_headers()

    def do_GET(self):
        query = parse_qs(urlparse(self.path).query)
        text = query.get('text', [''])[0]
        # По умолчанию женский русский голос Svetlana (мужской: ru-RU-DmitryNeural)
        voice = query.get('voice', ['ru-RU-SvetlanaNeural'])[0]
        rate = query.get('rate', ['+0%'])[0]

        if not text:
            self.send_response(400)
            self._set_cors_headers()
            self.end_headers()
            self.wfile.write(b'Missing "text" parameter')
            return

        try:
            audio_bytes = asyncio.run(self._generate_audio(text, voice, rate))
            self.send_response(200)
            self._set_cors_headers()
            self.send_header('Content-Type', 'audio/mpeg')
            self.send_header('Content-Length', str(len(audio_bytes)))
            self.end_headers()
            self.wfile.write(audio_bytes)
        except Exception as e:
            self.send_response(500)
            self._set_cors_headers()
            self.end_headers()
            self.wfile.write(str(e).encode('utf-8'))

    async def _generate_audio(self, text, voice, rate):
        communicate = edge_tts.Communicate(text, voice, rate=rate)
        audio_data = bytearray()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_data.extend(chunk["data"])
        return bytes(audio_data)

    def _set_cors_headers(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
