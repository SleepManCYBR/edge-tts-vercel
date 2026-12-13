# fish-tts-vercel (закрытый прокси)

Принимает только POST с заголовком `X-Tts-Secret` от Cloudflare Worker.
Любой другой запрос (браузер, GET, ?text=..., ?action=voices) получает 404.

Environment Variables (Vercel):
- FISH_API_KEY — ключ Fish Audio
- TTS_SECRET — общий секрет с Cloudflare Worker (тот же, что в Worker)

Никаких HTML-страниц и статических файлов в репозитории быть не должно.
