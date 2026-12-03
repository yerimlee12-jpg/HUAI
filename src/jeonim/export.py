"""인수인계서 내보내기 (Word .docx, 마크다운 .md)."""
from __future__ import annotations

import io
from datetime import date

from docx import Document
from docx.shared import Pt, RGBColor

from .handover import SECTIONS

DISCLAIMER = "이 인수인계서는 전임자봇 AI 인터뷰로 작성됐어요. [ ] 안은 근거가 된 인터뷰 질문 번호예요. 내용은 전임자가 확인한 뒤 사용하세요."


def _src(x) -> str:
    return f" [{', '.join(x['src'])}]"


def to_markdown(hand: dict) -> str:
    m = hand["meta"]
    L = [f"# 인수인계서 — {m.get('title', '')}", "",
         f"- 담당: {m.get('dept', '')} / {m.get('role', '')}",
         f"- 인계 사유: {m.get('reason', '')}",
         f"- 작성일: {date.today().isoformat()}",
         f"- 업무 수: {len(hand['tasks'])}개", "", f"> {DISCLAIMER}", ""]
    top = [(n, x) for n, d in hand["tasks"].items() for x in d.get("top3", [])][:3]
    if top:
        L += ["## 한눈에 보기: 가장 주의할 것", ""] + [f"{i}. **{n}** — {x['text']}{_src(x)}" for i, (n, x) in enumerate(top, 1)] + [""]
    for name, d in hand["tasks"].items():
        L += [f"## {name}", ""]
        for key, title, _ in SECTIONS:
            if key == "traps":
                if d["traps"]:
                    L += [f"### {title}", "", "| 상황 | 무슨 일이 생기나 | 이렇게 하세요 | 근거 |", "|---|---|---|---|"]
                    L += [f"| {t['situation']} | {t['risk']} | {t['action']} | {', '.join(t['src'])} |" for t in d["traps"]]
                    L.append("")
                continue
            if d.get(key):
                L += [f"### {title}", ""] + [f"- {x['text']}{_src(x)}" for x in d[key]] + [""]
        if d.get("unknown"):
            L += ["### ❓ 아직 모르는 것", ""] + [f"- [{u['id']}] {u['q']} ({u['why']})" for u in d["unknown"]] + [""]
    return "\n".join(L)


def to_docx(hand: dict) -> bytes:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Malgun Gothic"
    style.font.size = Pt(10.5)
    m = hand["meta"]
    doc.add_heading(f"인수인계서 — {m.get('title', '')}", 0)
    t = doc.add_table(rows=0, cols=2)
    t.style = "Table Grid"
    for k, v in [("담당", f"{m.get('dept', '')} / {m.get('role', '')}"), ("인계 사유", m.get("reason", "")),
                 ("작성일", date.today().isoformat()), ("업무 수", f"{len(hand['tasks'])}개")]:
        r = t.add_row().cells
        r[0].text, r[1].text = k, v
    p = doc.add_paragraph()
    run = p.add_run(DISCLAIMER)
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    top = [(n, x) for n, d in hand["tasks"].items() for x in d.get("top3", [])][:3]
    if top:
        doc.add_heading("한눈에 보기: 가장 주의할 것", 1)
        for n, x in top:
            doc.add_paragraph(f"{n} — {x['text']}{_src(x)}", style="List Number")

    for name, d in hand["tasks"].items():
        doc.add_heading(name, 1)
        for key, title, _ in SECTIONS:
            if key == "traps":
                if d["traps"]:
                    doc.add_heading(title, 2)
                    tb = doc.add_table(rows=1, cols=4)
                    tb.style = "Table Grid"
                    for c, h in zip(tb.rows[0].cells, ["상황", "무슨 일이 생기나", "이렇게 하세요", "근거"]):
                        c.text = h
                    for tr in d["traps"]:
                        cells = tb.add_row().cells
                        for c, v in zip(cells, [tr["situation"], tr["risk"], tr["action"], ", ".join(tr["src"])]):
                            c.text = v
                continue
            if d.get(key):
                doc.add_heading(title, 2)
                for x in d[key]:
                    doc.add_paragraph(f"{x['text']}{_src(x)}", style="List Bullet")
        if d.get("unknown"):
            doc.add_heading("❓ 아직 모르는 것", 2)
            for u in d["unknown"]:
                doc.add_paragraph(f"[{u['id']}] {u['q']} ({u['why']})", style="List Bullet")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
