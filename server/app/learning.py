"""Spaced repetition, XP, streaks, quests and the daily feed."""
import hashlib
import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from .db import Action, Card, Event, Insight, Item, Minutes, Review, User, now
from .prompts import GOALS

DAY = 86400
XP = {"read": 2, "revisit": 3, "review": 3, "quiz": 5, "explain": 8, "note": 5, "item": 20, "action": 25, "apply": 30, "goal": 10}
LEVELS = [("Curious Mind", 0), ("Knowledge Explorer", 200), ("Insight Hunter", 700), ("Strategic Thinker", 1800),
          ("Master Learner", 4000), ("Knowledge Architect", 8000)]
NEW_CARDS_PER_DAY = 15


def tz(user: User) -> ZoneInfo:
    try:
        return ZoneInfo((user.settings or {}).get("tz") or "Asia/Kolkata")
    except Exception:
        return ZoneInfo("UTC")


def day_of(user: User, t: float | None = None) -> str:
    return datetime.fromtimestamp(t or now(), tz(user)).strftime("%Y-%m-%d")


def day_start(user: User) -> float:
    return datetime.now(tz(user)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def minutes_goal(user: User) -> int:
    return int((user.settings or {}).get("minutes", 10))


# ---------- XP ----------

def award(db, user: User, kind: str, ref: str) -> int:
    """Pay XP once per key. Importing content is deliberately not in the XP table."""
    key = f"{kind}:{ref}"
    if db.scalar(select(Event.id).where(Event.user_id == user.id, Event.key == key)):
        return 0
    db.add(Event(user_id=user.id, key=key, kind=kind, xp=XP[kind], day=day_of(user)))
    db.flush()
    return XP[kind]


def revoke(db, user: User, kind: str, ref: str) -> None:
    if e := db.scalar(select(Event).where(Event.user_id == user.id, Event.key == f"{kind}:{ref}")):
        db.delete(e)


def level(xp: int) -> dict:
    i = max(n for n, (_, need) in enumerate(LEVELS) if xp >= need)
    nxt = LEVELS[i + 1] if i + 1 < len(LEVELS) else None
    lo = LEVELS[i][1]
    return {"xp": xp, "level": i + 1, "name": LEVELS[i][0], "next": nxt[0] if nxt else None,
            "to_next": nxt[1] - xp if nxt else 0, "progress": (xp - lo) / (nxt[1] - lo) if nxt else 1}


def streak(db, user: User) -> dict:
    days = set(db.scalars(select(Event.day).where(Event.user_id == user.id).distinct()))
    today = datetime.now(tz(user)).date()
    d = today if str(today) in days else today - timedelta(days=1)
    n = 0
    while str(d) in days:
        n, d = n + 1, d - timedelta(days=1)
    best = run = 0
    prev = None
    for x in sorted(days):
        cur = datetime.strptime(x, "%Y-%m-%d").date()
        run = run + 1 if prev and cur - prev == timedelta(days=1) else 1
        best, prev = max(best, run), cur
    week = [{"day": str(today - timedelta(days=i)), "on": str(today - timedelta(days=i)) in days} for i in range(6, -1, -1)]
    return {"days": n, "best": best, "today": str(today) in days, "week": week}


def total_xp(db, user: User) -> int:
    return db.scalar(select(func.coalesce(func.sum(Event.xp), 0)).where(Event.user_id == user.id))


def counts(db, user: User, day: str | None = None) -> dict:
    q = select(Event.kind, func.count()).where(Event.user_id == user.id).group_by(Event.kind)
    return dict(db.execute(q.where(Event.day == day) if day else q).all())


def retention(db, user: User) -> dict:
    """Share of cards still remembered when they came back after at least a day."""
    rows = db.scalars(select(Review.rating).where(Review.user_id == user.id, Review.interval_before >= 1,
                                                  Review.at > now() - 60 * DAY)).all()
    return {"rate": round(100 * sum(r > 1 for r in rows) / len(rows)) if rows else None, "reviews": len(rows)}


def knowledge_score(db, user: User) -> dict:
    c = counts(db, user)
    ret = retention(db, user)
    active = db.scalar(select(func.count(func.distinct(Event.day))).where(
        Event.user_id == user.id, Event.at > now() - 14 * DAY))

    def curve(n, full):
        return min(100, round(100 * math.log1p(n) / math.log1p(full)))
    parts = {
        "acquired": curve(c.get("read", 0), 500),
        # Few reviews say little, so confidence grows with the first 30.
        "retained": round((ret["rate"] or 0) * min(1, ret["reviews"] / 30)),
        "applied": curve(c.get("action", 0) + c.get("apply", 0), 50),
        "consistency": round(100 * min(active, 14) / 14)}
    return {"score": round(sum(parts.values()) / 4), "parts": parts}


def badges(db, user: User) -> list[dict]:
    c = counts(db, user)
    by_cat = dict(db.execute(select(Insight.category, func.count()).where(
        Insight.user_id == user.id, Insight.read_at.is_not(None)).group_by(Insight.category)).all())
    best = streak(db, user)["best"]
    rows = [("First applied idea", "Use one idea in real life", c.get("apply", 0) + c.get("action", 0), 1),
            ("First 100 insights", "Read 100 insights", c.get("read", 0), 100),
            ("7-day streak", "Learn 7 days in a row", best, 7),
            ("30-day streak", "Learn 30 days in a row", best, 30),
            ("Knowledge Collector", "Finish the key insights of 10 items", c.get("item", 0), 10),
            ("Sharp memory", "Review 200 flashcards", c.get("review", 0), 200),
            ("AI Explorer", "Read 25 insights on AI and technology", by_cat.get("Artificial Intelligence & Technology", 0), 25),
            ("Psychology Master", "Read 50 insights on human behaviour", by_cat.get("Psychology & Human Behavior", 0), 50)]
    return [{"name": n, "how": h, "have": min(v, t), "need": t, "earned": v >= t} for n, h, v, t in rows]


# ---------- spaced repetition (SM-2 with a same-day relearning step) ----------

def schedule(card: Card, rating: int) -> tuple[float, float, float]:
    """(ease, interval in days, seconds until due) for rating 1 again, 2 hard, 3 good, 4 easy."""
    e, i = card.ease, card.interval
    if rating == 1:
        return max(1.3, e - 0.2), 0, 600
    if rating == 2:
        e, i = max(1.3, e - 0.15), max(1, i * 1.2)
    elif rating == 3:
        i = 1 if card.reps == 0 or i == 0 else 3 if i < 2 else i * e
    else:
        i = 4 if i == 0 else max(4, i * e * 1.3)
        e = min(3.0, e + 0.15)
    i = min(round(i, 1), 365)
    return e, i, i * DAY


def review(db, user: User, card: Card, rating: int) -> int:
    db.add(Review(user_id=user.id, card_id=card.id, rating=rating, interval_before=card.interval))
    ease, interval, wait = schedule(card, rating)
    if rating == 1:
        card.lapses += card.reps > 0
        card.reps = 0
    else:
        card.reps += 1
    card.ease, card.interval, card.last_at = ease, interval, now()
    # Day-scale reviews come due at the start of that day, not at the exact minute.
    card.due_at = now() + wait if wait < DAY else day_start(user) + interval * DAY
    return award(db, user, "review", f"{card.id}:{day_of(user)}")


def due_cards(db, user: User, limit: int = 40, item: str = "") -> list[Card]:
    base = select(Card).where(Card.user_id == user.id, Card.due_at <= now())
    if item:
        base = base.where(Card.item_id == item)
    old = list(db.scalars(base.where(Card.last_at.is_not(None)).order_by(Card.due_at).limit(limit)))
    started = db.scalar(select(func.count(func.distinct(Review.card_id))).where(
        Review.user_id == user.id, Review.at >= day_start(user), Review.interval_before == 0,
        Review.card_id.not_in(select(Review.card_id).where(Review.user_id == user.id, Review.at < day_start(user)))))
    room = limit if item else max(0, min(NEW_CARDS_PER_DAY - started, limit - len(old)))
    new = db.scalars(base.where(Card.last_at.is_(None)).join(Insight, Insight.id == Card.insight_id)
                     .order_by(Insight.score.desc(), Card.id).limit(room)) if room else []
    return old + list(new)


# ---------- daily ----------

def _pick(day: str, x: str) -> int:
    return int(hashlib.sha256(f"{day}{x}".encode()).hexdigest()[:8], 16)


def goal_fields(user: User) -> set[str]:
    return {f for g in (user.settings or {}).get("goals", []) if g in GOALS for f in GOALS[g][1]}


def brain_feed(db, user: User) -> dict:
    """Stable for the whole day, so reading something marks it done rather than swapping it out."""
    day, start, mine = day_of(user), day_start(user), goal_fields(user)
    fresh = db.scalars(select(Insight).where(
        Insight.user_id == user.id, Insight.tier.in_(("critical", "high")),
        (Insight.read_at.is_(None)) | (Insight.read_at >= start)).order_by(Insight.score.desc()).limit(80)).all()
    fresh = sorted(fresh, key=lambda i: -(i.score + 10 * (i.category in mine) + _pick(day, i.id) % 15))
    top, seen = [], set()
    for i in fresh:  # different sources first
        if i.item_id not in seen and len(top) < 3:
            top.append(i)
            seen.add(i.item_id)
    top += [i for i in fresh if i not in top][:3 - len(top)]

    recent = {k.split(":")[1] for k in db.scalars(select(Event.key).where(
        Event.user_id == user.id, Event.kind == "revisit", Event.day < day, Event.at > now() - 14 * DAY))}
    old = [i for i in db.scalars(select(Insight).where(
        Insight.user_id == user.id, Insight.read_at < start - 4 * DAY).order_by(Insight.score.desc()).limit(120))
        if i.id not in recent]
    forgotten = min(old, key=lambda i: _pick(day, i.id) % 40 - i.score, default=None)

    acts = db.scalars(select(Action).where(Action.user_id == user.id, Action.kind != "stop",
                                           (Action.done_at.is_(None)) | (Action.done_at >= start))).all()
    return {"top": top, "forgotten": forgotten, "action": min(acts, key=lambda a: _pick(day, a.id), default=None)}


def seconds_today(db, user: User) -> int:
    m = db.get(Minutes, (user.id, day_of(user)))
    return m.seconds if m else 0


def quests(db, user: User) -> list[dict]:
    c = counts(db, user, day_of(user))
    out = []

    def add(name, have, need, to):
        out.append({"name": name, "have": min(have, need), "need": need, "to": to})
    unread = db.scalar(select(func.count()).select_from(Insight).where(
        Insight.user_id == user.id, Insight.read_at.is_(None), Insight.tier.in_(("critical", "high"))))
    if n := min(5, unread + c.get("read", 0)):
        add(f"Learn {n} new insight{'s' * (n > 1)}", c.get("read", 0), n, "/vault")
    if n := min(10, len(due_cards(db, user)) + c.get("review", 0)):
        add(f"Review {n} flashcard{'s' * (n > 1)}", c.get("review", 0), n, "/remember")
    if db.scalar(select(func.count()).select_from(Action).where(Action.user_id == user.id)):
        add("Use 1 idea in real life", c.get("apply", 0) + c.get("action", 0), 1, "/vault")
    if out:
        g = minutes_goal(user)
        add(f"Learn for {g} minutes", seconds_today(db, user) // 60, g, "/vault")
    return out


def ping(db, user: User, seconds: int) -> None:
    """Count reading time, but never faster than the clock."""
    day = day_of(user)
    m = db.get(Minutes, (user.id, day))
    if not m:
        m = Minutes(user_id=user.id, day=day, seconds=0, last_ping=0)
        db.add(m)
    m.seconds += int(min(seconds, 60, now() - m.last_ping if m.last_ping else 30))
    m.last_ping = now()
    if m.seconds >= minutes_goal(user) * 60:
        award(db, user, "goal", day)


def finish_item(db, user: User, item: Item) -> int:
    left = db.scalar(select(func.count()).select_from(Insight).where(
        Insight.item_id == item.id, Insight.tier.in_(("critical", "high")), Insight.read_at.is_(None)))
    return 0 if left else award(db, user, "item", item.id)
