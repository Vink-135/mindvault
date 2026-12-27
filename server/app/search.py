"""Search over every saved insight: BM25 keywords plus meaning (embeddings) when configured."""
import logging
import math
import re
from collections import Counter
from functools import lru_cache

import numpy as np
from sqlalchemy import select

from . import ai
from .db import Insight, Item, Segment

log = logging.getLogger("mindvault.search")
STOP = set("""a about all am an and any are as at be been best but by can did do does find for from give had has have how i
in into is it its learn learned learnt me my of on or our people podcast podcasts said saved say says show so some tell than
that the their them there these they this those to vault video videos was we were what when where which who why will with
you your insight insights idea ideas everything know""".split())


def stem(w: str) -> str:
    for a, b in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", ""), ("e", "")):
        if w.endswith(a) and len(w) - len(a) >= 3 and not w.endswith("ss"):
            return w[:len(w) - len(a)] + b
    return w


def tokens(t: str) -> list[str]:
    return [stem(w) for w in re.findall(r"[\w\u0900-\u097F]+", t.lower())]


def query_terms(q: str) -> list[str]:
    words = re.findall(r"[\w\u0900-\u097F]+", q.lower())
    return [stem(w) for w in words if w not in STOP] or [stem(w) for w in words]


@lru_cache(256)
def _embed_query(q: str):
    v = ai.embed([q])
    return np.asarray(v[0], "float32") if v else None


def search(db, user_id: str, q: str, limit: int = 30) -> dict:
    rows = db.execute(select(Insight.id, Insight.title, Insight.idea, Insight.simple, Insight.example, Insight.apply,
                             Insight.note, Insight.category, Insight.subcategory, Insight.tags, Insight.score,
                             Insight.embedding, Item.title.label("src"), Item.creator)
                      .join(Item, Item.id == Insight.item_id).where(Insight.user_id == user_id)).all()
    terms = set(query_terms(q))
    if not rows or not terms:
        return {"ids": [], "mode": "keywords"}
    docs = []
    for r in rows:
        c = Counter()
        for text, weight in ((r.title, 3), (r.subcategory + " " + " ".join(r.tags), 3), (r.src + " " + r.creator, 2),
                             (r.category, 1), (r.idea, 1), (r.example, 1), (r.simple, 1), (r.apply, 1), (r.note, 2)):
            for t in tokens(text):
                c[t] += weight
        docs.append(c)
    avg = sum(c.total() for c in docs) / len(docs)
    idf = {t: math.log(1 + (len(docs) - n + 0.5) / (n + 0.5)) for t in terms if (n := sum(t in c for c in docs))}
    kw = []
    for r, c in zip(rows, docs):
        s = sum(w * c[t] * 2.2 / (c[t] + 1.2 * (0.25 + 0.75 * c.total() / avg)) for t, w in idf.items() if c[t])
        if s:
            kw.append((s * (1 + r.score / 400), r.id))
    kw.sort(reverse=True)

    fused, mode = Counter(), "keywords"
    for rank, (_, i) in enumerate(kw[:60]):
        fused[i] += 1 / (30 + rank)
    try:
        qv = _embed_query(q)
    except Exception as e:
        log.warning("semantic search unavailable: %s", e)
        qv = None
    if qv is not None:
        have = [r for r in rows if r.embedding and len(r.embedding) == qv.nbytes]
        if have:
            m = np.frombuffer(b"".join(r.embedding for r in have), "float32").reshape(len(have), -1)
            sim = m @ qv / (np.linalg.norm(m, axis=1) * np.linalg.norm(qv) + 1e-9)
            floor = sim.mean() + sim.std() if len(have) > 8 else -1  # only clearly closer than the rest
            for rank, n in enumerate(np.argsort(-sim)[:30]):
                if sim[n] >= floor:
                    fused[have[n].id] += 1 / (30 + rank)
            mode = "meaning"
    return {"ids": [i for i, _ in fused.most_common(limit)], "mode": mode}


def transcript(db, user_id: str, q: str, limit: int = 8) -> list:
    """Lines from the full sources, for things that were said but not kept as insights."""
    words = [w for w in re.findall(r"[\w\u0900-\u097F]+", q.lower()) if w not in STOP and len(w) > 2][:5]
    if not words:
        return []
    stmt = select(Segment, Item).join(Item, Item.id == Segment.item_id).where(
        Item.user_id == user_id, Item.status == "ready")
    for w in words:
        stmt = stmt.where(Segment.text.icontains(stem(w), autoescape=True))
    return db.execute(stmt.order_by(Item.created_at.desc(), Segment.idx).limit(limit)).all()
