"""Drives the real app in a phone-sized browser and saves screenshots."""
import os
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).parent))
import conftest as C

out = Path(sys.argv[1]); out.mkdir(exist_ok=True)
import tempfile
w = C.World(Path(tempfile.mkdtemp()))
w.ai.kill(); w.ai.wait()
w.ai = subprocess.Popen([sys.executable, "-m", "uvicorn", "demo_ai:app", "--port", str(w.ai_port), "--log-level", "warning"], cwd=C.SERVER / "tests", env=w.env)
C.wait_up(w.ai_url + "/_state")
w.start()
import demo_ai
errors = []
import atexit
atexit.register(lambda: (w.kill(), w.ai.kill(), print('problems:', errors)))
with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, locale="en-IN", timezone_id="Asia/Kolkata")
    pg = ctx.new_page(); pg.set_default_timeout(8000)
    pg.on("console", lambda m: m.type == "error" and "401" not in m.text and errors.append(m.text))
    pg.on("pageerror", lambda e: errors.append(str(e)))
    n = [0]
    def shot(name, full=False):
        pg.wait_for_timeout(450); n[0] += 1
        pg.screenshot(path=str(out / f"{n[0]:02}-{name}.png"), full_page=full)
        over = pg.evaluate("document.documentElement.scrollWidth - innerWidth")
        if over > 0: errors.append(f"{name}: {over}px sideways scroll")
        small = pg.evaluate("""[...document.querySelectorAll('button,a,input,select')].filter(e=>e.offsetParent&&!e.closest('.strip')&&!e.classList.contains('quiet')).map(e=>[e.className||e.textContent.slice(0,20),Math.round(e.getBoundingClientRect().width),Math.round(e.getBoundingClientRect().height)]).filter(x=>x[2]<34||x[1]<34)""")
        if small: print(name, "small targets", small[:4])
    pg.goto(w.url); pg.wait_for_selector("form"); shot("signup")
    pg.fill("#name", "Vinayak"); pg.fill("#email", "v@example.com"); pg.fill("#password", "correct horse"); pg.click("text=Create account")
    pg.click("text=Build startups"); pg.click("text=Get better at business"); shot("goals")
    pg.click("text=Continue"); shot("prefs"); pg.click("text=Open my vault")
    pg.wait_for_selector(".first"); shot("home-empty")
    pg.click(".import-link"); pg.wait_for_selector("#url"); shot("import")
    pg.click("role=radio[name=Text]"); pg.fill("#t", "Meera Kulkarni on selling to small-town India"); pg.fill("#b", demo_ai.transcript()); pg.click("text=Process this")
    pg.wait_for_selector(".item-title"); shot("working")
    pg.wait_for_selector(".timeline", timeout=30000); shot("brief"); shot("brief-full", True)
    pg.click("text=/Read the .* key insights/"); pg.wait_for_timeout(3500); shot("insight")
    pg.click("role=radio[name=Insights]"); pg.evaluate("scrollTo(0,0)"); shot("insights")
    pg.click("role=radio[name=Apply]"); pg.locator("[role=checkbox]").first.click(); shot("apply", True)
    pg.click("role=radio[name=Notes]"); shot("notes")
    pg.click("text=Edit"); pg.fill(".editor", pg.input_value(".editor") + "\n\nEdited by the test."); pg.wait_for_timeout(1600); assert pg.locator("text=Saved").count()
    pg.click("role=radio[name=Source]"); pg.wait_for_selector(".transcript p"); shot("source")
    pg.click("role=radio[name=Insights]"); pg.locator(".when").nth(2).click(); pg.wait_for_selector(".here"); shot("jump-to-line")
    pg.click("[aria-label=More]"); shot("details"); pg.keyboard.press("Escape")
    for t in ("Home", "Vault", "Explore", "Remember", "Profile"):
        pg.click(f".tabs >> text={t}"); pg.wait_for_timeout(500); shot(t.lower()); 
        if t in ("Home", "Profile"): shot(t.lower() + "-full", True)
    pg.click(".tabs >> text=Vault"); pg.fill("[type=search]", "what have I learned about pricing?"); pg.keyboard.press("Enter"); pg.wait_for_selector(".insight"); shot("search")
    pg.goto(w.url + "/remember/cards"); pg.wait_for_selector(".front"); shot("card"); pg.click("text=Show answer"); shot("card-back"); pg.click(".ratings .main"); pg.wait_for_timeout(300); assert pg.locator("text=2 of").count()
    pg.goto(w.url + "/remember/quiz"); pg.wait_for_selector(".options"); pg.locator(".options button").nth(0).click(); shot("quiz")
    pg.goto(w.url + "/explore/Business%20%26%20Entrepreneurship"); pg.wait_for_selector(".insight"); shot("category")
    pg.reload(); pg.wait_for_selector(".insight")
    # a link that can't be read here: the honest fallback
    pg.goto(w.url + "/import"); pg.fill("#url", "https://open.spotify.com/episode/x"); pg.click("text=Check link"); pg.wait_for_selector(".problem"); shot("blocked-link")
    pg.set_viewport_size({"width": 320, "height": 640}); pg.goto(w.url); pg.wait_for_selector(".quests"); shot("small-home", True)
    c2 = b.new_context(viewport={"width": 1280, "height": 820}, storage_state=ctx.storage_state()); p2 = c2.new_page(); p2.goto(w.url); p2.wait_for_selector(".quests"); p2.wait_for_timeout(500); p2.screenshot(path=str(out / "99-desktop.png"))
    b.close()
