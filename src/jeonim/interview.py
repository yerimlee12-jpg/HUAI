"""전임자봇 인터뷰 진행 엔진(규칙 기반, AI 없이 동작).

기존 공개 함수·클래스·dataclass 필드를 유지하면서 답변 충실도 판단,
개인정보 저장 전 마스킹, 입력 검증을 보강했습니다.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from . import questions as Q
from .privacy import has_pii, mask

UNKNOWN_WORDS = {
    "모름", "모르겠어요", "모르겠음", "잘 모르겠어요", "없음", "없어요", "없습니다", "건너뛰기"
}

# 답변의 모호성 및 구체성을 판별하는 규칙입니다.
VAGUE_RE = re.compile(r"조심|신경\s?써|주의해야|주의가 필요|유의해야|잘 챙겨|유념")
CASE_RE = re.compile(r"(케이스|경우|건|때)마다\s?(달라|다르)")
DEADLINE_RE = re.compile(r"마감|기한|빨라|늦어|앞당|미뤄|일정|제출일")
SITUATION_RE = re.compile(r"때|경우|적이|상황|하면|했더니|했는데|발생하면|발생했")
REASON_RE = re.compile(r"때문|이유|해서|라서|니까|므로|려고|목적")
TIME_RE = re.compile(
    r"\d|매일|매주|매달|매월|분기|연말|연초|월말|월초|주일|며칠|이틀|사흘|매년|반기"
)
STEP_RE = re.compile(r"먼저|우선|첫째|첫 번째|그다음|다음으로|이후|마지막으로|순서대로|단계별")
ACTION_RE = re.compile(
    r"접수|확인|검토|작성|등록|제출|승인|결재|지급|정산|보관|회신|요청|조회|업로드|다운로드|처리|발송|입력|비교|대조"
)
RESOURCE_RE = re.compile(r"양식|서식|파일|폴더|공유폴더|시스템|메뉴|드라이브|서버|문서함|경로|공문|기록|이력|자료")
DEPARTMENT_RE = re.compile(r"부서|팀|실|과|센터|기관|담당")
ROLE_RE = re.compile(r"담당자|담당|주무관|사무관|대리|과장|차장|부장|팀장|실장|직책|직위")

# 앞선 답변에서 충분히 다룬 질문은 자동으로 건너뜁니다.
AUTO_SKIP = {
    "R-3": ("R-1", re.compile(r"감사|점검|지적")),
    "W-2": ("W-1", re.compile(r"피해|못\s?(받|쓰)|막혀|불이익")),
    "D-2": ("D-1", re.compile(r"기록|이력|지난|완료된 사례")),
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
        """실제로 사용자에게 제시된 질문 중 질문 수에 포함되는 상태인지 반환합니다."""
        return self.status in {"answered", "unknown", "skipped"}

    @property
    def has_content(self) -> bool:
        """실제 답변 내용이 저장되어 있는지 반환합니다."""
        return self.status == "answered" and bool(self.a.strip())


@dataclass
class TaskInterview:
    name: str
    items: list[Item] = field(default_factory=list)
    done: bool = False

    def to_dict(self) -> dict:
        """기존 JSON 저장 형식과 호환되는 dict를 반환합니다."""
        return {"name": self.name, "done": self.done, "items": [asdict(item) for item in self.items]}

    @classmethod
    def from_dict(cls, data: dict) -> "TaskInterview":
        """저장된 dict를 인터뷰 객체로 복원합니다."""
        return cls(
            data["name"],
            [Item(**item) for item in data.get("items", [])],
            data.get("done", False),
        )


def base_order() -> list[str]:
    """개요 → 각 주제의 첫 질문을 순환 → 각 주제의 다음 질문 순으로 반환합니다."""
    order = [Q.OVERVIEW[0]]
    question_lists = [[qid for qid, _ in topic["questions"]] for topic in Q.TOPICS.values()]
    for depth in range(max((len(items) for items in question_lists), default=0)):
        order.extend(items[depth] for items in question_lists if depth < len(items))
    return order


def _normalise_answer(answer: str) -> str:
    """공백과 입력값을 정리해 규칙 기반 평가의 일관성을 높입니다."""
    if answer is None:
        return ""
    return re.sub(r"\s+", " ", str(answer)).strip()


def _has_annual_frequency(answer: str) -> bool:
    """연 1회처럼 숫자가 없는 정상적인 주기를 예외 처리합니다."""
    return bool(re.search(r"연\s?1회|1년에\s?한\s?번|일년에\s?한\s?번|매년\s?한\s?번", answer))


def follow_up_reason(qid: str, answer: str) -> str | None:
    """꼬리 질문이 필요하면 FOLLOW_UPS의 키를, 아니면 None을 반환합니다.

    AI 호출을 추가하지 않고 규칙 기반 판단을 보강해 기존 앱과 호출 호환성을 유지합니다.
    반환 가능한 키: name, case, vague, number, short, steps, document, exception.
    """
    text = _normalise_answer(answer)
    if not text or text in UNKNOWN_WORDS:
        return None

    # 개인정보가 포함된 경우 답변의 구체성보다 개인정보 재수집 방지를 우선합니다.
    if has_pii(text):
        return "name"

    # 예외가 많다는 답변은 대표 사례를 다시 묻습니다.
    if CASE_RE.search(text):
        return "case"

    # 일정·마감 질문은 날짜나 기간을 확보했는지 먼저 확인합니다.
    if Q.topic_of(qid) == "T" and DEADLINE_RE.search(text):
        if not re.search(r"\d", text) and not _has_annual_frequency(text):
            return "number"

    # 막연한 주의 표현은 상황과 조치 방법을 확인합니다.
    if VAGUE_RE.search(text):
        return "vague"

    # 자료 관련 질문은 후임자가 실제 자료를 찾아갈 수 있는 단서가 있는지 확인합니다.
    if qid in {"D-1", "D-2"} and not RESOURCE_RE.search(text):
        if len(text.replace(" ", "")) < 45:
            return "document"

    # 자료 위치는 설명했지만 실제 처리 순서가 빠진 경우 순서 설명을 추가로 받습니다.
    if qid == "D-1" and RESOURCE_RE.search(text) and not (STEP_RE.search(text) or ACTION_RE.search(text)):
        return "steps"

    # 절차·예외 질문에서 단순히 '다르다'고만 답하면 구체적인 순서를 확인합니다.
    if qid in {"P-2", "R-1", "R-2"} and re.search(r"예외|다르|문제|실수|오류", text):
        if not (STEP_RE.search(text) or ACTION_RE.search(text)):
            return "exception"

    # 충분한 답변인지 여러 종류의 정보 단서로 평가합니다.
    signals = [
        bool(SITUATION_RE.search(text)),
        bool(REASON_RE.search(text)),
        bool(TIME_RE.search(text)),
        bool(STEP_RE.search(text)),
        bool(ACTION_RE.search(text)),
        bool(RESOURCE_RE.search(text)),
    ]
    signal_count = sum(signals)

    # 문의 부서·직책이 둘 다 제시된 답변은 실무상 유효한 정보로 인정합니다.
    if DEPARTMENT_RE.search(text) and ROLE_RE.search(text):
        return None

    # 정보 단서가 두 가지 이상이면 상세 답변으로 간주합니다.
    if signal_count >= 2:
        return None

    # 짧은 답변은 더 구체적인 설명을 요청합니다.
    if len(re.sub(r"\s", "", text)) < 20:
        return "short"

    # 길이는 길지만 처리 방법·상황·시점 등이 없는 추상적 답변도 보완합니다.
    if signal_count == 0:
        return "short"

    return None


class Interviewer:
    """한 업무의 인터뷰를 진행합니다. 상태는 TaskInterview에 저장됩니다."""

    def __init__(self, task: TaskInterview, unanswered: list[dict] | None = None):
        self.task = task
        # 현재 업무에 해당하는 미답변 질문 중 열린 항목만 최대 3개 사용합니다.
        self.open_u = [
            item
            for item in (unanswered or [])
            if item.get("task") == task.name and item.get("status") == "open"
        ][: Q.MAX_UNANSWERED_PER_INTERVIEW]
        if not task.items:
            self._build()

    # ---------- 준비 ----------
    def _build(self) -> None:
        """기본 질문, 미답변 질문, 마무리 질문의 초기 목록을 구성합니다."""
        items = [Item(qid, Q.text_of(qid), "base") for qid in base_order()]
        items.extend(
            Item(item["id"], item["q"], "unanswered")
            for item in self.open_u
            if item.get("id") and item.get("q")
        )
        items.append(Item(Q.CLOSING[0], Q.CLOSING[1], "closing"))
        self.task.items = items

    # ---------- 조회 ----------
    def asked_count(self) -> int:
        """실제로 질문한 항목 수를 계산합니다."""
        return sum(1 for item in self.task.items if item.counted)

    def reserved(self) -> int:
        """아직 제시하지 않은 미답변 질문과 마무리 질문의 예약 수를 계산합니다."""
        return sum(
            1
            for item in self.task.items
            if item.kind in {"unanswered", "closing"} and item.status == "pending"
        )

    def budget_for_base(self) -> int:
        """기본 질문과 꼬리 질문에 사용할 수 있는 남은 질문 수를 반환합니다."""
        return Q.MAX_QUESTIONS - self.asked_count() - self.reserved()

    def current(self) -> Item | None:
        """현재 제시할 질문을 반환합니다. 더 없으면 None을 반환합니다."""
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
        """현재 질문 진행 수와 기본 인터뷰 총 질문 한도를 반환합니다."""
        return self.asked_count(), Q.MAX_QUESTIONS

    # ---------- 답변 ----------
    def answer(self, text: str) -> Item | None:
        """현재 질문의 답변을 저장하고, 필요한 경우 꼬리 질문 Item을 반환합니다."""
        item = self.current()
        if item is None:
            return None

        raw = _normalise_answer(text)
        if not raw:
            # 빈 입력을 정상 답변으로 저장하지 않고 미답변 상태로 남기지 않도록 unknown 처리합니다.
            item.status = "unknown"
            item.a = "모름"
            item.note = "빈 답변"
            return None

        if raw in UNKNOWN_WORDS:
            item.status = "skipped" if raw == "건너뛰기" else "unknown"
            item.a = raw
            return None

        # 원문이 디스크에 남지 않도록 먼저 마스킹한 결과만 저장합니다.
        item.a = mask(raw)
        item.status = "answered"

        # 꼬리 질문은 기본 질문에 대해서만 생성합니다.
        if item.kind == "base":
            reason = follow_up_reason(item.id, raw)
            if reason and self.budget_for_base() > 0:
                follow_up = Item(
                    id=f"{item.id}-f",
                    q=Q.FOLLOW_UPS[reason],
                    kind="follow",
                    parent=item.id,
                    note=reason,
                )
                index = self.task.items.index(item)
                self.task.items.insert(index + 1, follow_up)
                return follow_up

        return None

    def mark(self, status: str) -> None:
        """UI의 '모름' 또는 '건너뛰기' 동작을 반영합니다."""
        if status not in {"unknown", "skipped"}:
            raise ValueError("status는 'unknown' 또는 'skipped'만 사용할 수 있습니다.")

        item = self.current()
        if item:
            item.status = status
            item.a = "모름" if status == "unknown" else "건너뛰기"

    def empathy_for(self, item: Item) -> str | None:
        """위험·실수 관련 답변 뒤에 표시할 공감 문구를 반환합니다."""
        if item.has_content and Q.topic_of(item.id.replace("-f", "")) == "R":
            return Q.EMPATHY
        return None

    def reopen_for_unanswered(self, unanswered: list[dict]) -> int:
        """완료된 업무에 후임자 미답변 질문을 추가 인터뷰로 붙입니다."""
        have = {item.id for item in self.task.items}
        new_items = [
            item
            for item in unanswered
            if item.get("task") == self.task.name
            and item.get("status") == "open"
            and item.get("id")
            and item.get("id") not in have
        ][: Q.MAX_UNANSWERED_PER_INTERVIEW]

        for item in new_items:
            self.task.items.append(
                Item(item["id"], item.get("q", ""), "unanswered", note="추가 인터뷰")
            )

        if new_items:
            self.task.done = False
        return len(new_items)

    # ---------- 내부 규칙 ----------
    def _auto_skip(self, item: Item) -> bool:
        """앞선 답변에서 이미 다룬 것으로 판단되는 기본 질문을 자동 건너뜁니다."""
        rule = AUTO_SKIP.get(item.id)
        if not rule or item.kind != "base":
            return False

        source_id, pattern = rule
        sources = [
            source
            for source in self.task.items
            if source.id in {source_id, f"{source_id}-f"} and source.has_content
        ]
        if any(pattern.search(source.a) for source in sources):
            item.status = "auto_skip"
            item.note = f"{source_id} 답변에서 이미 다룸"
            return True
        return False

    def _limit_rest(self) -> None:
        """질문 한도에 도달하면 남은 기본·꼬리 질문을 limit 상태로 표시합니다."""
        for item in self.task.items:
            if item.status == "pending" and item.kind in {"base", "follow"}:
                item.status = "limit"
                item.note = "질문 수 제한으로 건너뜀"
