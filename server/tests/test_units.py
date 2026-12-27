import pytest

from app import sources as s
from app.db import Card
from app.learning import schedule


@pytest.mark.parametrize("url", ["https://youtu.be/dQw4w9WgXcQ?si=abc", "youtube.com/watch?v=dQw4w9WgXcQ&t=33",
                                 "https://m.youtube.com/shorts/dQw4w9WgXcQ", "https://www.youtube.com/live/dQw4w9WgXcQ?x=1"])
def test_youtube_links_share_one_identity(url):
    assert s.identify(url) == ("youtube", "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube:dQw4w9WgXcQ")


def test_instagram_and_tracking():
    assert s.identify("https://www.instagram.com/reel/C1abc_-/?igsh=zzz")[2] == "instagram:C1abc_-"
    assert s.identify("https://a.com/x?utm_source=q&id=2")[2] == s.identify("https://a.com/x?id=2")[2]


def test_private_addresses_are_refused(monkeypatch):
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)
    for u in ("http://127.0.0.1/x", "http://169.254.169.254/latest", "http://10.0.0.1/", "http://[::1]/"):
        with pytest.raises(s.BadInput):
            s._check_public(u)


def test_youtube_transcript_paste_keeps_times():
    got = s.parse_text("0:00\nhello and welcome\n0:07\ntoday we talk\n1:02:03\nabout pricing")
    assert [(x["start"], x["text"]) for x in got] == [(0, "hello and welcome"), (7, "today we talk"), (3723, "about pricing")]


def test_captions_json3_and_merge():
    ev = [{"tStartMs": i * 2000, "dDurationMs": 4000, "segs": [{"utf8": "some words"}, {"utf8": " here"}]} for i in range(40)]
    ev.insert(3, {"tStartMs": 6000, "aAppend": 1, "segs": [{"utf8": "\n"}]})
    lines = s.merge_lines(s.parse_json3({"events": ev}))
    assert sum(len(x["text"].split()) for x in lines) == 120 and all(len(x["text"].split()) <= 28 for x in lines)
    assert lines[1]["start"] == 18


def test_caption_choice_prefers_original_language(monkeypatch):
    class Y:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def urlopen(self, u):
            import io
            return io.BytesIO(b'{"events":[{"tStartMs":0,"segs":[{"utf8":"%s"}]}]}' % u.encode())
    monkeypatch.setattr(s, "_ydl", lambda **k: Y())
    f = lambda n: [{"ext": "json3", "url": n}]
    assert s.captions({"language": "hi", "subtitles": {"en": f("translated")}, "automatic_captions":
                       {"en": f("auto-en"), "hi-orig": f("hindi")}})[0][0]["text"] == "hindi"
    assert s.captions({"language": "hi", "subtitles": {}, "automatic_captions": {"en": f("no"), "hi-orig": f("hindi")}})[0][0]["text"] == "hindi"
    assert s.captions({"language": "hi", "subtitles": {"hi": f("mine")}, "automatic_captions": {"hi-orig": f("auto")}})[0][0]["text"] == "mine"
    assert s.captions({"language": "en", "subtitles": {}, "automatic_captions": {}}) is None


def test_schedule_grows_and_resets():
    c = Card(ease=2.5, interval=0, reps=0, lapses=0)
    seen = []
    for _ in range(5):
        c.ease, c.interval, _w = schedule(c, 3)
        c.reps += 1
        seen.append(c.interval)
    assert seen == [1, 3, 7.5, 18.8, 47]
    assert schedule(c, 1)[1:] == (0, 600) and schedule(c, 2)[1] < schedule(c, 3)[1] < schedule(c, 4)[1]
