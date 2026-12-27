"""Editable Markdown notes, assembled in code from saved insights so nothing new can creep in."""


def clock(s) -> str:
    s = int(s)
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}" if s >= 3600 else f"{s // 60}:{s % 60:02}"


def where(x) -> str:
    return clock(x.start) if x.start is not None else f"page {x.page}" if x.page else ""


def compose_notes(item, rows, steps) -> str:
    b, out = item.brief, []
    out += ["## Summary", b["summary"], "## Key takeaways"]
    out.append("\n".join(f"- {t['text']}" for t in b["takeaways"]))
    main = [r for r in rows if r.tier in ("critical", "high")] or rows
    for cat in dict.fromkeys(r.category for r in main):
        out.append(f"## {cat}")
        for r in (r for r in main if r.category == cat):
            at = where(r)
            out.append(f"### {r.title}" + (f" ({at})" if at else ""))
            out.append(r.idea)
            if r.example:
                out.append(f"Example: {r.example}")
    if b["frameworks"]:
        out.append("## Frameworks")
        for f in b["frameworks"]:
            out.append(f"### {f['name']}")
            out.append("\n".join(f"{i}. {s}" for i, s in enumerate(f["steps"], 1)))
    quotes = [r for r in rows if r.quote]
    if quotes:
        out.append("## Quotes")
        out += [f"> {r.quote}" + (f" ({where(r)})" if where(r) else "") for r in quotes[:12]]
    out.append("## Action items (suggested by AI)")
    label = {"action": "Do", "start": "Start", "stop": "Stop", "experiment": "Experiment"}
    out.append("\n".join(f"- [ ] {label[k]}: {s['text']}" for k, s in steps if s["text"]))
    out += ["## Questions to reflect on", "\n".join(f"- {q}" for q in b["reflections"])]
    return "\n\n".join(x for x in out if x) + "\n"
