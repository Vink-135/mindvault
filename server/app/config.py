"""All settings come from environment variables (or a .env file next to the project)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    f = ROOT / ".env"
    if not f.exists():
        return
    for line in f.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


_load_dotenv()
env = os.environ.get
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


class Settings:
    data_dir = Path(env("DATA_DIR", str(ROOT / "data"))).resolve()
    database_url = env("DATABASE_URL", "")
    web_dir = Path(env("WEB_DIR", str(ROOT / "web" / "dist")))
    secure_cookies = env("SECURE_COOKIES", "false").lower() == "true"
    signup_code = env("SIGNUP_CODE", "")

    # Speech to text: any service with an OpenAI-style /audio/transcriptions endpoint.
    stt_key = env("STT_API_KEY", "")
    stt_url = env("STT_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
    stt_model = env("STT_MODEL", "whisper-large-v3-turbo")
    stt_chunk_seconds = int(env("STT_CHUNK_SECONDS", "600"))

    # Language model: "openai" means any OpenAI-compatible API (Gemini, OpenAI, Groq...).
    llm_provider = env("LLM_PROVIDER", "openai").lower()
    llm_key = env("LLM_API_KEY", "")
    llm_url = env("LLM_BASE_URL", GEMINI_URL).rstrip("/")
    llm_model = env("LLM_MODEL", "claude-sonnet-5-6" if llm_provider == "anthropic" else "gemini-3.7-flash")
    # Models to move on to when the one in use runs out of allowance or stops being served.
    # Comma separated, tried in order, and the process stays on whichever one answers.
    llm_fallbacks = [m.strip() for m in env("LLM_FALLBACK_MODELS", "").split(",") if m.strip()]
    embed_key = env("EMBED_API_KEY", "") or (llm_key if llm_provider == "openai" else "")
    embed_url = env("EMBED_BASE_URL", llm_url).rstrip("/")
    embed_model = env("EMBED_MODEL", "gemini-embedding-001" if embed_url == GEMINI_URL else "")

    link_audio = env("ALLOW_LINK_AUDIO", "true").lower() == "true"
    max_upload_mb = int(env("MAX_UPLOAD_MB", "3000"))
    max_hours = float(env("MAX_MEDIA_HOURS", "8"))
    workers = int(env("WORKERS", "2"))
    # Optional egress for yt-dlp. YouTube answers datacentre IPs with a bot check; a proxy fixes that.
    proxy = env("PROXY_URL", "").strip()
    # Ceiling for one model reply. Providers with a small tokens-per-minute budget need this lowered.
    llm_max_tokens = int(env("LLM_MAX_TOKENS", "24000"))
    # How many ranked insights the brief/action-plan step sends in a single request.
    synth_insights = int(env("SYNTH_INSIGHTS", "70"))
    # Public Piped or Invidious bases to try when YouTube refuses this server. Comma separated, empty = off.
    yt_fallback = env("YT_FALLBACK", "").strip()
    # Path to a Netscape cookies.txt for yt-dlp. Empty = no cookies. Mount it as a secret file on Render.
    yt_cookies = env("YT_COOKIES", "").strip()
    # How many insights go into one ranking reply, and one flashcard/quiz reply. Providers with a
    # small reply cap need these low; a provider with a large one can take them up.
    rank_batch = int(env("RANK_BATCH", "10"))
    study_batch = int(env("STUDY_BATCH", "10"))
    parallel = int(env("PARALLEL_CALLS", "3"))
    window_words = int(env("WINDOW_WORDS", "2200"))
    # Ceilings on how much comes back from a long source: insights per extraction window, and the
    # total an item keeps after ranking. A 9,000-word transcript otherwise yields hundreds.
    extract_max = int(env("EXTRACT_MAX", "8"))
    item_max_insights = int(env("ITEM_MAX_INSIGHTS", "40"))

    @property
    def media_dir(self) -> Path:
        p = self.data_dir / "media"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def db_url(self) -> str:
        if self.database_url:
            u = self.database_url
            for old in ("postgres://", "postgresql://"):
                if u.startswith(old):
                    return "postgresql+psycopg://" + u[len(old):]
            return u
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{self.data_dir / 'mindvault.db'}"


settings = Settings()
