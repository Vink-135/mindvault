# MindVault

Turns long videos, podcasts, documents and posts into insights you can read, remember and use.

## Run it on your computer

You need Python 3.12+, ffmpeg and Deno (or Node). On a Mac: `brew install python ffmpeg deno`

1. Get two keys:
   - **Groq**, for transcription: https://console.groq.com/keys
   - **Gemini**, for understanding and search: https://aistudio.google.com/apikey
2. Run `./start.sh` once. It creates a file called `.env`.
3. Put both keys in `.env`, then run `./start.sh` again.
4. Open http://localhost:8000. The terminal also prints the address for a phone on the same Wi-Fi.

With Docker instead: `cp .env.example .env`, add the keys, then `docker compose up --build`.

## Put it online

It is one container that listens on `$PORT` and keeps its data in `/data`. Any host that runs a Dockerfile and offers a persistent disk will do.

- Mount the disk at `/data`. Without it, your vault is lost on every deploy.
- Run exactly one instance, because background jobs run inside it.
- Set `STT_API_KEY`, `LLM_API_KEY`, `SIGNUP_CODE`, `SECURE_COOKIES=true` and `FORWARDED_ALLOW_IPS=*`.

Once it is on https, open it on your phone and choose **Add to Home Screen**. On Android, MindVault then appears in the share menu of other apps. iPhone doesn't let web apps do that.

## What each source needs

| Source | How it is read |
| --- | --- |
| YouTube | Public captions if there are any, otherwise the audio is transcribed |
| Instagram, Apple Podcasts, SoundCloud, Vimeo, X, TikTok | Audio is transcribed, if the platform allows access without signing in |
| Podcast feeds, direct audio links | Audio is transcribed; you choose the episode from a feed |
| MP4, MOV, MP3, M4A, WAV and similar | Uploaded, then transcribed. The file is kept so timestamps can play it |
| PDF, DOCX, TXT, MD, SRT, VTT, articles | Text is read directly. Scanned PDFs are not supported; upload screenshots |
| PNG, JPG, WEBP | Text is read by the AI model |
| Pasted text | Times like `12:40` are recognised, so a copied YouTube transcript keeps its timestamps |

MindVault never signs in, uses cookies or gets around a block. When a link can't be read, the item says why and asks for the file or transcript.

**Before relying on links:** YouTube and Instagram often refuse servers in data centres, so links work far better from a home computer than from a cloud host. Their terms also restrict downloading. Set `ALLOW_LINK_AUDIO=false` to use captions only.

## Costs and limits

- Groq's free tier has hourly and daily audio limits. When one is reached, the item pauses, says when it will continue, and resumes by itself. Finished parts are never sent twice.
- Google may use content sent on Gemini's free tier to improve its products. Use a paid key for private material.
- Prices and limits change. Check https://groq.com/pricing and https://ai.google.dev/gemini-api/docs/pricing

## If something doesn't work

- **A YouTube link fails that used to work:** restart with `./start.sh`, which updates yt-dlp, or rebuild the container.
- **"The API key was rejected":** check `.env`, restart, then press *Try the original again* on the item.
- **Backup:** stop MindVault and copy the `data` folder.

## For developers

See `docs/ARCHITECTURE.md`. Tests: `pip install -r server/requirements-dev.txt`, then `cd server && python -m pytest`. They use a stand-in AI service, so they need no keys, but do need ffmpeg.
Web app: `cd web && npm install && npm run dev`, with the server on port 8000.
