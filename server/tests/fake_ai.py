"""Stand-in AI service, used only by the tests. It speaks the same HTTP protocol as Groq/Gemini.

Transcription really decodes the audio it receives: test files carry a tone each minute whose pitch
encodes the minute, so a wrong cut or offset shows up as a wrong timestamp.
"""
import json
import re
import subprocess
import tempfile

import numpy as np
from fastapi import FastAPI, Request, UploadFile
from fastapi.responses import JSONResponse

app = FastAPI()
S = {"stt": 0, "chat": 0, "embed": 0, "fail": [], "stt_log": [], "seen_lines": []}


@app.post("/_control")
async def control(r: Request):
    S.update(await r.json())
    return {}


@app.get("/_state")
def state():
    return S


def failure(where):
    if S["fail"] and S["fail"][0]["where"] == where:
        f = S["fail"].pop(0)
        return JSONResponse({"error": {"message": f.get("message", "simulated")}}, f["status"], headers=f.get("headers", {}))


@app.post("/audio/transcriptions")
def stt(file: UploadFile):
    if f := failure("stt"):
        return f
    S["stt"] += 1
    with tempfile.NamedTemporaryFile(suffix=".flac") as t:
        t.write(file.file.read())
        t.flush()
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", t.name, "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                             capture_output=True).stdout
    x = np.frombuffer(raw, "int16").astype("float32")
    n = 800
    loud = np.abs(x[:len(x) // n * n].reshape(-1, n)).mean(1) > 1500
    edges = np.flatnonzero(np.diff(np.r_[0, loud.astype(int), 0]))
    segs = []
    for a, b in edges.reshape(-1, 2):
        w = x[a * n:b * n]
        if len(w) < 8000:
            continue
        w = w[1600:9600] if len(w) >= 9600 else w
        hz = np.argmax(np.abs(np.fft.rfft(w * np.hanning(len(w))))) * 16000 / len(w)
        m = round((hz - 300) / 10)
        segs.append({"start": a * n / 16000, "end": b * n / 16000, "no_speech_prob": 0.01, "avg_logprob": -0.2,
                     "text": f" At marker {m} the speaker explains why distribution beats features for a new product."})
    S["stt_log"].append(len(x) / 16000)
    return {"language": "english", "segments": segs, "text": " ".join(s["text"] for s in segs)}


def extraction(body):
    lines = [(int(a), t) for a, t in re.findall(r"^\[(\d+)\](?: (?:[\d:]+|p\d+))? (.*)$", body, re.M)]
    S["seen_lines"] += [n for n, _ in lines]
    out = []
    for k, (n, t) in enumerate(lines[::4]):
        words = t.split()
        out.append({"line": n if k != 1 else 999999, "title": f"Claim from line {n}: {' '.join(words[:6])}", "idea": t[:300],
                    "simple": "", "why": "It changes what to do first.", "example": "", "apply": "Try it this week.",
                    "quote": "these words were never spoken by anyone" if k % 2 else " ".join(words[:12]),
                    "category": ["Business & Entrepreneurship", "Psychology & Human Behavior", "Beekeeping"][k % 3],
                    "subcategory": "Scaling", "tags": ["growth"], "tier": ["critical", "high", "interesting", "low"][k % 4],
                    "importance": 80, "usefulness": 70 - k % 9, "novelty": 140})
    return {"insights": out}


def answer(name, body):
    ids = [int(x) for x in re.findall(r"^\[(\d+)\]", body, re.M)]
    if name == "Extraction":
        return extraction(body)
    if name == "Ranking":
        cats = dict(re.findall(r"^\[(\d+)\].* \| (.+?) / ", body, re.M))
        tiers = dict(re.findall(r"^\[(\d+)\].* \| (\w+)$", body, re.M))
        return {"verdicts": [{"id": i, "duplicate_of": ids[0] if n == 4 else -1, "tier": tiers.get(str(i), "high"),
                              "importance": 80 - n % 30, "usefulness": 75, "novelty": 50, "category": cats.get(str(i), ""),
                              "subcategory": "Scaling"} for n, i in enumerate(ids)] +
                [{"id": 88888, "duplicate_of": 5, "tier": "low", "importance": 1, "usefulness": 1, "novelty": 1,
                  "category": "x", "subcategory": "x"}]}
    if name == "Synthesis":
        step = {"text": "Ask 3 customers how they found you", "detail": "Do it by Friday.", "area": "Startups", "insight": ids[0]}
        return {"title": "Better title", "speakers": "", "about": "About.", "why": "Why.", "gain": "Gain.",
                "takeaways": [{"text": f"Takeaway {i}", "insight": i} for i in ids[:5]], "value_score": 71,
                "value_reason": "Reason.", "summary": "Summary text.", "frameworks": [
                    {"name": "Loop", "steps": ["Ask", "Build"], "insight": ids[0]}],
                "actions": [step] * 3, "start": step, "stop": step, "experiment": step, "reflections": ["Q1?", "Q2?", "Q3?"]}
    if name == "Study":
        return {"cards": [{"insight": i, "front": f"Question {i}?", "back": f"Answer {i}"} for i in ids],
                "questions": [{"insight": i, "kind": "choice", "question": f"Q{i}?", "options": ["a", "b", "c", "d"],
                               "answer": i % 4, "explanation": "Because."} for i in ids]}
    if name == "ImageText":
        return {"title": "Pricing post", "source": "@someone", "paragraphs": ["Charge more than feels comfortable. " * 10]}
    if name == "Feedback":
        return {"score": 80, "got_right": "Yes.", "missing": "", "better": "Model answer."}


@app.post("/chat/completions")
async def chat(r: Request):
    if f := failure("chat"):
        return f
    S["chat"] += 1
    d = await r.json()
    body = d["messages"][-1]["content"]
    if not isinstance(body, str):
        body = " ".join(p.get("text", "") for p in body)
    name = d["response_format"]["json_schema"]["name"]
    if S.pop("garbage", None):
        return {"choices": [{"finish_reason": "stop", "message": {"content": '{"nope": 1}'}}]}
    if name == "Extraction" and S.pop("too_long", None):
        return {"choices": [{"finish_reason": "length", "message": {"content": "{"}}]}
    return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer(name, body))}}]}


@app.post("/embeddings")
async def embeddings(r: Request):
    if f := failure("embed"):
        return f
    S["embed"] += 1
    out = []
    for i, t in enumerate((await r.json())["input"]):
        v = np.full(64, 0.05)
        for w in re.findall(r"\w+", t.lower()):
            w = {"clients": "customers", "money": "pricing"}.get(w, w)  # a pretend synonym
            v[sum(w.encode()) % 64] += 1
        out.append({"index": i, "embedding": (v / np.linalg.norm(v)).tolist()})
    return {"data": out}
