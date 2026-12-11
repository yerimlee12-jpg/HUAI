"""인수인계서 생성. 

두 가지 방식
- 기본(AI 없이): 질문 ID로 항목을 나눠 답변 원문을 그대로 정리해요. 항상 동작해요.
- AI 정리: 답변을 읽기 좋은 문장으로 다듬고 '함정 지도'와 '주의할 것 TOP 3'을 뽑아요.
  모든 문장에 근거 ID가 있어야 하고, 근거 ID가 실제 '답한' 질문이 아니면 그 문장은 버려요.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Callable

from .interview import TaskInterview

logger = logging.getLogger(__name__)

# 인수인계서 항목 ← 질문 ID 앞부분
SECTIONS = [
    ("overview", "업무 개요", ["G0"]),
    ("why", "왜 이렇게 하나", ["W"]),
    ("schedule", "주기와 마감", ["T"]),
    ("traps", "⚠️ 함정 지도", ["R"]),
    ("practice", "관행 (규정에 없는 규칙)", ["P"]),
    ("contacts", "문의처 (부서·직책)", ["H"]),
    ("materials", "자료 위치", ["D"]),
    ("extra", "추가로 확인한 것", ["U"]),
    ("advice", "전임자의 한마디", ["E"]),
]

PROMPT = """너는 공공기관 인수인계서를 정리하는 도우미야.
아래 [인터뷰 기록]만 근거로 '{task}' 업무의 인수인계서 항목을 만들어.

규칙
1. 인터뷰 기록에 없는 내용은 절대 쓰지 마.
2. 모든 문장에 근거 질문 ID를 "src"에 넣어. (예: ["R-1", "R-1-f"])
3. 꼬리 질문 답변(ID 끝이 -f)은 원래 질문 답변과 합쳐서 하나의 문장으로 정리해.
4. 사람 이름, 연락처는 쓰지 마.
5. traps(함정 지도)는 실제 상황이 있는 것만 넣고, 각 항목을 situation(상황) / risk(무슨 일이 생기나) / action(이렇게 하세요)로 나눠.
6. top3는 이 업무에서 후임자가 가장 주의할 것 최대 3개.
7. 모든 섹션과 top3는 배열로 반환하고, 해당 내용이 없으면 []로 써. null은 쓰지 마.
8. src는 실제 근거 질문 ID 문자열의 배열로 써. 근거가 없는 항목은 넣지 마.
9. text, situation, risk, action은 문자열로 써. risk나 action에 근거가 없으면 빈 문자열로 써.
10. 각 text, situation, risk, action은 1~2문장으로 짧게 써. 답이 길어지면 중간에 잘려요.
11. JSON 앞뒤에 설명 문장이나 ``` 표시를 붙이지 마.

JSON으로만 답해. 형식:
{{"overview": [{{"text": "...", "src": ["G0-1"]}}],
  "why": [...], "schedule": [...], "practice": [...], "contacts": [...], "materials": [...],
  "extra": [...], "advice": [...],
  "traps": [{{"situation": "...", "risk": "...", "action": "...", "src": ["R-1"]}}],
  "top3": [{{"text": "...", "src": ["R-1"]}}]}}

[인터뷰 기록]
{records}
"""


def _prefix(qid: str) -> str:
    return qid.split("-")[0]


def answered(task: TaskInterview) -> dict[str, str]:
    return {i.id: i.a for i in task.items if i.has_content}


def unknowns(task: TaskInterview) -> list[dict]:
    out = []
    for i in task.items:
        if i.status in {"unknown", "skipped", "limit"} and i.kind != "follow":
            label = {"unknown": "모름", "skipped": "건너뛰기", "limit": "질문 수 제한"}[i.status]
            out.append({"id": i.id, "q": i.q, "why": label})
    return out


def build_basic(task: TaskInterview) -> dict:
    """AI 없이: 답변 원문을 항목별로 모아요. 꼬리 질문 답은 원래 답 뒤에 이어 붙여요."""
    ans = answered(task)
    doc = {key: [] for key, _, _ in SECTIONS}
    doc["traps"] = []
    for i in task.items:
        if not i.has_content or i.kind == "follow":
            continue
        text, src = i.a, [i.id]
        fu = ans.get(f"{i.id}-f")
        if fu:
            text, src = f"{text} → {fu}", [i.id, f"{i.id}-f"]
        for key, _, prefixes in SECTIONS:
            if _prefix(i.id) in prefixes:
                if key == "traps":
                    doc["traps"].append({"situation": text, "risk": "", "action": "", "src": src})
                else:
                    doc[key].append({"text": text, "src": src})
    doc["top3"] = [{"text": t["situation"], "src": t["src"]} for t in doc["traps"][:3]]
    doc["unknown"] = unknowns(task)
    doc["mode"] = "basic"
    return doc


def _records(task: TaskInterview) -> str:
    return "\n".join(f"[{i.id}] Q: {i.q}\nA: {i.a}" for i in task.items if i.has_content)

def _parse(raw: str) -> dict:
    """AI 응답에서 JSON 객체 하나를 꺼내요.

    - ```json 코드 블록이 있으면 그 안만 봐요. (닫는 ```가 없어도 괜찮아요)
    - JSON 앞에 안내 문장이 붙거나, 뒤에 설명이 더 붙어도 첫 번째 JSON 객체만 읽어요.
    """
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("AI response must be non-empty text")
    m = re.search(r"```(?:json)?\s*(.*?)```", raw, re.S)
    text = (m.group(1) if m else raw).strip()
    start = text.find("{")
    if start < 0:
        raise ValueError("AI response has no JSON object")
    # raw_decode는 JSON이 끝난 뒤의 글자는 무시해요. (json.loads는 'Extra data' 오류)
    doc, _ = json.JSONDecoder().raw_decode(text[start:])
    if not isinstance(doc, dict):
        raise ValueError("AI response must be a JSON object")
    return doc

def _text(value: object) -> str:
    """문자열만 문서에 넣어요. null이나 객체를 임의의 문장으로 바꾸지 않아요."""
    return value.strip() if isinstance(value, str) else ""


def _sources(value: object, valid_ids: set[str]) -> list[str]:
    """근거 ID 한 개는 목록으로 정리하고, 실제 답변에 있는 문자열 ID만 남겨요."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        # dict/list는 집합에서 검사하면 TypeError가 나므로 자료형부터 확인해요.
        if isinstance(item, str):
            qid = item.strip()
            if qid in valid_ids and qid not in out:
                out.append(qid)
    return out


def verify(doc: dict, valid_ids: set[str]) -> tuple[dict, int]:
    """형식이 잘못됐거나 근거 ID가 실제 답변에 없는 항목은 버려요."""
    if not isinstance(doc, dict):
        raise ValueError("AI document must be an object")
    dropped = 0
    out = {}
    for key in [k for k, _, _ in SECTIONS] + ["top3"]:
        keep = []
        out[key] = keep
        items = doc.get(key)
        if items is None:
            continue
        if not isinstance(items, list):
            dropped += 1
            continue
        for x in items:
            if not isinstance(x, dict):
                dropped += 1
                continue
            src = _sources(x.get("src"), valid_ids)
            field = "situation" if key == "traps" else "text"
            text = _text(x.get(field))
            if not src or not text:
                dropped += 1
                continue
            if key == "traps":
                keep.append({"situation": text, "risk": _text(x.get("risk")),
                             "action": _text(x.get("action")), "src": src})
            else:
                keep.append({"text": text, "src": src})
    return out, dropped


def build_ai(task: TaskInterview, llm: Callable[[str], str]) -> dict:
    """AI 정리. 실패하면 기본 방식으로 돌아가요."""
    valid = set(answered(task))
    if not valid:
        return build_basic(task)
    stage = "llm"
    try:
        raw = llm(PROMPT.format(task=task.name, records=_records(task)))
        stage = "parse"
        parsed = _parse(raw)
        stage = "verify"
        doc, dropped = verify(parsed, valid)
    except Exception as e:
        # 응답 원문이나 인터뷰 내용은 붙이지 않고, 오류 발생 위치를 서버 로그에 남겨요.
        logger.exception("AI handover failed at %s; using basic document", stage)
        basic = build_basic(task)
        reason = "AI 답이 너무 길어 중간에 잘렸어요" if "max_tokens" in str(e) else type(e).__name__
        basic["note"] = f"AI 정리에 실패해서 기본 방식으로 만들었어요. ({reason})"

        return basic
    if not any(doc.values()):
        # 근거를 확인할 수 있는 항목이 없으면 빈 AI 문서 대신 원래 답변을 남겨요.
        logger.warning("AI handover response had no supported entries; using basic document")
        basic = build_basic(task)
        basic["note"] = "AI가 정리한 내용에서 확인 가능한 근거를 찾지 못해 기본 방식으로 만들었어요."
        basic["dropped"] = dropped
        return basic
    doc["unknown"] = unknowns(task)
    doc["mode"] = "ai"
    doc["dropped"] = dropped
    return doc


def build_all(data: dict, llm: Callable[[str], str] | None = None) -> dict:
    """전체 인수인계서: 업무별 문서 + 미답변 질문."""
    tasks = [TaskInterview.from_dict(t) for t in data["tasks"]]
    docs = {t.name: (build_ai(t, llm) if llm else build_basic(t)) for t in tasks}
    open_u = [u for u in data.get("unanswered", []) if u["status"] == "open"]
    for u in open_u:
        if u["task"] in docs:
            docs[u["task"]]["unknown"].append({"id": u["id"], "q": u["q"], "why": "후임자 질문 (미답변)"})
    return {"meta": data["meta"], "tasks": docs}
