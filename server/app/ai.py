"""Thin, provider-neutral AI layer: transcription, structured generation, embeddings."""
import base64
import json
import logging
import random
import re
import time
from pathlib import Path

import httpx
from pydantic import BaseModel, ValidationError

from .config import settings

log = logging.getLogger("mindvault.ai")


class AIError(Exception):
    """Will not succeed on retry (bad key, refused, unsupported)."""


class Transient(Exception):
    """Worth another attempt later."""


class RateLimited(Exception):
    def __init__(self, seconds: float, who: str):
        self.seconds, self.who = seconds, who
        super().__init__(f"{who} limit reached")


class TooLong(Exception):
    """The model ran out of output room; the caller should send less."""


class BadJSON(Exception):
    """The provider refused the reply because its own JSON validation failed."""


_http = httpx.Client(timeout=httpx.Timeout(300, connect=20))


def _retry_after(r: httpx.Response) -> float:
    h = r.headers.get("retry-after", "")
    try:
        return float(h)
    except ValueError:
        pass
    m = re.search(r'retry(?:Delay"?:\s*"| in )([\d.]+)\s*s', r.text)
    if m:
        return float(m.group(1))
    return 3600 if re.search(r"per ?day", r.text, re.I) else 30


def _post(url: str, key: str, who: str, **kw) -> dict:
    last = ""
    for attempt in range(5):
        try:
            r = _http.post(url, headers={"Authorization": f"Bearer {key}"}, **kw)
        except httpx.HTTPError as e:
            last = type(e).__name__
        else:
            if r.status_code < 300:
                return r.json()
            last = f"HTTP {r.status_code}"
            if r.status_code == 429:
                wait = _retry_after(r)
                if wait > 25 or attempt == 4:
                    raise RateLimited(wait + 2, who)
                time.sleep(wait + random.random())
                continue
            if r.status_code in (401, 403):
                raise AIError(f"The {who} API key was rejected. Check it in the server settings.")
            if r.status_code < 500 and r.status_code != 408:
                log.warning("%s: %s %s", who, r.status_code, r.text[:500])
                # Groq says plainly when a reply was cut off at max_completion_tokens, and its
                # structured-output validator turns that into a 400. That is the same condition as
                # finish_reason "length": the caller should send less, not repeat the same size.
                if r.status_code == 400 and re.search(
                        r"max completion tokens|output was truncated", r.text, re.I):
                    raise TooLong()
                # Groq (and some other OpenAI-compatible services) validate structured output on
                # their own side and answer 400 when the reply does not satisfy the schema instead of
                # returning the text. That is recoverable: ask again without the strict schema.
                if r.status_code == 400 and re.search(
                        r"failed to (?:validate|generate) json|json_validate_failed|failed_generation",
                        r.text, re.I):
                    raise BadJSON()
                raise AIError(f"The {who} service refused the request ({r.status_code}): {_reason(r)}")
        time.sleep(min(2 ** attempt, 15) + random.random())
        for part in (kw.get("files") or {}).values():
            if hasattr(part[1], "seek"):
                part[1].seek(0)
    raise Transient(f"The {who} service is not responding ({last}).")


def _reason(r: httpx.Response) -> str:
    try:
        d = r.json()
        d = d[0] if isinstance(d, list) else d
        return str(d["error"].get("message", ""))[:200]
    except Exception:
        return "no details given"


# ---------- transcription ----------

def transcribe(path: Path, hint: str = "") -> tuple[list[dict], str]:
    """Returns segments with times relative to the start of this file, and the language."""
    if not settings.stt_key:
        raise AIError("Transcription is not set up. Add STT_API_KEY to the server settings.")
    with open(path, "rb") as f:
        data = {"model": settings.stt_model, "response_format": "verbose_json", "temperature": "0",
                "timestamp_granularities[]": "segment"}
        if hint:
            data["prompt"] = hint[:400]
        d = _post(f"{settings.stt_url}/audio/transcriptions", settings.stt_key, "transcription",
                  data=data, files={"file": (path.name, f, "audio/flac")})
    out = []
    for s in d.get("segments") or []:
        t = (s.get("text") or "").strip()
        # Whisper invents text over silence and music; its own confidence fields flag it.
        if not t or (s.get("no_speech_prob", 0) > 0.6 and s.get("avg_logprob", 0) < -1.0):
            continue
        out.append({"start": float(s["start"]), "end": float(s["end"]), "text": t})
    if not d.get("segments") and (d.get("text") or "").strip():
        raise AIError("The transcription model returned no timestamps. Use a Whisper model that supports verbose_json.")
    return out, d.get("language") or ""


# ---------- structured generation ----------

def _strict(schema: dict) -> dict:
    """Pydantic schema -> the plain subset every provider accepts."""
    defs = schema.get("$defs", {})

    def walk(n):
        if isinstance(n, list):
            return [walk(x) for x in n]
        if not isinstance(n, dict):
            return n
        if "$ref" in n:
            return walk(defs[n["$ref"].split("/")[-1]])
        out = {k: walk(v) for k, v in n.items() if k in ("type", "items", "enum", "description")}
        if "properties" in n:
            out["properties"] = {k: walk(v) for k, v in n["properties"].items()}
            out["required"] = list(n["properties"])
            out["additionalProperties"] = False
        return out
    return walk(schema)


_json_mode = "json_schema"  # drops to json_object if the provider rejects schemas
_model: str | None = None  # the model in use; moves down the fallback chain and stays there


def _chain() -> list[str]:
    out = [settings.llm_model]
    for m in settings.llm_fallbacks:
        if m not in out:
            out.append(m)
    return out


def _current() -> str:
    global _model
    if _model is None:
        _model = settings.llm_model
    return _model


def _advance(model: str, why: str) -> str | None:
    """Move to the next model in the chain, and stay there for the life of this process."""
    global _model
    chain = _chain()
    at = chain.index(model) if model in chain else len(chain) - 1
    if at + 1 >= len(chain):
        return None
    _model = chain[at + 1]
    log.warning("AI model: %s is out (%s); moving on to %s", model, why, _model)
    return _model


def _gone(msg: str) -> bool:
    """The provider says this model is not being served: another model can take the same request."""
    return bool(re.search(r"model_not_found|does not exist|no such model|invalid model|decommission|"
                          r"deprecat|not supported|not available", msg, re.I))


def _chat(system: str, content, schema: dict, name: str, max_tokens: int) -> str:
    global _json_mode
    if settings.llm_provider == "anthropic":
        return _claude(system, content, schema, max_tokens)
    d = None
    for _ in range(6):
        model = _current()
        sys = system
        if _json_mode == "json_schema":
            fmt = {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}
        else:
            fmt = {"type": "json_object"}
            sys += "\n\nReply with only a JSON object matching this schema:\n" + json.dumps(schema)
        log.info("AI model: %s for %s", model, name)
        try:
            d = _post(f"{settings.llm_url}/chat/completions", settings.llm_key, "AI model", json={
                "model": model, "response_format": fmt, "max_completion_tokens": max_tokens,
                "messages": [{"role": "system", "content": sys}, {"role": "user", "content": content}]})
            break
        except RateLimited as e:
            # Sitting out a short per-minute wait is cheaper than moving the whole process onto
            # another model, which is slower and stays chosen until a restart. Only a wait long
            # enough to mean "out for today" is worth switching for.
            if e.seconds < 120 or _advance(model, f"{e.who} allowance") is None:
                raise
        except BadJSON:
            # the provider's own validation rejected the reply; ask again in plain JSON mode
            if _json_mode == "json_schema":
                log.warning("%s: provider rejected the structured reply, retrying in json_object mode", name)
                _json_mode = "json_object"
                continue
            raise TooLong()
        except AIError as e:
            if _gone(str(e)) and _advance(model, "not being served") is not None:
                continue
            if _json_mode == "json_schema" and re.search(r"schema|response_format", str(e), re.I):
                _json_mode = "json_object"
                continue
            raise
    if d is None:
        raise Transient("The AI model kept refusing the reply.")
    c = (d.get("choices") or [{}])[0]
    if c.get("finish_reason") == "length":
        raise TooLong()
    text = (c.get("message") or {}).get("content")
    if not text:
        raise Transient("The AI model returned an empty reply.")
    return text


_claude_client = None


def _claude(system: str, content, schema: dict, max_tokens: int) -> str:
    global _claude_client
    import anthropic
    if _claude_client is None:
        _claude_client = anthropic.Anthropic(api_key=settings.llm_key, max_retries=4, timeout=600)
    if isinstance(content, list):
        content = [{"type": "image", "source": {"type": "base64", "media_type": p["image_url"]["url"][5:].split(";")[0],
                                                "data": p["image_url"]["url"].split(",", 1)[1]}}
                   if p["type"] == "image_url" else p for p in content]
    try:
        with _claude_client.messages.stream(
                model=settings.llm_model, max_tokens=max_tokens, system=system,
                messages=[{"role": "user", "content": content}],
                output_config={"format": {"type": "json_schema", "schema": schema}}) as s:
            m = s.get_final_message()
    except anthropic.RateLimitError as e:
        raise RateLimited(float(e.response.headers.get("retry-after") or 60), "AI model")
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
        raise AIError("The AI model API key was rejected. Check it in the server settings.")
    except (anthropic.APIConnectionError, anthropic.InternalServerError) as e:
        raise Transient(f"The AI model service is not responding ({type(e).__name__}).")
    except anthropic.APIStatusError as e:
        raise AIError(f"The AI model service refused the request: {e.message[:200]}")
    if m.stop_reason == "max_tokens":
        raise TooLong()
    if m.stop_reason == "refusal":
        raise AIError("The AI model declined to process this content.")
    return "".join(b.text for b in m.content if b.type == "text")


def generate[T: BaseModel](system: str, content, model: type[T], max_tokens: int | None = None) -> T:
    """Ask for JSON, validate it, and give the model one chance to correct itself."""
    if not settings.llm_key:
        raise AIError("The AI model is not set up. Add LLM_API_KEY to the server settings.")
    max_tokens = max_tokens or settings.llm_max_tokens
    schema = _strict(model.model_json_schema())
    ask = content
    for attempt in range(3):
        text = _chat(system, ask, schema, model.__name__, max_tokens)
        text = re.sub(r"^\s*```(?:json)?|```\s*$", "", text.strip())
        try:
            return model.model_validate_json(text)
        except ValidationError as e:
            log.warning("invalid %s from model (try %d): %s", model.__name__, attempt + 1, str(e)[:300])
            note = f"\n\nYour previous reply was invalid: {str(e)[:600]}\nReturn corrected JSON."
            ask = content + note if isinstance(content, str) else content + [{"type": "text", "text": note}]
    raise Transient("The AI model kept returning unusable results.")


def image_part(path: Path, mime: str) -> dict:
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"}}


# ---------- embeddings ----------

def embed(texts: list[str]) -> list[list[float]] | None:
    """None when no embedding model is configured; search then uses keywords only."""
    if not (settings.embed_model and settings.embed_key):
        return None
    out: list[list[float]] = []
    for i in range(0, len(texts), 64):
        d = _post(f"{settings.embed_url}/embeddings", settings.embed_key, "search index",
                  json={"model": settings.embed_model, "input": texts[i:i + 64]})
        out += [x["embedding"] for x in sorted(d["data"], key=lambda x: x.get("index") or 0)]
    return out
