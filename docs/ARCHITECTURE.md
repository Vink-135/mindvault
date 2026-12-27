# Architecture and plan

```
Phone (installable web app: React, TypeScript)
   |  /api, session cookie
Server (FastAPI) ---- SQLite or PostgreSQL: vault, jobs, checkpoints
   |                  disk: uploaded media
Worker threads in the same process
   |-- ffmpeg, yt-dlp
   |-- transcription API (Whisper on Groq)
   |-- language model API (Gemini by default; Claude or any OpenAI-compatible service)
```

## Decisions

- **Web app first.** One codebase for iPhone and Android with no store review. All logic sits behind `/api`, so an Expo app can replace the interface without touching the server.
- **Jobs live in the database.** Each transcribed or analysed part is stored in `checkpoints` as soon as it is done. A crash, restart or usage limit resumes from there.
- **One process.** Simple to host for a person or small group. To grow, run `worker.py` separately and use PostgreSQL; claiming a job is already atomic.
- **Keys stay on the server.** The app only learns whether they are set.

## Pipeline (`server/app/pipeline.py`)

1. **Get the content.** Captions, audio, document text or image text, saved as numbered lines with a time or page.
2. **Transcribe.** Audio becomes 16 kHz mono, is cut at pauses into parts of about 10 minutes, and times are shifted back to the full recording.
3. **Extract.** The whole transcript goes to the model in windows of about 2,200 words. The model cites a line number, so timestamps come from the transcript and not from the model. If a reply is cut off, the window is halved and repeated.
4. **Check.** A quote that doesn't occur word for word in the source is removed.
5. **Rank.** All insights are compared; duplicates merge and keep the better evidence.
6. **Write.** Brief, action plan, flashcards and quiz come from the ranked insights only. Notes are assembled by code.
7. **Save** in one transaction, with search vectors.

## Learning rules (`server/app/learning.py`)

- Importing earns no XP. Reading, recalling, answering, writing and applying do, once per thing (reviews once a day).
- An insight counts as read after being open for 3 seconds. Learning time counts only while the app is visible and in use.
- Reviews use SM-2 with a 10-minute relearning step and at most 15 new cards a day.

## Phases

- **Done: 1 and 2.** Core product, learning engine, gamification, dashboard. Also semantic search from phase 3.
- **Phase 3.** Ask My Vault (retrieval over `search.py`, with cited timestamps), knowledge connections (vectors are already stored), weekly report, 5/10/20-minute sessions, idea-to-execution mode.
- **Phase 4.** Knowledge graph, notifications, more integrations, an Expo app if stores matter.

## Known limits

- No password reset yet, because that needs an email service.
- Changing language or style applies to new content only.
- Search reads all of a user's insights for each query. That is fine for thousands; use an index such as pgvector beyond that.
