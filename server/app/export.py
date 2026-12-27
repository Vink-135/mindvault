import io
import re
from datetime import datetime
from html import escape
from pathlib import Path

from .notes import clock

FONTS = Path(__file__).parent / "fonts"


def header(item) -> list[tuple[str, str]]:
    out = [("Creator", item.creator), ("Source", item.url), ("Length", clock(item.duration) if item.duration else ""),
           ("Saved", datetime.fromtimestamp(item.created_at).strftime("%d %b %Y"))]
    return [(k, v) for k, v in out if v]


def markdown(item, insights) -> str:
    out = [f"# {item.title}", "\n".join(f"- {k}: {v}" for k, v in header(item)), item.notes.strip()]
    if item.thoughts.strip():
        out += ["## My thoughts", item.thoughts.strip()]
    if mine := [i for i in insights if i.note.strip()]:
        out += ["## My notes on insights"] + [f"**{i.title}**\n\n{i.note.strip()}" for i in mine]
    return "\n\n".join(out) + "\n"


def pdf(item, insights) -> bytes:
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    for name, f in (("NS", "NotoSansDevanagari_400Regular.ttf"), ("NSB", "NotoSansDevanagari_700Bold.ttf")):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, FONTS / f, shapable=True))
    pdfmetrics.registerFontFamily("NS", normal="NS", bold="NSB", italic="NS", boldItalic="NSB")
    ink = HexColor("#1d1c22")

    def st(size, lead, before=0, after=6, font="NS", **k):
        return ParagraphStyle(f"s{size}{font}{before}{k}", fontName=font, fontSize=size, leading=lead, spaceBefore=before,
                              spaceAfter=after, textColor=k.pop("color", ink), shaping=1, **k)
    styles = {"# ": st(20, 28, 0, 8, "NSB"), "## ": st(14, 20, 14, 5, "NSB"), "### ": st(11, 16, 8, 3, "NSB")}
    body, quote = st(10.5, 16.5), st(10.5, 16.5, leftIndent=14, color=HexColor("#5b4bc4"))
    bullet = st(10.5, 16.5, after=3, leftIndent=14, bulletIndent=2)

    def inline(t: str) -> str:
        return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escape(t))
    flow, para = [], []

    def flush():
        if para:
            flow.append(Paragraph(inline(" ".join(para)), body))
            para.clear()
    for line in markdown(item, insights).split("\n"):
        s = line.strip()
        h = next((k for k in ("### ", "## ", "# ") if s.startswith(k)), None)
        li = re.match(r"(?:[-*]|(\d+)\.)\s+(\[[ xX]\]\s+)?(.*)", s)
        if h:
            flush()
            p = Paragraph(inline(s[len(h):]), styles[h])
            p.keepWithNext = 1
            flow.append(p)
        elif s.startswith("> "):
            flush()
            flow.append(Paragraph(inline(s[2:]), quote))
        elif li:
            flush()
            flow.append(Paragraph(inline(li[3]), bullet, bulletText=f"{li[1]}." if li[1] else "-"))
        elif s:
            para.append(s)
        else:
            flush()
    flush()
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, title=item.title, author="MindVault", leftMargin=22 * mm, rightMargin=22 * mm,
                      topMargin=20 * mm, bottomMargin=20 * mm).build(flow or [Spacer(1, 1)])
    return buf.getvalue()
