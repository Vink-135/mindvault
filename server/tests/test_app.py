import re
import threading
import time

import httpx
from http.server import BaseHTTPRequestHandler, HTTPServer

from conftest import tones, wait_for

TALK = "\n\n".join(f"Point {i}. Founders who talk to customers every week learn what to charge and why pricing matters, "
                   f"because the {i}th conversation always reveals something new about demand." for i in range(1, 60))
LONG = "\n\n".join(TALK.replace("Point", f"Part {n} point") for n in range(3))


def add_text(c, text=TALK, **kw):
    r = c.post("/api/items", json={"text": text, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def up(c, path, name=None):
    r = c.post("/api/uploads", params={"name": name or path.name}, content=path.read_bytes())
    assert r.status_code == 200, r.text
    return r.json()


def test_four_hour_audio_is_fully_processed_with_true_timestamps(world, tmp_path):
    c = world.client("long@x.com")
    i = up(c, tones(tmp_path / "podcast.mp3", 240))
    seen = set()
    while (s := c.get(f"/api/items/{i['id']}/status").json())["status"] in ("queued", "processing", "waiting"):
        seen.add(s["stage"])
        time.sleep(0.1)
    assert s["status"] == "ready", s
    assert "transcribing" in seen
    assert abs(s["duration"] - 240 * 60) < 5
    lines = c.get(f"/api/items/{i['id']}/transcript", params={"limit": 500}).json()["lines"]
    minutes = [int(re.search(r"marker (\d+)", x["text"])[1]) for x in lines]
    assert minutes == list(range(240)), "every minute present, in order, once"
    assert max(abs(x["start"] - (m * 60 + 5)) for x, m in zip(lines, minutes)) < 0.2
    st = world.state()
    assert st["stt"] == 24 and max(st["stt_log"]) < 700, "sent in ~10 minute parts"
    assert sorted(st["seen_lines"]) == list(range(240)), "the model read every line exactly once"
    d = c.get(f"/api/items/{i['id']}").json()
    assert d["playable"] and d["meta"]["parts"] == 24 and len(d["marks"]) > 10
    r = c.get(f"/api/items/{i['id']}/media", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100


def test_insights_are_cleaned_and_quotes_verified(world):
    c = world.client("clean@x.com")
    i = add_text(c)["id"]
    assert wait_for(c, i)["status"] == "ready"
    d = c.get(f"/api/items/{i}").json()
    ins = d["insight_list"]
    assert ins and not any("never spoken" in x["quote"] for x in ins), "invented quotes are dropped"
    assert any(x["quote"] for x in ins), "real quotes are kept"
    assert all(0 <= x["novelty"] <= 100 for x in ins)
    assert d["meta"]["found"] - d["meta"]["kept"] == 1, "duplicate merged"
    assert any(x["category"] == "Beekeeping" for x in ins), "new categories can appear"
    assert len(d["actions"]) == 6 and d["cards"] and d["questions"] and d["brief"]["value_score"] == 71
    assert d["title"] == "Better title"
    assert "## Summary" in d["notes"]


def test_duplicates_are_not_processed_twice(world):
    c = world.client("dup@x.com")
    a = add_text(c)
    wait_for(c, a["id"])
    n = world.state()["chat"]
    b = add_text(c, TALK.replace("\n\n", "\n \n"))
    assert b == {"id": a["id"], "duplicate": True} and world.state()["chat"] == n
    other = world.client("dup2@x.com")
    assert add_text(other)["duplicate"] is False


def test_crash_resumes_without_repeating_work(world, tmp_path):
    c = world.client("crash@x.com")
    i = up(c, tones(tmp_path / "a.mp3", 90, first=7))["id"]
    while world.state()["stt"] < 4:
        time.sleep(0.05)
    world.kill()
    before = world.state()["stt"]
    world.start()
    assert wait_for(c, i)["status"] == "ready"
    total = world.state()["stt"]
    assert before < 9 and total <= 9 + 3, f"only parts in flight are redone ({before} -> {total})"
    lines = c.get(f"/api/items/{i}/transcript", params={"limit": 500}).json()["lines"]
    assert [int(re.search(r"marker (\d+)", x["text"])[1]) for x in lines] == list(range(7, 97))


def test_rate_limits_pause_then_resume(world, tmp_path):
    c = world.client("rate@x.com")
    world.control(fail=[{"where": "stt", "status": 429, "headers": {"retry-after": "1"}},
                        {"where": "stt", "status": 429, "headers": {"retry-after": "27"}}])
    i = up(c, tones(tmp_path / "r.mp3", 3, first=100))["id"]
    s = wait_for(c, i, ("waiting", "ready", "failed"))
    assert s["status"] == "waiting" and "usage limit" in s["message"] and s["run_at"] > time.time() + 15
    assert wait_for(c, i)["status"] == "ready"


def test_bad_model_replies_and_overflow_recover(world):
    c = world.client("bad@x.com")
    world.control(garbage=True, too_long=True)
    i = add_text(c, TALK + "\n\nOne more closing thought about listening to people carefully every day.")["id"]
    assert wait_for(c, i)["status"] == "ready"
    n = c.get(f"/api/items/{i}/transcript").json()["total"]
    assert set(world.state()["seen_lines"]) == set(range(n))


def test_rejected_key_fails_clearly_and_can_be_retried(world):
    c = world.client("key@x.com")
    world.control(fail=[{"where": "chat", "status": 401}])
    i = add_text(c)["id"]
    s = wait_for(c, i)
    assert s["status"] == "failed" and "API key was rejected" in s["message"]
    c.post(f"/api/items/{i}/retry")
    assert wait_for(c, i)["status"] == "ready"


def test_links_media_feed_article_and_blocked(world, tmp_path):
    mp3 = tones(tmp_path / "ep.mp3", 3, first=50).read_bytes()

    class Site(BaseHTTPRequestHandler):
        def log_message(self, *_): pass

        def do_GET(self):
            base = f"http://127.0.0.1:{srv.server_port}"
            pages = {
                "/ep.mp3": ("audio/mpeg", mp3),
                "/feed": ("application/rss+xml", f"""<?xml version="1.0"?><rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel><title>Show</title>
                  <item><title>Ep 1</title><enclosure url="{base}/ep.mp3" type="audio/mpeg"/><itunes:duration>1:02:03</itunes:duration></item></channel></rss>""".encode()),
                "/post": ("text/html", ("<html><head><title>On pricing</title></head><body><article><h1>On pricing</h1>" +
                                        "".join(f"<p>{p}</p>" for p in TALK.split("\n\n")) + "</article></body></html>").encode())}
            if self.path not in pages:
                self.send_response(403); self.end_headers(); return
            t, b = pages[self.path]
            self.send_response(200); self.send_header("content-type", t); self.send_header("content-length", str(len(b)))
            self.end_headers(); self.wfile.write(b)
    srv = HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    c = world.client("links@x.com")
    p = c.post("/api/preview", json={"url": base + "/feed"}).json()
    assert p["episodes"][0]["title"] == "Ep 1" and p["episodes"][0]["duration"] == 3723
    i = c.post("/api/items", json={"url": p["episodes"][0]["url"], "title": "Ep 1", "creator": "Show", "kind": "podcast"}).json()["id"]
    assert wait_for(c, i)["status"] == "ready"
    d = c.get(f"/api/items/{i}").json()
    assert (d["title"], d["creator"], d["kind"]) == ("Ep 1", "Show", "podcast") and abs(d["duration"] - 180) < 2
    i = c.post("/api/items", json={"url": base + "/post"}).json()["id"]
    assert wait_for(c, i)["status"] == "ready"
    assert c.get(f"/api/items/{i}").json()["kind"] == "article"
    i = c.post("/api/items", json={"url": base + "/secret"}).json()["id"]
    s = wait_for(c, i)
    assert s["status"] == "needs_file" and "signing in" in s["message"]
    # The fallback finishes the same item.
    assert c.post(f"/api/items/{i}/text", json={"text": TALK}).status_code == 200
    assert wait_for(c, i)["status"] == "ready"
    assert c.get(f"/api/items/{i}").json()["url"] == base + "/secret"
    srv.shutdown()


def test_unreadable_platforms_say_why(world):
    c = world.client("no@x.com")
    r = c.post("/api/items", json={"url": "https://open.spotify.com/episode/abc"})
    assert r.status_code == 422 and "Spotify" in r.json()["detail"]
    r = c.post("/api/items", json={"url": "https://www.youtube.com/@channel"})
    assert r.status_code == 422 and "single YouTube video" in r.json()["detail"]


def test_documents_and_images(world, tmp_path):
    import docx
    from reportlab.pdfgen import canvas
    c = world.client("docs@x.com")
    p = tmp_path / "deck.pdf"
    k = canvas.Canvas(str(p))
    for pg in range(3):
        for n, chunk in enumerate(TALK.split("\n\n")[pg * 8:pg * 8 + 8]):
            k.drawString(40, 780 - n * 30, chunk[:95])
        k.showPage()
    k.save()
    i = up(c, p)["id"]
    assert wait_for(c, i)["status"] == "ready"
    assert {x["page"] for x in c.get(f"/api/items/{i}/transcript").json()["lines"]} == {1, 2, 3}
    d = docx.Document()
    [d.add_paragraph(x) for x in TALK.split("\n\n")]
    d.save(tmp_path / "n.docx")
    assert wait_for(c, up(c, tmp_path / "n.docx")["id"])["status"] == "ready"
    (tmp_path / "s.png").write_bytes(b"\x89PNG fake")
    i = up(c, tmp_path / "s.png")["id"]
    assert wait_for(c, i)["status"] == "ready"
    srt = "1\n00:00:01,000 --> 00:00:04,000\n" + "words here now " * 8 + "\n\n2\n01:10:00,500 --> 01:10:05,000\n" + "later words come " * 8
    (tmp_path / "x.srt").write_text(srt)
    i = up(c, tmp_path / "x.srt")["id"]
    assert wait_for(c, i)["status"] == "ready"
    assert c.get(f"/api/items/{i}/transcript").json()["lines"][-1]["start"] == 4200.5


def test_broken_and_silent_uploads(world, tmp_path):
    c = world.client("broken@x.com")
    (tmp_path / "b.mp4").write_bytes(b"not a video" * 100)
    s = wait_for(c, up(c, tmp_path / "b.mp4")["id"])
    assert s["status"] == "failed" and "could not be read" in s["message"]
    (tmp_path / "p.mp3").write_text("#EXTM3U\n#EXTINF:10,\nfile:///etc/passwd\n")
    assert wait_for(c, up(c, tmp_path / "p.mp3")["id"])["status"] == "failed"
    assert c.post("/api/uploads", params={"name": "x.exe"}, content=b"MZ").status_code == 415
    s = wait_for(c, up(c, tones(tmp_path / "q.mp3", 1, first=-30))["id"])  # 0 Hz tone: silence
    assert s["status"] == "needs_file" and "No speech" in s["message"]


def test_search_learning_loop_and_exports(world):
    c = world.client("learn@x.com")
    i = add_text(c, LONG, creator="Raj")["id"]
    wait_for(c, i)
    add_text(c, "\n\n".join(f"Bees number {n} dance to tell the hive where flowers are, which is a language of angles and distance measured from the sun." for n in range(40)))
    time.sleep(3)
    r = c.get("/api/search", params={"q": "What have I learned about bees dancing?"}).json()
    assert r["mode"] == "meaning" and "Bees" in r["insights"][0]["idea"] and r["lines"]
    assert c.get("/api/search", params={"q": "What did Raj say about pricing?"}).json()["insights"][0]["source"]["creator"] == "Raj"

    h = c.get("/api/home").json()
    assert h["level"]["xp"] == 0, "importing alone earns nothing"
    assert len(h["feed"]["top"]) == 3 and h["feed"]["action"] and h["feed"]["forgotten"] is None and h["due"] == 15
    x = h["feed"]["top"][0]["id"]
    assert c.post(f"/api/insights/{x}/read").json()["xp"] == 2
    assert c.post(f"/api/insights/{x}/read").json()["xp"] == 0
    assert x in [t["id"] for t in c.get("/api/home").json()["feed"]["top"]], "feed is stable through the day"
    assert c.patch(f"/api/insights/{x}", json={"applied": True, "saved": True, "note": "Tried it with two clients today."}).json()["xp"] == 35
    c.patch(f"/api/insights/{x}", json={"applied": False})
    a = h["feed"]["action"]["id"]
    assert c.patch(f"/api/actions/{a}", json={"done": True}).json()["xp"] == 25
    assert c.get("/api/home").json()["level"]["xp"] == 2 + 5 + 25

    cards = c.get("/api/cards").json()
    assert cards[0]["next"] == ["10 min", "1 day", "1 day", "4 days"]
    c.post(f"/api/cards/{cards[0]['id']}", json={"rating": 3})
    c.post(f"/api/cards/{cards[1]['id']}", json={"rating": 1})
    left = c.get("/api/cards").json()
    assert len(left) == 13 and cards[0]["id"] not in [k["id"] for k in left], "daily new-card limit holds"
    q = c.get("/api/quiz").json()[0]
    assert "answer" not in q
    res = c.post(f"/api/quiz/{q['id']}", json={"choice": 9}).json()
    assert res["correct"] is False
    assert c.post(f"/api/quiz/{q['id']}", json={"choice": res["answer"]}).json()["correct"]
    e = c.get("/api/explain").json()
    assert c.post(f"/api/explain/{e['id']}", json={"answer": "Talk to customers weekly to learn price."}).json()["score"] == 80
    pr = c.get("/api/progress").json()
    assert pr["streak"]["days"] == 1 and any(b["earned"] for b in pr["badges"]) and c.get("/api/remember").json()["started"] == 2

    c.patch(f"/api/items/{i}", json={"notes": "# मेरे नोट्स\n\nEdited **by me**. कीमत ₹500 है।\n\n- one\n- two", "folder": "Work", "thoughts": "Mine"})
    assert c.get(f"/api/items/{i}").json()["notes"].startswith("# मेरे"), "edits persist"
    assert "Mine" in c.get(f"/api/items/{i}/export.md").text
    assert c.get(f"/api/items/{i}/export.pdf").content[:5] == b"%PDF-"
    assert [x["id"] for x in c.get("/api/items", params={"folder": "Work"}).json()] == [i]
    assert len(c.get("/api/items", params={"category": "Beekeeping"}).json()) == 2
    assert all(x["applied_at"] is None for x in c.get("/api/insights", params={"applied": "no"}).json())
    assert len(c.get("/api/explore").json()["categories"]) == 3


def test_accounts_are_isolated(world):
    a, b, nobody = world.client("a@x.com"), world.client("b@x.com"), world.client()
    i = add_text(a)["id"]
    wait_for(a, i)
    x = a.get(f"/api/items/{i}").json()["insight_list"][0]["id"]
    for r in (b.get(f"/api/items/{i}"), b.get(f"/api/items/{i}/transcript"), b.get(f"/api/items/{i}/export.md"),
              b.delete(f"/api/items/{i}"), b.patch(f"/api/insights/{x}", json={"saved": True}), b.get(f"/api/insights/{x}")):
        assert r.status_code == 404
    assert nobody.get("/api/items").status_code == 401 and b.get("/api/items").json() == []
    assert b.post("/api/items", json={"text": TALK}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert nobody.post("/api/login", json={"email": "a@x.com", "password": "wrong password"}).status_code == 401
    assert nobody.get("/../../.env").status_code in (200, 404, 503) and "API_KEY" not in nobody.get("/%2e%2e/%2e%2e/.env").text
    assert a.delete(f"/api/items/{i}").status_code == 200 and a.get("/api/insights").json() == []
    assert a.request("DELETE", "/api/me", json={"email": "a@x.com", "password": "long enough"}).status_code == 200
    assert a.get("/api/me").status_code == 401


def test_deleting_while_processing(world, tmp_path):
    c = world.client("del@x.com")
    i = up(c, tones(tmp_path / "d.mp3", 40, first=120))["id"]
    wait_for(c, i, ("processing",))
    assert c.delete(f"/api/items/{i}").status_code == 200
    time.sleep(2)
    assert not list((world.tmp / "data" / "media").glob(f"{i}*"))
    assert wait_for(c, add_text(c)["id"])["status"] == "ready", "the worker carries on"


def test_bookmarklet_hands_a_transcript_straight_into_the_vault(world):
    c = world.client("handoff@x.com")
    c.get("/api/me")  # any ordinary page load hands the browser the cookie
    token = c.cookies.get("mv_handoff")
    assert token, "the browser is given a handoff cookie"
    # The bookmarklet posts from youtube.com, so it carries that cookie and never the session.
    b = httpx.Client(base_url=world.url, timeout=120, trust_env=False)
    r = b.post("/import", data={"text": TALK, "title": "A talk worth keeping", "creator": "TEDx",
                                "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
               headers={"origin": "https://www.youtube.com", "sec-fetch-site": "cross-site"},
               cookies={"mv_handoff": token}, follow_redirects=False)
    assert r.status_code == 303, r.text
    assert r.headers["location"].startswith("/item/"), r.headers["location"]
    assert "mv_session" in r.headers.get("set-cookie", ""), "the new tab arrives signed in"
    item = r.headers["location"].rsplit("/", 1)[1]
    d = c.get(f"/api/items/{item}").json()
    assert d["title"] == "A talk worth keeping" and d["creator"] == "TEDx" and d["kind"] == "text"
    assert d["url"].endswith("dQw4w9WgXcQ")
    assert wait_for(c, item)["status"] == "ready"
    assert c.get(f"/api/items/{item}/transcript", params={"limit": 5}).json()["lines"]


def test_bookmarklet_handoff_refuses_other_origins_and_unknown_browsers(world):
    c = world.client("handoff2@x.com")
    c.get("/api/me")
    token = c.cookies.get("mv_handoff")
    other = httpx.post(world.url + "/import", data={"text": TALK},
                       headers={"origin": "https://evil.example", "sec-fetch-site": "cross-site"},
                       cookies={"mv_handoff": token}, trust_env=False)
    assert other.status_code == 403 and "only takes transcripts" in other.text
    unknown = httpx.post(world.url + "/import", data={"text": TALK},
                         headers={"origin": "https://www.youtube.com", "sec-fetch-site": "cross-site"},
                         cookies={"mv_handoff": "not-a-real-token"}, trust_env=False)
    assert unknown.status_code == 409 and "didn't recognise" in unknown.text
    # every other cross-site write is still refused
    blocked = httpx.post(world.url + "/api/items", json={"text": TALK},
                         headers={"origin": "https://www.youtube.com", "sec-fetch-site": "cross-site"},
                         cookies={"mv_handoff": token}, trust_env=False)
    assert blocked.status_code == 403 and "Cross-site" in blocked.text


def test_bookmarklet_fetch_gets_json_and_the_origin_it_came_from(world):
    c = world.client("handoff3@x.com")
    c.get("/api/me")
    token = c.cookies.get("mv_handoff")
    r = httpx.post(world.url + "/import",
                   data={"text": TALK, "title": "Fetch way", "creator": "TEDx",
                         "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa"},
                   headers={"origin": "https://www.youtube.com", "sec-fetch-site": "cross-site",
                            "accept": "application/json"},
                   cookies={"mv_handoff": token}, trust_env=False)
    assert r.status_code == 200, r.text
    assert r.headers["access-control-allow-origin"] == "https://www.youtube.com"
    assert r.headers["access-control-allow-credentials"] == "true"
    body = r.json()
    assert body["url"] == f"/item/{body['id']}"
    assert wait_for(c, body["id"])["status"] == "ready"
    # a page that is not YouTube gets nothing, not even a readable error
    bad = httpx.post(world.url + "/import", data={"text": TALK},
                     headers={"origin": "https://evil.example", "accept": "application/json"},
                     cookies={"mv_handoff": token}, trust_env=False)
    assert bad.status_code == 403 and "access-control-allow-origin" not in bad.headers
    assert bad.json()["detail"].startswith("This address only takes")
