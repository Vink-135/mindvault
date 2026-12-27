"""Background processing inside the server. State lives in the database, so jobs survive restarts."""
import logging
import shutil
import threading
import time
from pathlib import Path

from sqlalchemy import select, update

from . import ai, pipeline, sources
from .config import settings
from .db import Item, Session, engine, now

log = logging.getLogger("mindvault.worker")
_wake, _stop = threading.Event(), threading.Event()
_active: set[str] = set()
_threads: list[threading.Thread] = []
BACKOFF = [30, 120, 600]


def wake() -> None:
    _wake.set()


def claim() -> str | None:
    with Session.begin() as db:
        q = select(Item.id).where(Item.status.in_(("queued", "waiting")), Item.run_at <= now()).order_by(Item.created_at)
        for item_id in db.scalars(q.limit(5)):
            if db.execute(update(Item).where(Item.id == item_id, Item.status.in_(("queued", "waiting")))
                          .values(status="processing", heartbeat=now())).rowcount:
                return item_id
    return None


def finish(item_id: str, **values) -> None:
    with Session.begin() as db:
        db.execute(update(Item).where(Item.id == item_id).values(heartbeat=now(), **values))


def process(item_id: str) -> None:
    try:
        pipeline.run(item_id)
    except pipeline.Cancelled:
        shutil.rmtree(settings.media_dir / f"{item_id}.work", ignore_errors=True)
    except ai.RateLimited as e:
        finish(item_id, status="waiting", run_at=now() + e.seconds,
               message=f"The {e.who} service's usage limit was reached. Finished parts are saved and work resumes by itself.")
    except sources.NeedsFile as e:
        finish(item_id, status="needs_file", message=str(e))
    except (sources.BadInput, ai.AIError) as e:
        finish(item_id, status="failed", message=str(e))
    except Exception as e:
        known = isinstance(e, ai.Transient)
        if not known:
            log.exception("item %s", item_id)
        with Session.begin() as db:
            it = db.get(Item, item_id)
            if not it:
                return
            it.attempts += 1
            why = str(e) if known else "Something went wrong while processing."
            if it.attempts <= len(BACKOFF):
                it.status, it.run_at = "waiting", now() + BACKOFF[it.attempts - 1]
                it.message = f"{why} Trying again automatically."
            else:
                it.status, it.message = "failed", f"{why} Finished parts are saved, so retrying continues from there."


def _loop() -> None:
    while not _stop.is_set():
        try:
            item_id = claim()
        except Exception:
            log.exception("claim")
            item_id = None
        if item_id:
            _active.add(item_id)
            try:
                process(item_id)
            except Exception:
                log.exception("job %s", item_id)
            finally:
                _active.discard(item_id)
            continue
        _wake.wait(2)
        _wake.clear()


def _janitor() -> None:
    """Keep running jobs marked alive, and requeue jobs whose process died."""
    n = 0
    while not _stop.wait(20):
        n += 1
        try:
            with Session.begin() as db:
                if _active:
                    db.execute(update(Item).where(Item.id.in_(list(_active))).values(heartbeat=now()))
                db.execute(update(Item).where(Item.status == "processing", Item.heartbeat < now() - 120)
                           .values(status="queued"))
            if n % 30 == 1:
                pipeline.backfill_embeddings()
        except Exception as e:
            log.warning("janitor: %s", e)


def start() -> None:
    if engine.dialect.name == "sqlite":  # one process owns the file, so anything "processing" was interrupted
        with Session.begin() as db:
            db.execute(update(Item).where(Item.status == "processing").values(status="queued"))
    _stop.clear()
    for target in [_loop] * settings.workers + [_janitor]:
        t = threading.Thread(target=target, daemon=True)
        t.start()
        _threads.append(t)


def stop() -> None:
    _stop.set()
    _wake.set()


def remove_files(item_id: str, media: str) -> None:
    if media:
        Path(media).unlink(missing_ok=True)
    shutil.rmtree(settings.media_dir / f"{item_id}.work", ignore_errors=True)
