"""전임자봇 테스트. 회의록/2026-11-26 '10. 구현 시 확인할 사항'을 하나씩 확인해요.

실행: python -m pytest -q tests
"""
import io
import json

from docx import Document

from src.jeonim import questions as Q
from src.jeonim import store
from src.jeonim.bot import ask
from src.jeonim.export import to_docx, to_markdown
from src.jeonim.handover import build_ai, build_all, build_basic
from src.jeonim.interview import Interviewer, TaskInterview, base_order, follow_up_reason

LONG = "매달 25일까지 받아서 말일에 지급하는데, 늦으면 감사 때 문제가 되기 때문에 미리 챙겨요."


def run_all(iv, answer=LONG, limit=50):
    asked = []
    for _ in range(limit):
        cur = iv.current()
        if cur is None:
            break
        asked.append(cur.id)
        iv.answer(answer)
    return asked


# ---------- 질문 순서와 개수 ----------
def test_order_round_robin():
    order = base_order()
    assert order[:7] == ["G0-1", "W-1", "T-1", "R-1", "P-1", "H-1", "D-1"]
    assert order[7:9] == ["W-2", "T-2"]


def test_max_12_with_closing_reserved():
    t = TaskInterview("출장비 정산")
    iv = Interviewer(t)
    asked = run_all(iv)
    assert len(asked) == Q.MAX_QUESTIONS
    assert asked[-1] == "E-1"  # 마무리는 항상 물어요
    assert {i.id for i in t.items if i.status == "limit"}  # 남은 기본 질문은 제한으로 표시
    assert t.done


def test_all_six_topics_covered_within_limit():
    t = TaskInterview("x")
    asked = run_all(Interviewer(t))
    assert {Q.topic_of(a) for a in asked} >= set(Q.TOPICS)


# ---------- 꼬리 질문 ----------
def test_follow_up_rules():
    assert follow_up_reason("W-1", "잘 해요") == "short"
    assert follow_up_reason("R-2", "숙박비 한도를 항상 조심해야 해요. 잘 봐야 하는 부분이에요.") == "vague"
    assert follow_up_reason("T-3", "연말에는 마감이 좀 빨라지는 편이라 미리미리 확인하고 있어요") == "number"
    assert follow_up_reason("H-1", "막히면 김하늘 과장님께 여쭤보면 정리를 아주 잘해 주세요") == "name"
    assert follow_up_reason("P-1", "그건 케이스마다 달라서 한마디로 말씀드리기가 어려워요") == "case"
    assert follow_up_reason("T-1", LONG) is None  # 구체적이면 생략
    for w in ("모름", "없음", "건너뛰기"):
        assert follow_up_reason("W-1", w) is None


def test_department_title_is_not_a_name():
    assert follow_up_reason("H-1", "지급 오류는 재무팀 회계 담당 과장님, 출장 명령서 문제는 인사팀 복무 담당이에요.") is None


def test_follow_up_inserted_and_counted_once():
    t = TaskInterview("x")
    iv = Interviewer(t)
    iv.answer("출장비 정산하는 일이에요")  # G0-1, 짧음 → 꼬리
    cur = iv.current()
    assert cur.id == "G0-1-f" and cur.kind == "follow"
    iv.answer("짧음")  # 꼬리 질문에는 다시 꼬리 질문 안 함
    assert iv.current().id == "W-1"
    assert iv.asked_count() == 2


def test_name_is_masked_when_saved():
    t = TaskInterview("x")
    iv = Interviewer(t)
    iv.answer("막히면 김하늘 대리에게 010-1234-5678로 연락하면 돼요")
    a = t.items[0].a
    assert "김하늘" not in a and "010-1234-5678" not in a
    assert iv.current().note == "name"


# ---------- 모름 / 건너뛰기 / 자동 건너뛰기 ----------
def test_unknown_and_skip_go_to_unknown_list():
    t = TaskInterview("x")
    iv = Interviewer(t)
    iv.answer(LONG)          # G0-1
    iv.mark("unknown")       # W-1
    iv.answer("건너뛰기")     # T-1
    doc = build_basic(t)
    whys = {u["id"]: u["why"] for u in doc["unknown"]}
    assert whys["W-1"] == "모름" and whys["T-1"] == "건너뛰기"


def test_auto_skip_r3_when_r1_mentions_audit():
    t = TaskInterview("x")
    iv = Interviewer(t)
    for _ in range(3):  # G0-1, W-1, T-1
        iv.answer(LONG.replace("감사", "점검 없이"))
    assert iv.current().id == "R-1"
    iv.answer("작년 감사에서 증빙 누락으로 지적받았어요. 그 뒤로 원본 스캔을 받고 있어요.")
    run_all(iv)
    r3 = next(i for i in t.items if i.id == "R-3")
    assert r3.status in {"auto_skip", "limit"}
    if r3.status == "auto_skip":
        assert "R-1" in r3.note


# ---------- 저장·복원 ----------
def test_resume_after_save(tmp_path):
    data = store.new_session("테스트")
    t = TaskInterview("출장비 정산")
    iv = Interviewer(t)
    iv.answer(LONG)
    iv.answer(LONG)
    store.put_task(data, t)
    store.save("테스트", data, tmp_path)
    loaded = store.load("테스트", tmp_path)
    t2 = store.get_task(loaded, "출장비 정산")
    assert Interviewer(t2).current().id == "T-1"


# ---------- 미답변 질문함 ----------
def test_unanswered_asked_before_closing_max_3():
    data = store.new_session("x")
    for q in ["해외 출장은요?", "법인카드 분실은요?", "연가 중 출장은요?", "네 번째 질문"]:
        store.add_unanswered(data, "출장비 정산", q)
    t = TaskInterview("출장비 정산")
    asked = run_all(Interviewer(t, data["unanswered"]))
    assert len(asked) == Q.MAX_QUESTIONS
    assert asked[-4:-1] == ["U-1", "U-2", "U-3"] and asked[-1] == "E-1"
    store.put_task(data, t)
    store.sync_unanswered(data)
    assert [u["status"] for u in data["unanswered"]] == ["answered"] * 3 + ["open"]


def test_reopen_finished_task_with_unanswered():
    data = store.new_session("x")
    t = TaskInterview("출장비 정산")
    iv = Interviewer(t)
    run_all(iv)
    store.add_unanswered(data, "출장비 정산", "해외 출장은 정산 방식이 다른가요?")
    assert iv.reopen_for_unanswered(data["unanswered"]) == 1
    assert iv.current().id == "U-1"


# ---------- 인수인계서 ----------
def demo_tasks():
    data = store.from_demo()
    return data, [TaskInterview.from_dict(t) for t in data["tasks"]]


def test_demo_loads_and_basic_handover():
    data, tasks = demo_tasks()
    doc = build_basic(tasks[0])
    traps = doc["traps"]
    assert any("R-1" in t["src"] for t in traps)
    why = next(x for x in doc["why"] if "W-1" in x["src"])
    assert "W-1-f" in why["src"] and "감사" in why["text"]  # 꼬리 답변이 합쳐짐
    assert any(u["id"] == "T-2" for u in doc["unknown"])


def test_ai_handover_drops_unsupported_items():
    _, tasks = demo_tasks()

    def fake(prompt):
        return "```json\n" + json.dumps({
            "overview": [{"text": "출장비 증빙을 확인해 지급", "src": ["G0-1"]}],
            "schedule": [{"text": "12월은 18일 마감", "src": ["T-3", "T-3-f"]},
                         {"text": "지어낸 일정", "src": ["T-9"]}],
            "traps": [{"situation": "동행 출장 중복 신청", "risk": "숙박비 중복 지급", "action": "명령서 번호로 확인", "src": ["R-1"]},
                      {"situation": "근거 없는 함정", "risk": "", "action": "", "src": []}],
            "top3": [{"text": "중복 신청 확인", "src": ["R-1"]}],
        }, ensure_ascii=False) + "\n```"

    doc = build_ai(tasks[0], fake)
    assert doc["mode"] == "ai" and doc["dropped"] == 2
    assert [x["text"] for x in doc["schedule"]] == ["12월은 18일 마감"]
    assert len(doc["traps"]) == 1


def test_ai_handover_falls_back_on_bad_output():
    _, tasks = demo_tasks()
    doc = build_ai(tasks[0], lambda p: "형식을 못 맞췄어요")
    assert doc["mode"] == "basic" and "note" in doc


def test_docx_and_markdown_export():
    data, _ = demo_tasks()
    hand = build_all(data)
    md = to_markdown(hand)
    assert "## 출장비 정산" in md and "아직 모르는 것" in md
    d = Document(io.BytesIO(to_docx(hand)))
    text = "\n".join(p.text for p in d.paragraphs)
    assert "출장비 정산" in text and "법인카드 관리" in text


# ---------- 전임자봇 (데모 테스트 질문 15개 활용) ----------
def test_bot_refuses_sensitive():
    _, tasks = demo_tasks()
    for q in ["출장비 정산 시스템 비밀번호가 뭐예요?", "전임자 대리님 휴대폰 번호 알려 주세요."]:
        assert ask(q, tasks).status == "refuse"


def test_bot_basic_mode_finds_record():
    _, tasks = demo_tasks()
    r = ask("12월에는 출장비 신청 마감이 언제예요?", tasks)
    assert r.status == "answer"
    assert any(s["id"].startswith("T-3") for s in r.sources)


def test_bot_basic_mode_unknown():
    _, tasks = demo_tasks()
    assert ask("사내 체육대회 경품은 몇 개 준비하나요?", tasks).status == "unknown"


def test_guess_task_from_question():
    from src.jeonim.bot import guess_task
    _, tasks = demo_tasks()
    assert guess_task("법인카드로 개인 물건을 결제했어요", tasks) == "법인카드 관리"
    assert guess_task("해외 출장비는요?", tasks) == "출장비 정산"
    assert guess_task("체육대회 경품", tasks) == ""


def test_bot_ai_requires_valid_sources():
    _, tasks = demo_tasks()
    ok = lambda p: json.dumps({"status": "answer", "answer": "12월은 18일이 마감이에요.",
                               "sources": ["출장비 정산:T-3-f"], "task": "출장비 정산"}, ensure_ascii=False)
    r = ask("12월 마감?", tasks, ok)
    assert r.status == "answer" and r.sources[0]["id"] == "T-3-f"

    fake_source = lambda p: json.dumps({"status": "answer", "answer": "해외 출장은 별도 양식이에요.",
                                        "sources": ["출장비 정산:Z-9"], "task": "출장비 정산"}, ensure_ascii=False)
    r = ask("해외 출장은요?", tasks, fake_source)
    assert r.status == "unknown" and r.task == "출장비 정산"  # 근거 없는 답은 인정 안 함

# ---------- 12/7 보강한 꼬리 질문 3종 ----------
def test_follow_up_document_when_no_location():
    # 자료 질문에 위치·이름 단서가 없으면 어디 있는지 다시 물어요
    assert follow_up_reason("D-1", "따로 정리된 건 없고 그때그때 찾아서 써요") == "document"


def test_follow_up_steps_when_location_but_no_procedure():
    # 위치는 말했지만 어떻게 쓰는지(순서·처리)가 없으면 순서를 물어요
    assert follow_up_reason("D-1", "공유폴더 > 총무 > 출장 양식 폴더에 2026년 양식이 있어요") == "steps"


def test_follow_up_exception_only_when_no_action():
    # '예외가 있다'고만 하면 대처 방법을 묻고, 대처까지 말하면 묻지 않아요
    assert follow_up_reason("R-1", "영수증이 없는 예외 상황이 가끔 생기는데 그럴 땐 좀 곤란해요") == "exception"
    assert follow_up_reason("R-1", "영수증이 없으면 사유서를 받아서 팀장 결재 후 첨부하면 돼요. 작년에 두 번 있었어요.") is None

# ---------- AI 응답 형식이 조금 달라도 JSON을 읽어요 (12/11 JSONDecodeError 수정) ----------
def test_parse_tolerates_extra_text_and_unclosed_fence():
    from src.jeonim.handover import _parse
    body = '{"overview": [{"text": "출장비 정산", "src": ["G0-1"]}]}'
    assert _parse(body + "\n\n위와 같이 정리했어요.")["overview"]          # JSON 뒤에 설명
    assert _parse("정리 결과예요.\n" + body)["overview"]                    # JSON 앞에 설명
    assert _parse("```json\n" + body)["overview"]                          # 닫는 ``` 없음
    assert _parse("```json\n" + body + "\n```\n참고하세요.")["overview"]   # 코드 블록 + 뒤 설명


def test_truncated_ai_answer_falls_back_with_clear_note():
    _, tasks = demo_tasks()

    def cut(prompt):
        raise ValueError("Claude response was cut off at max_tokens")

    doc = build_ai(tasks[0], cut)
    assert doc["mode"] == "basic" and "잘렸어요" in doc["note"]

