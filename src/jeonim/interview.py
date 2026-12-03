"""AI 인터뷰 진행 엔진 (규칙 기반, AI 없이 동작).

회의록/2026-11-26의 규칙을 코드로 옮겼어요. 회의록에서 "구현 시 정의"로 남긴 부분은
아래 '구현 결정'에 적어 뒀어요.

구현 결정
1. 질문 순서: 개요 → 주제별 기본 질문을 '돌아가며'(W-1, T-1, R-1, P-1, H-1, D-1, 다음에 W-2, T-2 …)
   → 미답변 질문(U) → 마무리(E-1).
   12개 제한 안에서 6개 주제가 모두 한 번씩은 다뤄지게 하려는 거예요.
2. 질문 수에 포함: 실제로 화면에 나온 질문(기본·꼬리·미답변·마무리). 사용자가 '모름'·'건너뛰기'를 눌러도 포함.
3. 질문 수에 미포함: 규칙에 따른 자동 건너뛰기(앞 답변에서 이미 다룬 내용).
4. 마무리 질문(E-1)과, 이 업무에 걸린 미답변 질문(최대 3개)을 위한 자리는 처음부터 남겨 둬요.
   그래서 기본 질문 + 꼬리 질문은 '12 − 1(마무리) − 미답변 수'개까지 물어요.
5. 질문 수가 다 차면 남은 기본 질문은 status='limit'(건너뛰기, 질문 수 제한)으로 기록해요.
6. 이미 끝난 업무에 후임자 미답변 질문이 생기면 '추가 인터뷰'로 최대 3개를 더 물어요.
   추가 인터뷰는 별도 회차라서 12개 제한과 따로 세요.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from . import questions as Q
from .privacy import has_name, mask

UNKNOWN_WORDS = {"모름", "모르겠어요", "모르겠음", "잘 모르겠어요", "없음", "없어요", "없습니다", "건너뛰기"}

VAGUE_RE = re.compile(r"조심|신경\s?써|주의해야|주의가 필요|유의해야|잘 챙겨")
CASE_RE = re.compile(r"(케이스|경우|건|때)마다\s?(달라|다르)")
DEADLINE_RE = re.compile(r"마감|기한|빨라|늦어|앞당|미뤄|일정")
SITUATION_RE = re.compile(r"때|경우|적이|상황|하면|했더니|했는데")
REASON_RE = re.compile(r"때문|이유|해서|라서|니까|므로|려고")
TIME_RE = re.compile(r"\d|매일|매주|매달|매월|분기|연말|연초|월말|월초|주일|며칠|이틀|사흘")

# 자동 건너뛰기: 앞 답변에 이 말이 있으면 해당 질문은 이미 다뤘다고 봐요
AUTO_SKIP = {
    "R-3": ("R-1", re.compile(r"감사|점검|지적")),
    "W-2": ("W-1", re.compile(r"피해|못\s?(받|쓰)|막혀|불이익")),
    "D-2": ("D-1", re.compile(r"기록|이력|지난")),
}


@dataclass
class Item:
    id: str
    q: str
    kind: str  # base | follow | unanswered | closing
    a: str = ""
    status: str = "pending"  # pending | answered | unknown | skipped | limit | auto_skip
    parent: str | None = None
    note: str = ""

    @property
    def counted(self) -> bool:
        return self.status in {"answered", "unknown", "skipped"}

    @property
    def has_content(self) -> bool:
        return self.status == "answered" and bool(self.a.strip())


@dataclass
class TaskInterview:
    name: str
    items: list[Item] = field(default_factory=list)
    done: bool = False

    def to_dict(self) -> dict:
        return {"name": self.name, "done": self.done, "items": [asdict(i) for i in self.items]}

    @classmethod
    def from_dict(cls, d: dict) -> "TaskInterview":
        return cls(d["name"], [Item(**i) for i in d.get("items", [])], d.get("done", False))


def base_order() -> list[str]:
    """개요 → 주제를 돌아가며 → (마무리는 따로)."""
    order = [Q.OVERVIEW[0]]
    lists = [[q for q, _ in t["questions"]] for t in Q.TOPICS.values()]
    for depth in range(max(len(x) for x in lists)):
        order += [lst[depth] for lst in lists if depth < len(lst)]
    return order


def follow_up_reason(qid: str, answer: str) -> str | None:
    """꼬리 질문이 필요하면 이유 키(questions.FOLLOW_UPS의 키)를, 아니면 None."""
    a = answer.strip()
    if not a or a in UNKNOWN_WORDS:
        return None
    if has_name(a):
        return "name"  # 개인정보는 구체성과 상관없이 다시 물어요
    concrete = sum(bool(r.search(a)) for r in (SITUATION_RE, REASON_RE, TIME_RE)) >= 2
    if CASE_RE.search(a):
        return "case"
    if concrete:
        return None
    if VAGUE_RE.search(a):
        return "vague"
    if Q.topic_of(qid) == "T" and DEADLINE_RE.search(a) and not re.search(r"\d", a):
        if qid == "T-1" and re.search(r"연\s?1회|1년에 한", a):
            return None
        return "number"
    if len(re.sub(r"\s", "", a)) < 20:
        return "short"
    return None


class Interviewer:
    """한 업무의 인터뷰를 진행해요. 상태는 TaskInterview에 저장돼요."""

    def __init__(self, task: TaskInterview, unanswered: list[dict] | None = None):
        self.task = task
        # 이 업무에 걸린 열린 미답변 질문 (최대 3개)
        self.open_u = [u for u in (unanswered or []) if u.get("task") == task.name and u.get("status") == "open"]
        self.open_u = self.open_u[: Q.MAX_UNANSWERED_PER_INTERVIEW]
        if not task.items:
            self._build()

    # ---------- 준비 ----------
    def _build(self) -> None:
        items = [Item(qid, Q.text_of(qid), "base") for qid in base_order()]
        items += [Item(u["id"], u["q"], "unanswered") for u in self.open_u]
        items.append(Item(Q.CLOSING[0], Q.CLOSING[1], "closing"))
        self.task.items = items

    # ---------- 조회 ----------
    def asked_count(self) -> int:
        return sum(i.counted for i in self.task.items)

    def reserved(self) -> int:
        """아직 안 물은 미답변 질문 + 마무리 질문 자리."""
        return sum(1 for i in self.task.items if i.kind in {"unanswered", "closing"} and i.status == "pending")

    def budget_for_base(self) -> int:
        return Q.MAX_QUESTIONS - self.asked_count() - self.reserved()

    def current(self) -> Item | None:
        """지금 물어볼 질문. 없으면 None(인터뷰 끝)."""
        if self.task.done:
            return None
        for item in self.task.items:
            if item.status != "pending":
                continue
            if item.kind in {"base", "follow"}:
                if self._auto_skip(item):
                    continue
                if self.budget_for_base() <= 0:
                    self._limit_rest()
                    continue
            return item
        self.task.done = True
        return None

    def progress(self) -> tuple[int, int]:
        return self.asked_count(), Q.MAX_QUESTIONS

    # ---------- 답변 ----------
    def answer(self, text: str) -> Item | None:
        """현재 질문에 답해요. 꼬리 질문이 생기면 그 Item을 돌려줘요."""
        item = self.current()
        if item is None:
            return None
        raw = text.strip()
        if raw in UNKNOWN_WORDS:
            item.status = "skipped" if raw == "건너뛰기" else "unknown"
            item.a = raw
            return None
        item.a = mask(raw)
        item.status = "answered"
        if item.kind == "base":
            reason = follow_up_reason(item.id, raw)
            if reason and self.budget_for_base() > 0:
                fu = Item(f"{item.id}-f", Q.FOLLOW_UPS[reason], "follow", parent=item.id, note=reason)
                idx = self.task.items.index(item)
                self.task.items.insert(idx + 1, fu)
                return fu
        return None

    def mark(self, status: str) -> None:
        """'모름' 또는 '건너뛰기' 버튼."""
        item = self.current()
        if item:
            item.status = status
            item.a = "모름" if status == "unknown" else "건너뛰기"

    def empathy_for(self, item: Item) -> str | None:
        """어려운 주제(함정)에 답한 뒤 보여 줄 짧은 공감 한마디."""
        if item.has_content and Q.topic_of(item.id.replace("-f", "")) == "R":
            return Q.EMPATHY
        return None

    def reopen_for_unanswered(self, unanswered: list[dict]) -> int:
        """끝난 업무에 후임자 미답변 질문(최대 3개)을 붙여 '추가 인터뷰'를 열어요.
        추가 인터뷰는 별도 회차라서 12개 제한과 따로 세요. (구현 결정 6)"""
        have = {i.id for i in self.task.items}
        new = [u for u in unanswered if u.get("task") == self.task.name
               and u.get("status") == "open" and u["id"] not in have][: Q.MAX_UNANSWERED_PER_INTERVIEW]
        for u in new:
            self.task.items.append(Item(u["id"], u["q"], "unanswered", note="추가 인터뷰"))
        if new:
            self.task.done = False
        return len(new)

    # ---------- 내부 규칙 ----------
    def _auto_skip(self, item: Item) -> bool:
        rule = AUTO_SKIP.get(item.id)
        if not rule or item.kind != "base":
            return False
        src_id, pat = rule
        src = [i for i in self.task.items if i.id in (src_id, f"{src_id}-f") and i.has_content]
        if any(pat.search(i.a) for i in src):
            item.status = "auto_skip"
            item.note = f"{src_id} 답변에서 이미 다룸"
            return True
        return False

    def _limit_rest(self) -> None:
        for i in self.task.items:
            if i.status == "pending" and i.kind in {"base", "follow"}:
                i.status = "limit"
                i.note = "질문 수 제한으로 건너뜀"
