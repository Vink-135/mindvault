"""Content -> transcript -> insights -> vault. Every expensive step is checkpointed."""
import logging
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from sqlalchemy import delete, func, select, update

from . import ai, audio, prompts, sources
from .config import settings
from .db import (Action, Card, Checkpoint, Insight, Item, Question, Segment, Session, User, now)
from .notes import compose_notes

log = logging.getLogger("mindvault.pipeline")
TIERS = ["critical", "high", "interesting", "supporting", "low"]


class Cancelled(Exception):
    """The item was deleted while it was being processed."""


class Job:
    def __init__(self, item_id: str):
        self.id = item_id
        self.lock = threading.Lock()
        with Session() as db:
            it = db.get(Item, item_id)
            if not it:
                raise Cancelled()
            self.user_id, self.kind, self.url = it.user_id, it.kind, it.url
            self.title, self.media, self.meta = it.title, it.media, dict(it.meta)
            self.prefs = dict(db.get(User, it.user_id).settings or {})

    def set(self, **values) -> None:
        if "meta" in values:
            self.meta = values["meta"]
        with Session.begin() as db:
            if not db.execute(update(Item).where(Item.id == self.id).values(heartbeat=now(), **values)).rowcount:
                raise Cancelled()

    def step(self, stage: str, progress: float, message: str) -> None:
        self.set(stage=stage, progress=round(progress, 3), message=message)

    def done(self, stage: str) -> dict[int, dict]:
        with Session() as db:
            return {c.idx: c.data for c in db.scalars(select(Checkpoint).where(
                Checkpoint.item_id == self.id, Checkpoint.stage == stage))}

    def save(self, stage: str, idx: int, data: dict) -> None:
        with Session.begin() as db:
            if not db.get(Item, self.id):
                raise Cancelled()
            db.add(Checkpoint(item_id=self.id, stage=stage, idx=idx, data=data))
            db.execute(update(Item).where(Item.id == self.id).values(attempts=0, heartbeat=now()))

    def each(self, stage: str, total: int, work, report) -> dict[int, dict]:
        """Run work(i) for every unfinished part in parallel, saving each result as it lands."""
        got = self.done(stage)
        todo = [i for i in range(total) if i not in got]
        stop = threading.Event()

        def one(i: int):
            if stop.is_set():
                return
            try:
                data = work(i)
                self.save(stage, i, data)
            except Exception:
                stop.set()
                raise
            with self.lock:
                got[i] = data
                report(len(got))
        report(len(got))
        with ThreadPoolExecutor(settings.parallel) as pool:
            futures = [pool.submit(one, i) for i in todo]
        errors = [e for f in futures if (e := f.exception())]
        if errors:
            # A pause or a permanent error says more than the knock-on failures beside it.
            order = (Cancelled, ai.AIError, ai.RateLimited)
            raise min(errors, key=lambda e: next((n for n, t in enumerate(order) if isinstance(e, t)), 9))
        return got


def run(item_id: str) -> None:
    job = Job(item_id)
    with Session() as db:
        have = db.scalar(select(func.count()).select_from(Segment).where(Segment.item_id == item_id))
    if not have:
        acquire(job)
    analyse(job)


# ---------- 1. get the complete source text ----------

def acquire(job: Job) -> None:
    work = settings.media_dir / f"{job.id}.work"
    work.mkdir(exist_ok=True)
    path = Path(job.media) if job.media else None
    segs, meta, extra = None, dict(job.meta), {}

    if text := meta.pop("pasted", None):
        segs = sources.merge_lines(sources.parse_text(text))
        meta["method"] = "pasted text"
    elif path and sources.ext_kind(path.name) in ("document", "image"):
        job.step("reading", 0.03, "Reading the file")
        segs, info = sources.read_document(path)
        segs = sources.merge_lines(segs)
        meta |= {"method": "image reading" if job.kind == "image" else "document text"} | (
            {"pages": info["pages"]} if info.get("pages") else {})
        extra = {k: info[k] for k in ("title", "creator") if info.get(k)}
        if job.kind == "document":
            extra.pop("title", None)  # embedded PDF titles are often junk; the file name is what the user knows
    elif not path:
        segs, path, meta, extra = from_link(job, meta, work)

    if segs is None:
        segs, meta = transcribe(job, path, meta, work)
    if not segs:
        raise sources.NeedsFile("No speech or text was found in this content.")
    words = sum(len(s["text"].split()) for s in segs)
    if words < 25:
        raise sources.NeedsFile("There were only a few words in this content, which isn't enough to learn from.")
    with Session.begin() as db:
        db.execute(delete(Segment).where(Segment.item_id == job.id))
        db.add_all([Segment(item_id=job.id, idx=i, start=s.get("start"), end=s.get("end"), page=s.get("page"),
                            text=s["text"].replace("\x00", "")) for i, s in enumerate(segs)])
        db.execute(delete(Checkpoint).where(Checkpoint.item_id == job.id, Checkpoint.stage == "stt"))
    if not meta.get("duration_known") and segs[-1].get("end") and not extra.get("duration"):
        with Session() as db:
            if not db.get(Item, job.id).duration:
                extra["duration"] = segs[-1]["end"]
    if meta.get("duration_known"):
        extra.pop("duration", None)  # measured beats advertised: podcasts insert ads of varying length
    job.set(words=words, meta=meta, **extra)
    shutil.rmtree(work, ignore_errors=True)


def from_link(job: Job, meta: dict, work: Path):
    job.step("fetching", 0.02, "Opening the link")
    if saved := next((p for p in work.glob("link.*") if p.suffix != ".part"), None):
        return None, saved, meta, {}
    if job.kind in ("youtube", "instagram") or sources._match(sources.host_of(job.url), sources.PLATFORMS):
        try:
            info = sources.platform_info(job.url, job.kind)
        except sources.NeedsFile:
            got = sources.fallback_captions(job.url) if job.kind == "youtube" else None
            if not got:
                raise
            info, lines, label = got
            extra = sources.summary_of(info)
            if (extra["duration"] or 0) > settings.max_hours * 3600:
                raise sources.BadInput(f"This is longer than the {settings.max_hours:g}-hour limit on this server.")
            job.set(**{k: v for k, v in extra.items() if v})
            meta |= {"method": label}
            return sources.merge_lines(lines), None, meta, extra
        extra = sources.summary_of(info)
        if (extra["duration"] or 0) > settings.max_hours * 3600:
            raise sources.BadInput(f"This is longer than the {settings.max_hours:g}-hour limit on this server.")
        job.set(**{k: v for k, v in extra.items() if v})
        if got := sources.captions(info):
            meta |= {"method": got[1]}
            return sources.merge_lines(got[0]), None, meta, extra
        if not settings.link_audio:
            raise sources.NeedsFile("This content has no captions. Upload the audio or video, or paste its transcript.")
        job.step("fetching", 0.05, "Getting the audio")
        return None, sources.platform_audio(job.url, job.kind, work / "link"), meta, extra
    got = sources.open_link(job.url, work / "link")
    if got["type"] == "media":
        job.set(kind="audio" if job.kind == "link" else job.kind, **({} if job.title else {"title": got["title"]}))
        return None, got["path"], meta, {}
    if got["type"] == "pdf":
        p = work / "link.pdf"
        p.write_bytes(got["body"])
        segs, info = sources.read_document(p)
        return segs, None, meta | {"method": "document text", "pages": info["pages"]}, \
            {"kind": "document", "title": job.title or info["title"] or got["title"]}
    if got["type"] == "feed":
        raise sources.BadInput("This is a whole podcast feed. Import it again and choose one episode.")
    return sources.parse_text(got["text"]), None, meta | {"method": "article text"}, \
        {"kind": "article", "title": got["title"], "creator": got["creator"]}


def transcribe(job: Job, path: Path, meta: dict, work: Path) -> tuple[list[dict], dict]:
    if not settings.stt_key:
        raise ai.AIError("Transcription is not set up. Add STT_API_KEY to the server settings.")
    flac = work / "speech.flac"
    if not flac.exists() or "cuts" not in meta:
        job.step("preparing", 0.06, "Preparing the audio")
        seconds = audio.probe(path)
        if seconds > settings.max_hours * 3600:
            raise sources.BadInput(f"This is longer than the {settings.max_hours:g}-hour limit on this server.")
        seconds = audio.normalise(path, flac, seconds)
        if "cuts" not in meta:
            meta["cuts"] = audio.plan_cuts(flac, seconds, settings.stt_chunk_seconds)
        meta["duration_known"] = True
        job.set(meta=meta, duration=seconds)
    cuts = meta["cuts"]

    def work_on(i: int) -> dict:
        part = audio.cut(flac, *cuts[i], work / f"part{i}.flac")
        try:
            segs, lang = ai.transcribe(part, hint=job.title)
        finally:
            part.unlink(missing_ok=True)
        length = cuts[i][1] - cuts[i][0]
        for s in segs:  # part-relative -> absolute
            s["start"] = round(cuts[i][0] + min(s["start"], length), 2)
            s["end"] = round(cuts[i][0] + min(s["end"], length), 2)
        return {"segments": segs, "language": lang}

    def report(n: int):
        mins = round(sum(b - a for a, b in cuts[:n]) / 60)
        job.step("transcribing", 0.1 + 0.4 * n / len(cuts),
                 f"Transcribing: {mins} of {round(cuts[-1][1] / 60)} minutes done")
    parts = job.each("stt", len(cuts), work_on, report)
    segs = [s for i in range(len(cuts)) for s in parts[i]["segments"]]
    langs = [p["language"] for p in parts.values() if p["language"]]
    return sources.merge_lines(segs), {k: v for k, v in meta.items() if k != "cuts"} | {
        "method": f"transcribed from audio ({settings.stt_model})", "parts": len(cuts),
        "language": max(set(langs), key=langs.count) if langs else ""}


# ---------- 2. understand all of it ----------

def clock(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


def _line(s: Segment) -> str:
    at = f" {clock(s.start)}" if s.start is not None else f" p{s.page}" if s.page else ""
    return f"[{s.idx}]{at} {s.text}"


def windows(segs: list[Segment]) -> list[tuple[int, int]]:
    total = sum(len(s.text.split()) for s in segs)
    parts = max(1, round(total / settings.window_words))
    size, out, start, count = total / parts, [], 0, 0
    for i, s in enumerate(segs):
        count += len(s.text.split())
        if count >= size and len(out) < parts - 1:
            out.append((start, i + 1))
            start, count = i + 1, 0
    if start < len(segs):
        out.append((start, len(segs)))
    return out


def _plain(t: str) -> str:
    return re.sub(r"[^\w]+", " ", t.lower()).strip()


def verify_quote(quote: str, segs: list[Segment]) -> tuple[str, int | None]:
    """Keep a quote only if those words really occur in the source; return where."""
    q = _plain(quote)
    if len(q.split()) < 4:
        return "", None
    text, starts = "", []
    for s in segs:
        starts.append((len(text), s.idx))
        text += _plain(s.text) + " "
    at = (" " + text).find(" " + q + " ")
    if at < 0:
        return "", None
    return quote.strip().strip("\"'“”‘’ "), max(i for pos, i in starts if pos <= at)


def analyse(job: Job) -> None:
    if not settings.llm_key:
        raise ai.AIError("The AI model is not set up. Add LLM_API_KEY to the server settings.")
    with Session() as db:
        segs = list(db.scalars(select(Segment).where(Segment.item_id == job.id).order_by(Segment.idx)))
        item = db.get(Item, job.id)
        cats = list(db.scalars(select(Insight.category).where(Insight.user_id == job.user_id).distinct()))
        about = f"Title: {item.title}\nCreator: {item.creator or 'not stated'}\nType: {item.kind}"
    wins = windows(segs)
    system = prompts.extract(job.prefs, cats, settings.extract_max)

    def extract(a: int, b: int) -> list[dict]:
        ctx = "".join(f"(earlier) {s.text}\n" for s in segs[max(0, a - 3):a])
        body = "\n".join(_line(s) for s in segs[a:b])
        try:
            got = ai.generate(system, f"{about}\n\n{ctx}\n{body}", prompts.Extraction).insights
        except ai.TooLong:
            if b - a < 2:
                return []
            mid = (a + b) // 2
            return extract(a, mid) + extract(mid, b)
        if len(got) > settings.extract_max:  # this part gave more than its share; keep the strongest
            got = sorted(got, key=lambda x: (x.importance, x.usefulness), reverse=True)[:settings.extract_max]
            got.sort(key=lambda x: x.line)
        out = []
        for x in got:
            if not x.title.strip() or not x.idea.strip():
                continue
            d = x.model_dump()
            d["quote"], at = verify_quote(x.quote, segs[a:b])
            if not a <= x.line < b:
                d["line"] = at if at is not None else min(max(x.line, a), b - 1)
            out.append(d)
        return out

    parts = job.each("extract", len(wins), lambda i: {"insights": extract(*wins[i])}, lambda n: job.step(
        "understanding", 0.5 + 0.3 * n / len(wins), f"Finding insights: part {min(n + 1, len(wins))} of {len(wins)}"))
    found = [x for i in range(len(wins)) for x in parts[i]["insights"]]
    if len(found) > settings.item_max_insights:  # keep the strongest; ranking only sees these
        log.info("keeping the strongest %d of %d insights found", settings.item_max_insights, len(found))
        found = sorted(found, key=lambda x: (x["importance"], x["usefulness"]), reverse=True)[
            :settings.item_max_insights]
    if not found:
        raise sources.NeedsFile("The full content was read, but it didn't contain any insights worth saving.")

    job.step("ranking", 0.82, f"Comparing and ranking {len(found)} insights")
    kept = rank(job, found)

    top = sorted(range(len(kept)), key=lambda i: (TIERS.index(kept[i]["tier"]), -kept[i]["score"]))
    job.step("connecting", 0.88, "Writing your brief and action plan")
    done = job.done("synth")
    if 0 not in done:
        picks = top[:settings.synth_insights]
        while True:
            listing = "\n\n".join(
                f"[{i}] ({kept[i]['tier']}, {kept[i]['category']}) {kept[i]['title']}\n{kept[i]['idea'][:700]}"
                + (f"\nExample: {kept[i]['example'][:400]}" if kept[i]["example"] else "")
                for i in picks)
            try:
                syn = ai.generate(prompts.synthesise(job.prefs), f"{about}\n\nInsights, best first:\n\n{listing}",
                                  prompts.Synthesis).model_dump()
                break
            except ai.TooLong:  # the brief did not fit in one reply; write it from fewer insights
                if len(picks) <= 5:
                    raise
                log.warning("brief too long for %d insights, retrying with %d", len(picks), len(picks) // 2)
                picks = picks[:max(5, len(picks) // 2)]
        job.save("synth", 0, syn)
    else:
        syn = done[0]

    core = [i for i in top if kept[i]["tier"] in ("critical", "high")] or top[:5]
    batches = [core[i:i + settings.study_batch] for i in range(0, len(core), settings.study_batch)]

    def study(n: int) -> dict:
        picks = batches[n]
        while True:
            body = "\n\n".join(f"[{i}] {kept[i]['title']}\n{kept[i]['idea']}\n{kept[i]['example']}" for i in picks)
            try:
                return ai.generate(prompts.study(job.prefs), body, prompts.Study).model_dump()
            except ai.TooLong:  # fewer cards per reply rather than failing the whole item
                if len(picks) <= 3:
                    raise
                log.warning("study set too long for %d insights, retrying with %d", len(picks), len(picks) // 2)
                picks = picks[:max(3, len(picks) // 2)]
    sets = job.each("study", len(batches), study, lambda n: job.step(
        "studying", 0.92 + 0.06 * n / len(batches), "Making flashcards and quiz questions"))

    finish(job, kept, syn, [sets[i] for i in range(len(batches))], segs, len(wins), len(found))


def _pct(n) -> int:
    return max(0, min(100, int(n)))


def rank(job: Job, found: list[dict]) -> list[dict]:
    order = list(range(len(found)))
    if len(found) > settings.rank_batch:  # compare like with like when it can't all fit in one request
        order.sort(key=lambda i: (found[i]["category"], found[i]["subcategory"]))
    groups = [order[i:i + settings.rank_batch] for i in range(0, len(order), settings.rank_batch)]

    def judge(n: int) -> dict:
        def run(picks: list[int]) -> list[dict]:
            body = "\n".join(f"[{i}] {found[i]['title']} | {found[i]['idea']} | {found[i]['category']} / "
                             f"{found[i]['subcategory']} | {found[i]['tier']}" for i in picks)
            try:
                return ai.generate(prompts.rank(job.prefs), body, prompts.Ranking).model_dump()["verdicts"]
            except ai.TooLong:  # more verdicts than one reply holds: judge each half on its own
                if len(picks) < 2:
                    return []
                mid = len(picks) // 2
                log.warning("ranking too long for %d insights, judging %d and %d", len(picks), mid, len(picks) - mid)
                return run(picks[:mid]) + run(picks[mid:])
        return {"verdicts": run(groups[n])}
    results = job.each("rank", len(groups), judge, lambda n: None)

    target: dict[int, int] = {}
    for n, g in enumerate(groups):
        for v in results[n]["verdicts"]:
            if v["id"] not in g:
                continue
            x = found[v["id"]]
            x.update({k: v[k] for k in ("tier", "importance", "usefulness", "novelty")})
            for k in ("category", "subcategory"):
                if v[k].strip():
                    x[k] = v[k].strip()[:80]
            if v["duplicate_of"] in g and v["duplicate_of"] != v["id"]:
                target[v["id"]] = v["duplicate_of"]

    def root(i: int) -> int:
        seen = set()
        while i in target and i not in seen:
            seen.add(i)
            i = target[i]
        return min(seen | {i}) if i in seen else i  # a loop of duplicates keeps its first member

    for i, x in enumerate(found):
        for k in ("importance", "usefulness", "novelty"):
            x[k] = _pct(x[k])
        x["score"] = round(0.4 * x["importance"] + 0.4 * x["usefulness"] + 0.2 * x["novelty"])
        x["also"] = []
    keep = []
    for i, x in enumerate(found):
        r = root(i)
        if r == i:
            keep.append(x)
        else:
            found[r]["also"].append(x["line"])
            for k in ("example", "quote"):  # don't lose the better evidence with the duplicate
                found[r][k] = found[r][k] or x[k]
    return sorted(keep, key=lambda x: x["line"])


def finish(job: Job, kept: list[dict], syn: dict, sets: list[dict], segs: list[Segment], parts: int, found: int):
    job.step("saving", 0.98, "Saving to your vault")
    vectors = None
    try:
        vectors = ai.embed([embed_text(x) for x in kept])
    except Exception as e:  # search falls back to keywords; the worker fills these in later
        log.warning("embedding skipped: %s", e)

    with Session.begin() as db:
        item = db.get(Item, job.id)
        if not item:
            raise Cancelled()
        db.execute(delete(Insight).where(Insight.item_id == item.id))
        db.execute(delete(Action).where(Action.item_id == item.id))
        rows = []
        for i, x in enumerate(kept):
            s = segs[x["line"]]
            words = sum(len(x[k].split()) for k in ("title", "idea", "simple", "why", "example", "apply"))
            rows.append(Insight(
                user_id=job.user_id, item_id=item.id, line=x["line"], start=s.start, page=s.page,
                also_at=sorted({segs[n].start for n in x["also"] if segs[n].start is not None}),
                tags=[t.strip().lower()[:40] for t in x["tags"] if t.strip()][:6],
                category=x["category"].strip()[:80] or "Other", subcategory=x["subcategory"].strip()[:80],
                read_seconds=max(10, round(words / 220 * 60)),
                embedding=np.asarray(vectors[i], "float32").tobytes() if vectors else None,
                **{k: x[k] for k in ("title", "idea", "simple", "why", "example", "apply", "quote", "tier",
                                     "importance", "usefulness", "novelty", "score")}))
        db.add_all(rows)
        db.flush()

        def ref(n: int) -> str | None:
            return rows[n].id if 0 <= n < len(rows) else None
        steps = [("action", s) for s in syn["actions"][:3]] + [(k, syn[k]) for k in ("start", "stop", "experiment")]
        db.add_all([Action(user_id=job.user_id, item_id=item.id, insight_id=ref(s["insight"]), kind=k, text=s["text"],
                           detail=s["detail"], area=s["area"], pos=n) for n, (k, s) in enumerate(steps) if s["text"].strip()])
        t = now()
        for st in sets:
            for c in st["cards"]:
                if ref(c["insight"]) and c["front"].strip() and c["back"].strip():
                    db.add(Card(user_id=job.user_id, item_id=item.id, insight_id=ref(c["insight"]), front=c["front"],
                                back=c["back"], due_at=t))
            for q in st["questions"]:
                if ref(q["insight"]) and len(q["options"]) >= 3 and 0 <= q["answer"] < len(q["options"]):
                    db.add(Question(user_id=job.user_id, item_id=item.id, insight_id=ref(q["insight"]), kind=q["kind"],
                                    question=q["question"], options=q["options"], answer=q["answer"],
                                    explanation=q["explanation"]))
        item.brief = {k: syn[k] for k in ("about", "why", "gain", "value_reason", "summary", "reflections")} | {
            "value_score": _pct(syn["value_score"]),
            "takeaways": [{"text": x["text"], "insight": ref(x["insight"])} for x in syn["takeaways"][:5]],
            "frameworks": [{"name": f["name"], "steps": f["steps"], "insight": ref(f["insight"])}
                           for f in syn["frameworks"] if f["steps"]]}
        if item.meta.get("weak_title") and syn["title"].strip():
            item.title = syn["title"].strip()
        if not item.creator and syn["speakers"].strip():
            item.creator = syn["speakers"].strip()[:200]
        item.meta = {k: v for k, v in item.meta.items() if k not in ("weak_title", "duration_known")} | {
            "lines": len(segs), "windows": parts, "found": found, "kept": len(kept), "model": settings.llm_model}
        if not item.notes:
            item.notes = compose_notes(item, rows, steps)
        db.execute(delete(Checkpoint).where(Checkpoint.item_id == item.id))
        item.status, item.stage, item.progress, item.message = "ready", "", 1.0, ""
        item.ready_at = item.heartbeat = t


def embed_text(x) -> str:
    g = x.get if isinstance(x, dict) else lambda k: getattr(x, k)
    return f"{g('title')}. {g('idea')} {g('example')} ({g('category')}, {g('subcategory')}; {', '.join(g('tags'))})"


def backfill_embeddings() -> None:
    if not (settings.embed_model and settings.embed_key):
        return
    with Session.begin() as db:
        rows = list(db.scalars(select(Insight).where(Insight.embedding.is_(None)).limit(64)))
        if rows:
            for r, v in zip(rows, ai.embed([embed_text(r) for r in rows])):
                r.embedding = np.asarray(v, "float32").tobytes()
