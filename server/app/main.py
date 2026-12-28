import hashlib
import logging
import os
import re
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import parse_qs

import anyio
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, delete, exists, func, select
from sqlalchemy.exc import IntegrityError

from . import ai, export, learning, prompts, search as finder, sources, worker
from .config import settings
from .db import (Action, Card, Checkpoint, Insight, Item, Login, Question, Segment, Session, User, init_db, now)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
hasher = PasswordHasher()
_DUMMY = hasher.hash("not a real password")
COOKIE, LOGIN_DAYS = "mv_session", 60
HANDOFF, HANDOFF_DAYS = "mv_handoff", 180
YOUTUBE_ORIGIN = re.compile(r"^https://([a-z0-9-]+\.)*(youtube\.com|youtu\.be)$", re.I)
CORE = ("critical", "high")


@asynccontextmanager
async def lifespan(_):
    init_db()
    worker.start()
    yield
    worker.stop()


app = FastAPI(title="MindVault", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def headers(request: Request, call_next):
    # Cookies are SameSite=Lax; this also stops cross-site writes from older browsers.
    # /import is the one cross-site write we take: the YouTube bookmarklet posts to it. That route
    # checks its own Origin and handoff cookie before it reads anything.
    if request.method not in ("GET", "HEAD") and request.url.path != "/import" \
            and request.headers.get("sec-fetch-site", "same-origin") == "cross-site":
        return JSONResponse({"detail": "Cross-site request blocked."}, 403)
    r = await call_next(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    r.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api") and "cache-control" not in r.headers:
        r.headers["Cache-Control"] = "no-store"
    return r


def session():
    with Session.begin() as db:
        yield db


def current(request: Request, db=Depends(session, scope="function")) -> User:
    t = request.cookies.get(COOKIE, "")
    row = db.get(Login, hashlib.sha256(t.encode()).hexdigest()) if t else None
    if not row or row.expires_at < now():
        raise HTTPException(401, "Sign in to continue.")
    return db.get(User, row.user_id)


DB = Annotated[object, Depends(session, scope="function")]
Me = Annotated[User, Depends(current, scope="function")]

# ---------- accounts ----------

_tries: dict[str, deque] = defaultdict(deque)


def throttle(key: str, limit: int = 10, window: int = 900) -> None:
    q = _tries[key]
    while q and q[0] < time.time() - window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many attempts. Wait 15 minutes and try again.")
    q.append(time.time())


class Credentials(BaseModel):
    email: str = Field(max_length=254, pattern=r"^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$")
    password: str = Field(min_length=8, max_length=200)
    name: str = Field("", max_length=80)
    code: str = ""


def sign_in(db, user: User, response: Response) -> dict:
    token = secrets.token_urlsafe(32)
    db.execute(delete(Login).where(Login.expires_at < now()))
    db.add(Login(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user.id,
                 expires_at=now() + LOGIN_DAYS * 86400))
    response.set_cookie(COOKIE, token, max_age=LOGIN_DAYS * 86400, httponly=True, samesite="lax",
                        secure=settings.secure_cookies, path="/")
    set_handoff(response, db, user.id)
    return profile(user)


def handoff_user(db, token: str) -> User | None:
    """The person behind the bookmarklet's handoff cookie, while that cookie is still good."""
    if not token:
        return None
    row = db.get(Login, hashlib.sha256(token.encode()).hexdigest())
    if not row or row.expires_at < now():
        return None
    return db.get(User, row.user_id)


def set_handoff(response: Response, db, user_id: str) -> None:
    """A cookie for the YouTube bookmarklet, which posts to us from another site.

    It is SameSite=None so that cross-site post can carry it, HttpOnly, and scoped to /import so
    no other route ever sees it. The route refuses every origin that is not YouTube.
    """
    token = secrets.token_urlsafe(32)
    db.add(Login(token_hash=hashlib.sha256(token.encode()).hexdigest(), user_id=user_id,
                 expires_at=now() + HANDOFF_DAYS * 86400))
    response.set_cookie(HANDOFF, token, max_age=HANDOFF_DAYS * 86400, httponly=True,
                        samesite="none" if settings.secure_cookies else "lax",
                        secure=settings.secure_cookies, path="/import")


def profile(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "settings": u.settings or {},
            "ready": {"transcription": bool(settings.stt_key), "ai": bool(settings.llm_key),
                      "meaning_search": bool(settings.embed_model and settings.embed_key)}}


@app.get("/api/start")
def start_info():
    return {"code_needed": bool(settings.signup_code), "goals": {k: v[0] for k, v in prompts.GOALS.items()}}


@app.post("/api/signup")
def signup(c: Credentials, request: Request, response: Response, db: DB):
    throttle(f"signup:{request.client.host}", 20)
    if settings.signup_code and not secrets.compare_digest(c.code.strip().encode(), settings.signup_code.encode()):
        raise HTTPException(403, "That invite code isn't right.")
    email = c.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists. Sign in instead.")
    u = User(email=email, name=c.name.strip(), password_hash=hasher.hash(c.password), settings={})
    db.add(u)
    db.flush()
    return sign_in(db, u, response)


@app.post("/api/login")
def login(c: Credentials, request: Request, response: Response, db: DB):
    email = c.email.strip().lower()
    throttle(f"login:{request.client.host}:{email}")
    u = db.scalar(select(User).where(User.email == email))
    try:
        hasher.verify(u.password_hash if u else _DUMMY, c.password)
        if not u:
            raise VerificationError()
    except VerificationError:
        raise HTTPException(401, "The email or password isn't right.")
    _tries.pop(f"login:{request.client.host}:{email}", None)
    return sign_in(db, u, response)


@app.post("/api/logout")
def logout(request: Request, response: Response, db: DB):
    db.execute(delete(Login).where(Login.token_hash == hashlib.sha256(
        request.cookies.get(COOKIE, "").encode()).hexdigest()))
    response.delete_cookie(COOKIE, path="/")
    return {}


@app.get("/api/me")
def me(u: Me, request: Request, response: Response, db: DB):
    if not handoff_user(db, request.cookies.get(HANDOFF, "")):
        set_handoff(response, db, u.id)  # so the bookmarklet works after any ordinary visit
    return profile(u)


class Prefs(BaseModel):
    goals: list[str] | None = None
    style: Literal["direct", "story", "analytical", "coach"] | None = None
    difficulty: Literal["easy", "standard", "advanced"] | None = None
    length: Literal["short", "medium", "long"] | None = None
    language: Literal["en", "hi", "hinglish"] | None = None
    minutes: int | None = Field(None, ge=5, le=120)
    tz: str | None = Field(None, max_length=60)
    onboarded: bool | None = None


class MePatch(BaseModel):
    name: str | None = Field(None, max_length=80)
    settings: Prefs | None = None


@app.patch("/api/me")
def patch_me(p: MePatch, u: Me, db: DB):
    if p.name is not None:
        u.name = p.name.strip()
    if p.settings:
        new = p.settings.model_dump(exclude_none=True)
        if "goals" in new:
            new["goals"] = [g for g in new["goals"] if g in prompts.GOALS]
        u.settings = {**(u.settings or {}), **new}
    return profile(u)


@app.delete("/api/me")
def delete_me(c: Credentials, u: Me, db: DB, response: Response):
    try:
        hasher.verify(u.password_hash, c.password)
    except VerificationError:
        raise HTTPException(403, "The password isn't right.")
    for it in db.scalars(select(Item).where(Item.user_id == u.id)):
        worker.remove_files(it.id, it.media)
    db.execute(delete(User).where(User.id == u.id))
    response.delete_cookie(COOKIE, path="/")
    return {}


# ---------- importing ----------

def need_ai(audio: bool = False) -> None:
    if not settings.llm_key:
        raise HTTPException(503, "Processing isn't set up on this server yet. Add LLM_API_KEY, then restart.")
    if audio and not settings.stt_key:
        raise HTTPException(503, "Transcription isn't set up on this server yet. Add STT_API_KEY, then restart.")


def add_item(db, u: User, key: str, **values) -> tuple[Item, bool]:
    if old := db.scalar(select(Item).where(Item.user_id == u.id, Item.source_key == key)):
        return old, True
    it = Item(user_id=u.id, source_key=key, **values)
    try:
        with db.begin_nested():
            db.add(it)
    except IntegrityError:
        return db.scalar(select(Item).where(Item.user_id == u.id, Item.source_key == key)), True
    return it, False


class LinkIn(BaseModel):
    url: str = Field(max_length=2000)


@app.post("/api/preview")
def preview(p: LinkIn, u: Me):
    """What is behind this link, before spending anything on it. Estimates are labelled as such in the app."""
    throttle(f"preview:{u.id}", 60, 600)
    try:
        kind, url, key = sources.identify(p.url)
        out = {"kind": kind, "url": url, "title": "", "creator": "", "duration": None, "captions": None, "episodes": None}
        with Session() as db:
            old = db.scalar(select(Item.id).where(Item.user_id == u.id, Item.source_key == key))
        if old:
            return out | {"existing": old}
        if kind != "link":
            info = sources.platform_info(url, kind)
            out |= sources.summary_of(info)
            subs = {k for k in info.get("subtitles") or {} if k != "live_chat"}
            out["captions"] = bool(subs or info.get("automatic_captions"))
        else:
            got = sources.open_link(url)
            out |= {"title": got["title"], "creator": got.get("creator", ""), "kind": got["type"]}
            if got["type"] == "feed":
                out["episodes"] = got["episodes"]
            if got["type"] == "article":
                out["words"] = len(got["text"].split())
    except (sources.NeedsFile, sources.BadInput) as e:
        raise HTTPException(422, str(e))
    d = out["duration"]
    if d:
        # Rough: captions skip transcription; otherwise allow for download, audio and model time.
        out["estimate_minutes"] = max(1, round(d / 60 * (0.03 if out["captions"] else 0.07) + 1))
    return out


class NewItem(BaseModel):
    url: str = Field("", max_length=2000)
    text: str = Field("", max_length=3_000_000)
    title: str = Field("", max_length=300)
    creator: str = Field("", max_length=200)
    kind: Literal["", "podcast"] = ""


def text_item(db, u: User, text: str, title: str = "", creator: str = "", url: str = "") -> tuple[Item, bool]:
    """A pasted transcript: one shape whether a person pasted it or the bookmarklet did."""
    text = text.strip()
    if len(text.split()) < 25:
        raise HTTPException(422, "Paste at least a few sentences so there is something to learn from.")
    flat = re.sub(r"\s+", " ", text).strip()
    key = "text:" + hashlib.sha256(flat.encode()).hexdigest()[:32]
    title = title.strip()
    return add_item(db, u, key, kind="text", title=title or flat[:60], creator=creator.strip(),
                    url=url if re.match(r"https?://", url) else "",
                    meta={"pasted": text} | ({} if title else {"weak_title": True}))


@app.post("/api/items")
def create_item(p: NewItem, u: Me, db: DB):
    need_ai()
    if p.text.strip():
        it, dup = text_item(db, u, p.text, p.title, p.creator, p.url)
    else:
        try:
            kind, url, key = sources.identify(p.url)
        except sources.BadInput as e:
            raise HTTPException(422, str(e))
        it, dup = add_item(db, u, key, kind=p.kind or kind, url=url, title=p.title.strip() or url, creator=p.creator.strip())
        if dup and it.status == "failed":
            it.status, it.run_at, it.attempts, it.message = "queued", 0, 0, ""
    db.commit()
    worker.wake()
    return {"id": it.id, "duplicate": dup}


NOTICE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>MindVault</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f6f6f4;color:#1c1c1c;
font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:480px;padding:32px}h1{font-size:22px;margin:0 0 12px}p{margin:0 0 14px;color:#444}
a{color:#1c1c1c}</style></head><body><main><h1>__TITLE__</h1><p>__MESSAGE__</p>
<p><a href="/">Open MindVault</a></p></main></body></html>"""


def notice(title: str, message: str, status: int) -> HTMLResponse:
    return HTMLResponse(NOTICE.replace("__TITLE__", title).replace("__MESSAGE__", message), status_code=status)


def youtube_cors(r: Response, request: Request) -> Response:
    """The bookmarklet reads our answer with fetch, so it needs this one origin allowed."""
    origin = request.headers.get("origin", "")
    if YOUTUBE_ORIGIN.match(origin):
        r.headers["Access-Control-Allow-Origin"] = origin
        r.headers["Access-Control-Allow-Credentials"] = "true"
        r.headers["Vary"] = "Origin"
    return r


@app.post("/import")
async def bookmarklet_import(request: Request, db: DB):
    """Where the YouTube bookmarklet posts a transcript.

    Two shapes, one body: the bookmarklet's fetch gets JSON and opens the item itself, and a plain
    form post gets a redirect. Neither puts the transcript in the address bar or the history, and
    a reload of the page it lands on is an ordinary GET.
    """
    want_json = "application/json" in request.headers.get("accept", "")

    def fail(status: int, title: str, message: str):
        if want_json:
            return youtube_cors(JSONResponse({"title": title, "detail": message}, status_code=status), request)
        return notice(title, message, status)

    if not YOUTUBE_ORIGIN.match(request.headers.get("origin", "")):
        return fail(403, "Not from YouTube", "This address only takes transcripts posted from a YouTube page.")
    u = handoff_user(db, request.cookies.get(HANDOFF, ""))
    if not u:
        return fail(409, "MindVault didn't recognise this browser",
                    "Open MindVault once here and sign in, then click the Transcript bookmark again. "
                    "The transcript is still on the YouTube tab, so nothing is lost.")
    raw = await request.body()
    if len(raw) > 4_000_000:
        return fail(413, "That transcript is too long", "The bookmarklet sent more than 4 MB of text.")
    form = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
    field = lambda k: (form.get(k) or [""])[0].strip()
    if not field("text"):
        return fail(422, "No transcript arrived", "The bookmarklet sent an empty page. Try again from the video.")
    try:
        throttle(f"import:{u.id}", 40, 600)
    except HTTPException as e:
        return fail(e.status_code, "Slow down", str(e.detail))
    try:
        it, dup = text_item(db, u, field("text"), field("title"), field("creator"), field("url"))
    except HTTPException as e:
        return fail(e.status_code, "Nothing to read there", str(e.detail))
    db.flush()  # the item has its id now, so the answer can name it
    if want_json:
        db.commit()
        worker.wake()
        return youtube_cors(JSONResponse({"id": it.id, "duplicate": dup, "url": f"/item/{it.id}"}), request)
    r = RedirectResponse(f"/item/{it.id}", status_code=303)
    sign_in(db, u, r)  # the new tab arrives signed in even though this post carried no session
    db.commit()
    worker.wake()
    return r


async def receive(request: Request, name: str) -> tuple[Path, str]:
    """Stream the body straight to disk, so a 2 GB video never sits in memory."""
    ext = Path(name).suffix.lower()
    if ext not in sources.ALLOWED:
        raise HTTPException(415, f"{ext or 'This'} files aren't supported. Use MP4, MOV, MP3, M4A, WAV, PDF, DOCX, TXT, SRT, PNG or JPG.")
    limit = settings.max_upload_mb * 2 ** 20
    if int(request.headers.get("content-length") or 0) > limit:
        raise HTTPException(413, f"This file is over the {settings.max_upload_mb} MB limit.")
    path = settings.media_dir / f"up_{secrets.token_hex(8)}{ext}"
    h, size = hashlib.sha256(), 0
    try:
        async with await anyio.open_file(path, "wb") as f:
            async for part in request.stream():
                size += len(part)
                if size > limit:
                    raise HTTPException(413, f"This file is over the {settings.max_upload_mb} MB limit.")
                h.update(part)
                await f.write(part)
        if not size:
            raise HTTPException(422, "The file is empty.")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path, h.hexdigest()[:32]


@app.post("/api/uploads")
async def upload(request: Request, u: Me, name: Annotated[str, Query(max_length=300)]):
    kind = sources.ext_kind(name)
    need_ai(kind in ("audio", "video"))
    path, digest = await receive(request, name)

    def save():
        with Session.begin() as db:
            return add_item(db, db.get(User, u.id), f"file:{digest}", kind=kind, media=str(path),
                            title=re.sub(r"[_\s]+", " ", Path(name).stem).strip()[:300] or "Untitled",
                            meta={"file": name, "weak_title": kind == "image"})
    it, dup = await anyio.to_thread.run_sync(save)
    if dup:
        path.unlink(missing_ok=True)
    worker.wake()
    return {"id": it.id, "duplicate": dup}


def own(db, u: User, model, ident: str):
    x = db.get(model, ident)
    if not x or x.user_id != u.id:
        raise HTTPException(404, "That isn't in your vault. It may have been deleted.")
    return x


def restart(db, it: Item) -> None:
    db.execute(delete(Checkpoint).where(Checkpoint.item_id == it.id))
    db.execute(delete(Segment).where(Segment.item_id == it.id))
    it.status, it.run_at, it.attempts, it.message, it.progress, it.stage = "queued", 0, 0, "", 0, ""


@app.post("/api/items/{item_id}/retry")
def retry(item_id: str, u: Me, db: DB):
    it = own(db, u, Item, item_id)
    if it.status in ("failed", "needs_file", "waiting"):
        it.status, it.run_at, it.attempts, it.message = "queued", 0, 0, ""
        db.commit()
        worker.wake()
    return {}


@app.post("/api/items/{item_id}/file")
async def supply_file(item_id: str, request: Request, u: Me, name: Annotated[str, Query(max_length=300)]):
    """The fallback when a link can't be read: same item, same link, content from the user."""
    kind = sources.ext_kind(name)
    need_ai(kind in ("audio", "video"))

    def check():
        with Session() as db:
            if own(db, u, Item, item_id).status not in ("needs_file", "failed"):
                raise HTTPException(409, "This item doesn't need a file.")
    await anyio.to_thread.run_sync(check)
    path, _ = await receive(request, name)

    def save():
        with Session.begin() as db:
            it = own(db, u, Item, item_id)
            worker.remove_files(it.id, it.media)
            it.media = str(path)
            it.meta = {k: v for k, v in it.meta.items() if k not in ("cuts", "pasted")} | {"file": name}
            if it.kind == "link":
                it.kind = kind
            restart(db, it)
    await anyio.to_thread.run_sync(save)
    worker.wake()
    return {}


class TextIn(BaseModel):
    text: str = Field(max_length=3_000_000)


@app.post("/api/items/{item_id}/text")
def supply_text(item_id: str, p: TextIn, u: Me, db: DB):
    it = own(db, u, Item, item_id)
    if it.status not in ("needs_file", "failed"):
        raise HTTPException(409, "This item doesn't need a transcript.")
    if len(p.text.split()) < 25:
        raise HTTPException(422, "That's too short to be the transcript. Paste all of it.")
    it.meta = {k: v for k, v in it.meta.items() if k != "cuts"} | {"pasted": p.text}
    restart(db, it)
    db.commit()
    worker.wake()
    return {}


# ---------- vault ----------

def insight_out(i: Insight, it: Item | None = None) -> dict:
    d = {k: getattr(i, k) for k in ("id", "item_id", "start", "page", "also_at", "title", "idea", "simple", "why", "example",
                                    "apply", "quote", "category", "subcategory", "tags", "tier", "importance", "usefulness",
                                    "novelty", "score", "read_seconds", "saved", "highlighted", "note", "read_at",
                                    "applied_at", "line")}
    if it:
        d["source"] = {"title": it.title, "creator": it.creator, "kind": it.kind, "url": it.url}
    return d


def action_out(a: Action | None) -> dict | None:
    return a and {k: getattr(a, k) for k in ("id", "item_id", "insight_id", "kind", "text", "detail", "area", "done_at")}


def item_rows(db, stmt) -> list[dict]:
    items = db.scalars(stmt).all()
    ids = [i.id for i in items]
    core = Insight.tier.in_(CORE)
    stats = {r[0]: r[1:] for r in db.execute(
        select(Insight.item_id, func.count(), func.sum(case((core, 1), else_=0)),
               func.sum(case((core & Insight.read_at.is_not(None), 1), else_=0)),
               func.sum(case((core, Insight.read_seconds), else_=0)))
        .where(Insight.item_id.in_(ids)).group_by(Insight.item_id))}
    marks = defaultdict(list)
    for iid, line, start, tier in db.execute(select(Insight.item_id, Insight.line, Insight.start, Insight.tier).where(
            Insight.item_id.in_(ids), core).order_by(Insight.line)):
        marks[iid].append((line, start, tier))
    ends = dict(db.execute(select(Segment.item_id, func.max(Segment.idx)).where(Segment.item_id.in_(ids))
                           .group_by(Segment.item_id)).all())
    out = []
    for i in items:
        n, c, read, secs = stats.get(i.id, (0, 0, 0, 0))
        span = i.duration or 0
        out.append({k: getattr(i, k) for k in ("id", "kind", "title", "creator", "url", "duration", "words", "folder", "saved",
                                               "status", "stage", "progress", "message", "created_at", "run_at")} | {
            "insights": n, "core": c, "read": read, "read_seconds": secs, "value": i.brief.get("value_score"),
            "marks": [[round(min(1, s / span) if span and s is not None else ln / max(1, ends.get(i.id, 1)), 4),
                       int(t == "critical")] for ln, s, t in marks[i.id]]})
    return out


class Filters(BaseModel):
    category: str = ""
    subcategory: str = ""
    kind: str = ""
    tier: str = ""
    days: int = 0
    applied: Literal["", "yes", "no"] = ""
    saved: Literal["", "yes", "no"] = ""
    folder: str = ""
    limit: int = Field(50, le=200)
    offset: int = 0


def insight_filters(f: Filters) -> list:
    c = []
    if f.category:
        c.append(Insight.category == f.category)
    if f.subcategory:
        c.append(Insight.subcategory == f.subcategory)
    if f.tier:
        c.append(Insight.tier == f.tier)
    if f.applied:
        c.append(Insight.applied_at.is_not(None) if f.applied == "yes" else Insight.applied_at.is_(None))
    return c


def item_filters(f: Filters) -> list:
    c = []
    if f.kind:
        c.append(Item.kind == f.kind)
    if f.days:
        c.append(Item.created_at > now() - f.days * 86400)
    if f.folder:
        c.append(Item.folder == f.folder)
    return c


@app.get("/api/items")
def items(u: Me, db: DB, f: Annotated[Filters, Query()]):
    q = select(Item).where(Item.user_id == u.id, *item_filters(f))
    if f.saved:
        q = q.where(Item.saved.is_(f.saved == "yes"))
    if ins := insight_filters(f):
        q = q.where(exists().where(Insight.item_id == Item.id, *ins))
    return item_rows(db, q.order_by(Item.created_at.desc()).limit(f.limit).offset(f.offset))


@app.get("/api/insights")
def insights(u: Me, db: DB, f: Annotated[Filters, Query()]):
    q = select(Insight, Item).join(Item, Item.id == Insight.item_id).where(
        Insight.user_id == u.id, *item_filters(f), *insight_filters(f))
    if f.saved:
        q = q.where(Insight.saved.is_(f.saved == "yes"))
    if not f.tier and f.saved != "yes" and f.applied != "yes":
        q = q.where(Insight.tier.in_(CORE))
    return [insight_out(i, it) for i, it in db.execute(q.order_by(
        Insight.score.desc(), Insight.id).limit(f.limit).offset(f.offset))]


@app.get("/api/filters")
def filter_values(u: Me, db: DB):
    cats = defaultdict(list)
    for c, s, _ in db.execute(select(Insight.category, Insight.subcategory, func.count()).where(Insight.user_id == u.id)
                              .group_by(Insight.category, Insight.subcategory).order_by(func.count().desc())):
        cats[c].append(s)
    return {"categories": cats,
            "kinds": db.scalars(select(Item.kind).where(Item.user_id == u.id).distinct()).all(),
            "folders": db.scalars(select(Item.folder).where(Item.user_id == u.id, Item.folder != "").distinct()).all()}


@app.get("/api/items/{item_id}")
def item(item_id: str, u: Me, db: DB):
    it = own(db, u, Item, item_id)
    if it.status == "ready" and not it.opened_at:
        it.opened_at = now()
    d = item_rows(db, select(Item).where(Item.id == it.id))[0]
    meta = {k: v for k, v in it.meta.items() if k not in ("pasted", "cuts", "weak_title")}
    d |= {"brief": it.brief, "notes": it.notes, "thoughts": it.thoughts, "meta": meta, "ready_at": it.ready_at,
          "playable": bool(it.media) and it.kind in ("audio", "video") or
          bool(it.media) and sources.ext_kind(it.media) in ("audio", "video")}
    d["insight_list"] = [insight_out(i) for i in db.scalars(select(Insight).where(Insight.item_id == it.id).order_by(Insight.line))]
    d["actions"] = [action_out(a) for a in db.scalars(select(Action).where(Action.item_id == it.id).order_by(Action.pos))]
    d["cards"] = db.scalar(select(func.count()).select_from(Card).where(Card.item_id == it.id))
    d["questions"] = db.scalar(select(func.count()).select_from(Question).where(Question.item_id == it.id))
    return d


@app.get("/api/items/{item_id}/status")
def item_status(item_id: str, u: Me, db: DB):
    it = own(db, u, Item, item_id)
    return {k: getattr(it, k) for k in ("id", "status", "stage", "progress", "message", "run_at", "title", "duration")}


class ItemPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=300)
    creator: str | None = Field(None, max_length=200)
    folder: str | None = Field(None, max_length=80)
    notes: str | None = Field(None, max_length=500_000)
    thoughts: str | None = Field(None, max_length=100_000)
    saved: bool | None = None


@app.patch("/api/items/{item_id}")
def patch_item(item_id: str, p: ItemPatch, u: Me, db: DB):
    it = own(db, u, Item, item_id)
    ch = p.model_dump(exclude_none=True)
    xp = 0
    if any(k in ch and len(ch[k].strip()) > 20 and ch[k] != getattr(it, k) for k in ("notes", "thoughts")):
        xp = learning.award(db, u, "note", f"{it.id}:{learning.day_of(u)}")
    for k, v in ch.items():
        setattr(it, k, v.strip() if k in ("title", "creator", "folder") else v)
    return {"xp": xp}


@app.delete("/api/items/{item_id}")
def delete_item(item_id: str, u: Me, db: DB):
    it = own(db, u, Item, item_id)
    media = it.media
    db.execute(delete(Item).where(Item.id == it.id))
    db.commit()
    worker.remove_files(item_id, media)
    return {}


@app.get("/api/items/{item_id}/transcript")
def transcript(item_id: str, u: Me, db: DB, offset: int = 0, limit: Annotated[int, Query(le=500)] = 200):
    own(db, u, Item, item_id)
    total = db.scalar(select(func.count()).select_from(Segment).where(Segment.item_id == item_id))
    rows = db.scalars(select(Segment).where(Segment.item_id == item_id).order_by(Segment.idx).offset(max(0, offset)).limit(limit))
    return {"total": total, "lines": [{"n": s.idx, "start": s.start, "page": s.page, "text": s.text} for s in rows]}


@app.get("/api/items/{item_id}/media")
def media(item_id: str, u: Me, db: DB):
    it = own(db, u, Item, item_id)
    if not it.media or not Path(it.media).exists() or sources.ext_kind(it.media) not in ("audio", "video"):
        raise HTTPException(404, "The original file isn't stored.")
    return FileResponse(it.media, headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/items/{item_id}/export.{fmt}")
def export_item(item_id: str, fmt: Literal["md", "pdf"], u: Me, db: DB):
    it = own(db, u, Item, item_id)
    ins = db.scalars(select(Insight).where(Insight.item_id == it.id).order_by(Insight.line)).all()
    name = re.sub(r"[^A-Za-z0-9 _-]+", "", it.title).strip()[:80] or "MindVault notes"
    data = export.pdf(it, ins) if fmt == "pdf" else export.markdown(it, ins)
    return Response(data, media_type="application/pdf" if fmt == "pdf" else "text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}.{fmt}"'})


# ---------- learning ----------

class InsightPatch(BaseModel):
    saved: bool | None = None
    highlighted: bool | None = None
    applied: bool | None = None
    note: str | None = Field(None, max_length=20_000)


@app.patch("/api/insights/{ident}")
def patch_insight(ident: str, p: InsightPatch, u: Me, db: DB):
    i, xp = own(db, u, Insight, ident), 0
    if p.saved is not None:
        i.saved = p.saved
    if p.highlighted is not None:
        i.highlighted = p.highlighted
    if p.note is not None:
        i.note = p.note
        if len(p.note.strip()) > 20:
            xp += learning.award(db, u, "note", f"{i.id}:{learning.day_of(u)}")
    if p.applied is True and not i.applied_at:
        i.applied_at = now()
        xp += learning.award(db, u, "apply", i.id)
    elif p.applied is False:
        i.applied_at = None
        learning.revoke(db, u, "apply", i.id)
    return {"xp": xp, "insight": insight_out(i)}


@app.get("/api/insights/{ident}")
def get_insight(ident: str, u: Me, db: DB):
    i = own(db, u, Insight, ident)
    return insight_out(i, db.get(Item, i.item_id))


@app.post("/api/insights/{ident}/read")
def read_insight(ident: str, u: Me, db: DB):
    i = own(db, u, Insight, ident)
    if i.read_at and i.read_at < learning.day_start(u) - 4 * 86400:
        return {"xp": learning.award(db, u, "revisit", f"{i.id}:{learning.day_of(u)}")}
    if i.read_at:
        return {"xp": 0}
    i.read_at = now()
    xp = learning.award(db, u, "read", i.id)
    db.flush()
    return {"xp": xp + learning.finish_item(db, u, db.get(Item, i.item_id))}


class Done(BaseModel):
    done: bool


@app.patch("/api/actions/{ident}")
def patch_action(ident: str, p: Done, u: Me, db: DB):
    a, xp = own(db, u, Action, ident), 0
    if p.done and not a.done_at:
        a.done_at = now()
        xp = learning.award(db, u, "action", a.id)
    elif not p.done:
        a.done_at = None
        learning.revoke(db, u, "action", a.id)
    return {"xp": xp}


class Ping(BaseModel):
    seconds: int = Field(ge=1, le=60)


@app.post("/api/ping")
def ping(p: Ping, u: Me, db: DB):
    learning.ping(db, u, p.seconds)
    return {}


def processed(db, u: User) -> dict:
    n, c = db.execute(select(func.count(), func.count(func.distinct(Insight.category))).where(Insight.user_id == u.id)).one()
    return {"items": db.scalar(select(func.count()).select_from(Item).where(Item.user_id == u.id, Item.status == "ready")),
            "insights": n, "categories": c,
            "applied": sum(learning.counts(db, u).get(k, 0) for k in ("apply", "action"))}


@app.get("/api/home")
def home(u: Me, db: DB):
    feed = learning.brain_feed(db, u)
    it = {i.id: i for i in db.scalars(select(Item).where(Item.id.in_(
        [x.item_id for x in [*feed["top"], feed["forgotten"], feed["action"]] if x])))}
    recent = item_rows(db, select(Item).where(Item.user_id == u.id).order_by(Item.created_at.desc()).limit(6))
    going = item_rows(db, select(Item).where(Item.user_id == u.id, Item.status == "ready", Item.opened_at.is_not(None))
                      .order_by(Item.opened_at.desc()).limit(20))
    act = action_out(feed["action"])
    return {"streak": learning.streak(db, u), "level": learning.level(learning.total_xp(db, u)),
            "minutes": learning.seconds_today(db, u) // 60, "minutes_goal": learning.minutes_goal(u),
            "due": len(learning.due_cards(db, u)), "totals": processed(db, u), "quests": learning.quests(db, u),
            "feed": {"top": [insight_out(i, it[i.item_id]) for i in feed["top"]],
                     "forgotten": feed["forgotten"] and insight_out(feed["forgotten"], it[feed["forgotten"].item_id]),
                     "action": act and act | {"source": it[act["item_id"]].title}},
            "continue": next((i for i in going if 0 < i["read"] < i["core"]), None) or
            next((i for i in recent if i["status"] == "ready" and not i["read"]), None),
            "recent": recent}


@app.get("/api/explore")
def explore(u: Me, db: DB):
    out: dict[str, dict] = {}
    read = func.sum(case((Insight.read_at.is_not(None), 1), else_=0))
    fresh = func.sum(case((Insight.read_at.is_(None) & Insight.tier.in_(CORE), 1), else_=0))
    for c, s, n, r, f in db.execute(select(Insight.category, Insight.subcategory, func.count(), read, fresh).where(
            Insight.user_id == u.id).group_by(Insight.category, Insight.subcategory)):
        x = out.setdefault(c, {"name": c, "insights": 0, "read": 0, "topics": []})
        x["insights"] += n
        x["read"] += r
        x["topics"].append({"name": s or "General", "key": s, "insights": n, "read": r, "fresh": f})
    mine = learning.goal_fields(u)
    for x in out.values():
        x["topics"].sort(key=lambda t: -t["insights"])
        nxt = max(x["topics"], key=lambda t: t["fresh"])
        x["next"], x["goal"] = nxt["name"] if nxt["fresh"] else None, x["name"] in mine
    return {"categories": sorted(out.values(), key=lambda x: (-x["goal"], -x["insights"])),
            "untouched": [f for f in prompts.FIELDS if f in mine and f not in out]}


@app.get("/api/search")
def search(q: Annotated[str, Query(min_length=2, max_length=300)], u: Me, db: DB):
    got = finder.search(db, u.id, q)
    rows = {i.id: (i, it) for i, it in db.execute(select(Insight, Item).join(Item, Item.id == Insight.item_id)
                                                  .where(Insight.id.in_(got["ids"])))}
    return {"mode": got["mode"], "insights": [insight_out(*rows[i]) for i in got["ids"] if i in rows],
            "lines": [{"item_id": it.id, "title": it.title, "n": s.idx, "start": s.start, "page": s.page, "text": s.text}
                      for s, it in finder.transcript(db, u.id, q)]}


def _wait(seconds: float) -> str:
    if seconds < 3600:
        return f"{round(seconds / 60)} min"
    d = seconds / 86400
    return f"{round(d)} day{'s' * (round(d) != 1)}" if d < 45 else f"{round(d / 30)} months"


@app.get("/api/cards")
def cards(u: Me, db: DB, item: str = ""):
    got = learning.due_cards(db, u, item=item)
    info = {i.id: (i, t) for i, t in db.execute(select(Insight, Item.title).join(Item, Item.id == Insight.item_id)
                                                .where(Insight.id.in_([c.insight_id for c in got])))}
    return [{"id": c.id, "front": c.front, "back": c.back, "insight_id": c.insight_id, "item_id": c.item_id,
             "insight": info[c.insight_id][0].title, "source": info[c.insight_id][1], "start": info[c.insight_id][0].start,
             "next": [_wait(learning.schedule(c, r)[2]) for r in (1, 2, 3, 4)]} for c in got]


class Rating(BaseModel):
    rating: int = Field(ge=1, le=4)


@app.post("/api/cards/{ident}")
def rate(ident: str, p: Rating, u: Me, db: DB):
    return {"xp": learning.review(db, u, own(db, u, Card, ident), p.rating)}


@app.get("/api/quiz")
def quiz(u: Me, db: DB, item: str = "", n: Annotated[int, Query(ge=1, le=30)] = 8):
    q = select(Question, Item.title).join(Item, Item.id == Question.item_id).where(Question.user_id == u.id)
    if item:
        q = q.where(Question.item_id == item)
    # Unanswered and often-missed questions first.
    q = q.order_by(Question.asked > 0, (Question.correct * 1.0) / (Question.asked + 1), Question.last_at, func.random()).limit(n)
    return [{"id": x.id, "kind": x.kind, "question": x.question, "options": x.options, "insight_id": x.insight_id,
             "item_id": x.item_id, "source": t} for x, t in db.execute(q)]


class Choice(BaseModel):
    choice: int


@app.post("/api/quiz/{ident}")
def answer(ident: str, p: Choice, u: Me, db: DB):
    q = own(db, u, Question, ident)
    ok = p.choice == q.answer
    q.asked, q.correct, q.last_at = q.asked + 1, q.correct + ok, now()
    return {"correct": ok, "answer": q.answer, "explanation": q.explanation,
            "xp": learning.award(db, u, "quiz", f"{q.id}:{learning.day_of(u)}") if ok else 0}


@app.get("/api/explain")
def explain_prompt(u: Me, db: DB):
    """An insight already read, to explain back."""
    r = db.execute(select(Insight, Item).join(Item, Item.id == Insight.item_id).where(
        Insight.user_id == u.id, Insight.read_at.is_not(None), Insight.tier.in_(CORE)).order_by(func.random()).limit(1)).first()
    return insight_out(*r) if r else None


class Answer(BaseModel):
    answer: str = Field(min_length=15, max_length=5000)


@app.post("/api/explain/{ident}")
def explain(ident: str, p: Answer, u: Me):
    need_ai()
    throttle(f"explain:{u.id}", 40, 3600)
    with Session() as db:
        i = own(db, u, Insight, ident)
    try:
        fb = ai.generate(prompts.feedback(u.settings or {}),
                         f"Insight: {i.title}\n{i.idea}\n{i.simple}\n{i.example}\n\nReader's answer:\n{p.answer}",
                         prompts.Feedback, 8000)
    except (ai.AIError, ai.Transient, ai.TooLong) as e:
        raise HTTPException(502, str(e) or "The AI model could not grade this answer.")
    except ai.RateLimited:
        raise HTTPException(503, "The AI model's usage limit was reached. Try again in a few minutes.")
    with Session.begin() as db:
        user = db.get(User, u.id)
        xp = learning.award(db, user, "explain", f"{i.id}:{learning.day_of(user)}") if fb.score >= 50 else 0
    return fb.model_dump() | {"xp": xp, "insight": insight_out(i)}


@app.get("/api/remember")
def remember(u: Me, db: DB):
    n, started, strong = db.execute(select(func.count(), func.count(Card.last_at),
                                           func.sum(case((Card.interval >= 21, 1), else_=0))).where(Card.user_id == u.id)).one()
    ahead = []
    start = learning.day_start(u)
    for d in range(1, 8):
        ahead.append(db.scalar(select(func.count()).select_from(Card).where(
            Card.user_id == u.id, Card.last_at.is_not(None), Card.due_at >= start + d * 86400,
            Card.due_at < start + (d + 1) * 86400)))
    return {"due": len(learning.due_cards(db, u)), "cards": n, "started": started, "strong": strong or 0, "ahead": ahead,
            "retention": learning.retention(db, u), "can_explain": bool(settings.llm_key),
            "questions": db.scalar(select(func.count()).select_from(Question).where(Question.user_id == u.id)),
            "read": learning.counts(db, u).get("read", 0)}


@app.get("/api/progress")
def progress(u: Me, db: DB):
    return {"streak": learning.streak(db, u), "level": learning.level(learning.total_xp(db, u)),
            "knowledge": learning.knowledge_score(db, u), "badges": learning.badges(db, u), "totals": processed(db, u),
            "levels": [{"name": n, "xp": x} for n, x in learning.LEVELS]}


@app.get("/api/health")
def health(db: DB):
    db.execute(select(1))
    return {"ok": True}


# ---------- web app ----------

@app.api_route("/api/{path:path}", methods=["GET", "POST", "PATCH", "DELETE", "PUT"])
def no_such_api(path: str):
    raise HTTPException(404, "Not found.")


@app.get("/{path:path}")
def web(path: str):
    root = settings.web_dir.resolve()
    f = (root / path).resolve()
    if path and f.is_relative_to(root) and f.is_file():
        long = path.startswith("assets/")
        return FileResponse(f, headers={"Cache-Control": "public, max-age=31536000, immutable" if long else "no-cache"})
    if not (root / "index.html").exists():
        return JSONResponse({"detail": "The web app hasn't been built. Run `npm run build` in web/."}, 503)
    return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})
