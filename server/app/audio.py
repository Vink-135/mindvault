"""ffmpeg helpers: check, normalise, and cut long audio at pauses."""
import json
import re
import subprocess
from pathlib import Path

from .sources import BadInput


def _run(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, errors="replace")


def probe(path: Path) -> float:
    r = _run(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries",
              "format=duration,format_name:stream=codec_type", "-of", "json", str(path)], 120)
    try:
        d = json.loads(r.stdout)
        fmt = d["format"]["format_name"]
    except (ValueError, KeyError):
        raise BadInput("This file could not be read. It may be damaged or not really audio or video.")
    if re.search(r"hls|concat|dash|playlist", fmt):  # playlists can point at other files
        raise BadInput("Playlist files aren't supported. Upload the actual audio or video.")
    if not any(s.get("codec_type") == "audio" for s in d.get("streams", [])):
        raise BadInput("This video has no sound, so there is nothing to transcribe.")
    return float(d["format"].get("duration") or 0)


def normalise(src: Path, dst: Path, duration: float) -> float:
    """16 kHz mono FLAC: what Whisper uses internally, and exact to seek in."""
    tmp = dst.with_suffix(".part.flac")
    r = _run(["ffmpeg", "-y", "-v", "error", "-protocol_whitelist", "file", "-i", str(src), "-map", "0:a:0", "-vn",
              "-ac", "1", "-ar", "16000", "-c:a", "flac", str(tmp)], max(600, duration))
    if r.returncode or not tmp.exists():
        raise BadInput("The audio in this file could not be decoded.")
    tmp.rename(dst)
    return probe(dst)


def plan_cuts(path: Path, duration: float, target: float) -> list[list[float]]:
    """Split into about `target` seconds each, moving every cut to a nearby pause so no word is halved."""
    if duration <= target * 1.25:
        return [[0.0, duration]]
    r = _run(["ffmpeg", "-v", "info", "-nostats", "-i", str(path), "-af", "silencedetect=noise=-34dB:d=0.35",
              "-f", "null", "-"], max(600, duration))
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    mids = [(a + b) / 2 for a, b in zip(starts, ends)]
    cuts, at = [0.0], 0.0
    while duration - at > target * 1.25:
        want = at + target
        near = [m for m in mids if abs(m - want) <= min(45, target / 4)]
        at = min(near, key=lambda m: abs(m - want)) if near else want
        cuts.append(at)
    cuts.append(duration)
    return [[a, b] for a, b in zip(cuts, cuts[1:])]


def cut(path: Path, start: float, end: float, dst: Path) -> Path:
    r = _run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(path),
              "-c:a", "flac", str(dst)], 600)
    if r.returncode:
        raise BadInput("The audio could not be split for transcription.")
    return dst
