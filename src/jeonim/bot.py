"""전임자봇: 후임자의 질문에 인터뷰 기록만 근거로 답해요.

결과 status
- answer : 기록에 근거가 있음 (근거 ID 표시)
- unknown: 기록에 없음 → 미답변 질문함에 등록 → 다음 인터뷰 때 전임자에게 물어봄
- refuse : 비밀번호·연락처 같은 민감 정보 요청 → 답하지 않음
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Callable

from .interview import TaskInterview
from .privacy import is_sensitive_question

REFUSE_MSG = "비밀번호, 연락처 같은 개인정보나 보안 정보는 알려 드릴 수 없어요. 담당 부서에 직접 확인해 주세요."
UNKNOWN_MSG = "전임자 기록에 없는 내용이에요. 미답변 질문함에 넣어 둘게요. 다음 인터뷰 때 전임자에게 물어볼 수 있어요."
MIN_SCORE = 0.12  # AI 없이 검색할 때, 이보다 낮으면 '기록 없음'

PROMPT = """너는 휴직·퇴사한 전임자를 대신해 후임자의 질문에 답하는 '전임자봇'이야.
아래 [인수인계 기록]만 근거로 답해. 기록에 없는 내용은 추측하지 말고 모른다고 해.

규칙
1. 기록에 근거가 있으면 status는 "answer", 답은 2~3문장, 근거 질문 ID를 sources에 넣어.
2. 기록에 근거가 없으면 status는 "unknown", answer는 빈칸, sources는 [].
3. 이 질문이 어느 업무에 대한 것인지 task에 업무 이름을 넣어. 모르겠으면 "".
4. 일반 상식이나 다른 회사 이야기로 답을 채우지 마.

JSON으로만 답해: {{"status": "answer|unknown", "answer": "...", "sources": ["업무명:질문ID"], "task": "..."}}

[인수인계 기록]
{records}

[후임자 질문]
{question}
"""


@dataclass
class BotReply:
    status: str
    answer: str
    sources: list[dict] = field(default_factory=list)  # [{"task", "id", "q", "a"}]
    task: str = ""


def _records(tasks: list[TaskInterview]) -> tuple[str, dict]:
    lines, index = [], {}
    for t in tasks:
        for i in t.items:
            if i.has_content:
                key = f"{t.name}:{i.id}"
                index[key] = {"task": t.name, "id": i.id, "q": i.q, "a": i.a}
                lines.append(f"[{key}] Q: {i.q} / A: {i.a}")
    return "\n".join(lines), index


def _parse(raw: str) -> dict:
    m = re.search(r"```(?:json)?\s*(.*?)```", raw, re.S)
    raw = m.group(1) if m else raw
    return json.loads(raw[raw.find("{"):])


def ask_ai(question: str, tasks: list[TaskInterview], llm: Callable[[str], str]) -> BotReply:
    records, index = _records(tasks)
    try:
        r = _parse(llm(PROMPT.format(records=records, question=question)))
    except Exception:
        return ask_basic(question, tasks)
    sources = [index[s] for s in r.get("sources", []) if s in index]
    task = r.get("task", "") if r.get("task") in {t.name for t in tasks} else ""
    if r.get("status") == "answer" and sources and r.get("answer"):
        return BotReply("answer", r["answer"], sources, task or sources[0]["task"])
    # 근거 없는 '답'은 인정하지 않아요
    return BotReply("unknown", UNKNOWN_MSG, [], task)


def ask_basic(question: str, tasks: list[TaskInterview]) -> BotReply:
    """AI 없이: 질문과 가장 비슷한 답변 기록을 찾아 보여 줘요."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    _, index = _records(tasks)
    if not index:
        return BotReply("unknown", UNKNOWN_MSG)
    docs = [f"{v['q']} {v['a']}" for v in index.values()]
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 3), sublinear_tf=True).fit(docs + [question])
    sims = cosine_similarity(vec.transform([question]), vec.transform(docs))[0]
    ranked = sorted(zip(index.values(), sims), key=lambda x: -x[1])
    if ranked[0][1] < MIN_SCORE:
        return BotReply("unknown", UNKNOWN_MSG)
    top = [v for v, s in ranked[:2] if s >= MIN_SCORE]
    answer = "AI 없이 찾은 가장 비슷한 기록이에요.\n\n" + "\n".join(f"- {v['a']}" for v in top)
    return BotReply("answer", answer, top, top[0]["task"])


def guess_task(question: str, tasks: list[TaskInterview]) -> str:
    """질문에 업무 이름의 단어가 들어 있으면 그 업무로 추정해요. (예: '법인카드' → 법인카드 관리)"""
    q = question.replace(" ", "")
    best, score = "", 0
    for t in tasks:
        words = [w for w in t.name.split() if len(w) >= 2]
        s = sum(len(w) for w in words if w in q)
        if s > score:
            best, score = t.name, s
    return best


def ask(question: str, tasks: list[TaskInterview], llm: Callable[[str], str] | None = None) -> BotReply:
    if is_sensitive_question(question):
        return BotReply("refuse", REFUSE_MSG)
    return ask_ai(question, tasks, llm) if llm else ask_basic(question, tasks)
