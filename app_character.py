"""전임자봇 캐릭터 버전 (공유용) — Streamlit 앱

app.py 와 같은 기능을, 여행가방 캐릭터가 말을 거는 화면으로 보여 줘요.
인터뷰·인수인계서·전임자봇 규칙은 모두 src/jeonim 을 그대로 써요.

실행:  streamlit run app_character.py
"""
from __future__ import annotations

import json
import os
from html import escape

import streamlit as st

from src.jeonim import llm as llm_mod
from src.jeonim import questions as Q
from src.jeonim import store
from src.jeonim.bot import ask, guess_task
from src.jeonim.export import to_docx, to_markdown
from src.jeonim.handover import build_all
from src.jeonim.interview import Interviewer, TaskInterview

st.set_page_config(page_title="전임자봇", page_icon="🧳", layout="wide", initial_sidebar_state="collapsed")

# 캐릭터 화면은 밝은 배경 전용이라, 어두운 모드에서도 밝게 보이게 해요. (app.py 설정은 그대로)
try:
    from streamlit import config as _config

    for _k, _v in {"base": "light", "primaryColor": "#E8772E", "backgroundColor": "#FFF8EC",
                   "secondaryBackgroundColor": "#FFFFFF", "textColor": "#2b2b2b"}.items():
        _config.set_option(f"theme.{_k}", _v)
except Exception:
    pass

try:
    for k in ("LLM_PROVIDER", "LLM_MODEL", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OLLAMA_URL",
              "PUBLIC_DEMO", "AI_CALL_LIMIT"):
        if k in st.secrets and not os.environ.get(k):
            os.environ[k] = str(st.secrets[k])
except Exception:
    pass

# 공유용이라 공개 모드가 기본이에요. (기록은 방문자 각자의 탭에만, AI 호출 횟수 제한)
# 내 PC에 기록을 저장하고 싶을 때만 PUBLIC_DEMO=0 으로 켜요.
PUBLIC = os.environ.get("PUBLIC_DEMO", "1").lower() in ("1", "true", "yes")
AI_CALL_LIMIT = int(os.environ.get("AI_CALL_LIMIT", "20"))

KIND_LABEL = {"base": "기본 질문", "follow": "꼬리 질문", "unanswered": "후임자가 궁금해한 질문", "closing": "마무리 질문"}
STATUS_LABEL = {"answered": "답변", "unknown": "모름", "skipped": "건너뛰기",
                "limit": "질문 수 제한", "auto_skip": "앞에서 다룸", "pending": "대기"}
DEMO_NAME = "예시_가상공사_총무팀"
SUGGESTIONS = ["12월에는 출장비 신청 마감이 언제예요?", "영수증을 사진으로 받아도 돼요?",
               "해외 출장은 정산 방식이 달라요?", "법인카드 잃어버리면 어디에 연락해요?",
               "숙박비 한도표는 어디 있어요?"]
# 예시 답 (모두 가상). 여기 없는 질문은 data/demo_interview.json 에서 찾아요.
EXTRA_EXAMPLES = {
    "출장비 정산": {
        "W-1-f": "예전에 사진으로만 받았다가 감사 때 금액이 안 보인다고 증빙 미비로 지적받았어요. 그 뒤로 스캔본만 받아요.",
        "W-2": "지급이 늦어지면 직원들이 출장비를 자기 돈으로 떠안게 되고, 연말이면 예산 처리도 못 해요.",
        "T-2": "매월 25일까지 신청받아요. 놓치면 다음 달에 지급돼서 문의가 많이 와요.",
        "P-2": "급하게 잡힌 출장은 명령서 결재가 늦을 때가 있어요. 그때는 먼저 인사팀에 확인하고 처리해요.",
        "H-2": "인사팀 복무 담당과 재무팀 회계 담당이랑 매월 확인할 일이 있어요.",
        "D-2": "공유 드라이브 출장비 폴더에 연도별 처리 기록이 있어요. 출장 명령서 번호로 조회하면 돼요.",
    },
    "법인카드 관리": {
        "W-1": "정산이 늦으면 다음 달 카드 한도가 막혀서 팀 전체가 카드를 못 써요. 그래서 매월 초에 바로 처리해요.",
        "T-1": "매월 5일까지 전월 사용분 정산을 올려야 해요.",
        "R-1": "주말이랑 심야 사용은 조심해야 해요.",
        "R-1-f": "사유를 안 적어 두면 점검 때 소명 요청이 와요. 언제, 누구와, 무슨 업무로 썼는지 다음 날 바로 적어 두세요.",
        "R-2": "사용 목적을 빠뜨리기 쉬워요. 제출하기 전에 영수증과 사용 내역을 하나씩 대조해서 확인하세요.",
        "P-1": "사용한 다음 날 바로 사유를 한 줄씩 받아 둬요. 나중에 물어보면 기억을 못 하기 때문이에요.",
        "P-2": "온라인 결제는 영수증이 늦게 나올 때가 있어요. 그때는 먼저 결제 화면을 제출받고 나중에 교체해요.",
        "H-1": "카드 분실이나 한도 문제는 재무팀 자금 담당 주임이에요.",
        "D-1": "공유 드라이브 총무팀 폴더 안 법인카드 폴더에서 정산 양식을 확인해요.",
        "D-2": "법인카드 폴더에 월별 정산 기록이 보관돼 있어요.",
    },
}

ss = st.session_state
ss.setdefault("view", "home")


# ---------------- 기록·AI (app.py 와 같은 규칙) ----------------
def save() -> None:
    store.sync_unanswered(ss.data)
    if PUBLIC:
        ss.setdefault("mine", {})[ss.name] = ss.data
    else:
        store.save(ss.name, ss.data)


def record_names() -> list[str]:
    return list(ss.get("mine", {})) if PUBLIC else store.list_sessions()


def ai_left() -> int:
    return max(AI_CALL_LIMIT - ss.get("ai_calls", 0), 0) if PUBLIC else 10**9


def get_llm():
    if not llm_mod.available() or ai_left() <= 0:
        return None
    call = llm_mod.get_llm()

    def counted(prompt: str) -> str:
        if ai_left() <= 0:  # 업무가 여러 개일 때도 제한을 넘지 않게 (넘으면 기본 방식으로 돌아가요)
            raise RuntimeError("AI 체험 횟수를 다 썼어요")
        ss.ai_calls = ss.get("ai_calls", 0) + 1
        return call(prompt)

    return counted


def use_record(name: str, data: dict) -> None:
    ss.name, ss.data = name, data
    for k in ("hand", "sel", "flash", "reply"):
        ss.pop(k, None)


def new_record(title: str, dept: str, role: str, reason: str) -> None:
    base = name = store.safe_name(title)
    n = 2
    while name in record_names():  # 같은 이름의 기록을 덮어쓰지 않게
        name, n = f"{base}_{n}", n + 1
    use_record(name, store.new_session(title, dept, role, reason))
    save()


def open_record(name: str) -> None:
    use_record(name, ss.mine[name] if PUBLIC else store.load(name))


def load_demo() -> None:
    if DEMO_NAME in record_names():
        open_record(DEMO_NAME)
    else:
        use_record(DEMO_NAME, store.from_demo())
        save()


def all_tasks() -> list[TaskInterview]:
    return [store.get_task(ss.data, t["name"]) for t in ss.data["tasks"]]


def has_answers() -> bool:
    return "data" in ss and any(i.has_content for t in all_tasks() for i in t.items)


@st.cache_data
def demo_examples() -> dict:
    with open("data/demo_interview.json", encoding="utf-8") as f:
        demo = json.load(f)
    out: dict[str, dict] = {}
    for t in demo["tasks"]:
        ex = out.setdefault(t["name"], {})
        for x in t["qa"]:
            if x["a"] not in ("모름", "건너뛰기"):
                ex[x["id"]] = x["a"]
            if "follow_up" in x:
                ex[x["id"] + "-f"] = x["follow_up"]["a"]
        ex.update(EXTRA_EXAMPLES.get(t["name"], {}))
    return out


# ---------------- 버튼 동작 ----------------
def go(view: str) -> None:
    ss.view = view
    ss.pop("flash", None)
    if view == "ask":
        ss.pop("reply", None)


def go_newcomer() -> None:
    if not has_answers():
        load_demo()
    go("ask")


def go_demo() -> None:
    load_demo()
    ss.hand = build_all(ss.data, None)
    go("doc")


def go_practice() -> None:
    new_record("연습용 인수인계", "총무팀", "대리", "부서 이동")
    ss.data["tasks"] = [TaskInterview(n).to_dict() for n in ("출장비 정산", "법인카드 관리")]
    save()
    go("talk")


def go_record(name: str) -> None:
    open_record(name)
    go("talk")


def pick_task(name: str) -> None:
    ss.sel = name
    ss.pop("flash", None)


def fill(key: str, text: str) -> None:
    ss[key] = text


def ask_unanswered(name: str) -> None:
    task = store.get_task(ss.data, name)
    iv = Interviewer(task, ss.data["unanswered"])
    iv.reopen_for_unanswered(ss.data["unanswered"])
    store.put_task(ss.data, task)
    save()
    ss.sel = name
    go("talk")


def ask_bot(q: str) -> None:
    tasks = all_tasks()
    r = ask(q, tasks, get_llm())
    if r.status == "unknown":
        target = r.task or guess_task(q, tasks) or (tasks[0].name if len(tasks) == 1 else "미분류")
        u = store.add_unanswered(ss.data, target, q)
        r.answer += f" (미답변 질문 {u['id']}, 업무: {target})"
    ss.reply = {"q": q, "status": r.status, "answer": r.answer, "sources": r.sources}
    ss.data.setdefault("bot_log", []).append(ss.reply)
    save()


def not_my_answer() -> None:
    r = ss.reply
    store.add_unanswered(ss.data, r["sources"][0]["task"], r["q"])
    ss.reply = {**r, "status": "unknown", "answer": "앗, 그렇군요! 질문함에 넣어 두고 다음에 전임자에게 물어볼게요.", "sources": []}
    save()


# ---------------- 화면: 스타일과 캐릭터 ----------------
CSS = """<style>
@import url('https://fonts.googleapis.com/css2?family=Jua&family=Noto+Sans+KR:wght@400;500;700&display=swap');
.stApp{--ink:#2b2b2b;color-scheme:light;background:#FFF8EC radial-gradient(#F0E2CB 2.2px,transparent 2.6px) 0 0/28px 28px;color:var(--ink);font-family:'Noto Sans KR','Malgun Gothic',sans-serif;word-break:keep-all;overflow-wrap:anywhere}
[data-testid="stHeader"]{background:transparent}
[data-testid="stSidebar"],[data-testid="stSidebarCollapsedControl"],[data-testid="stExpandSidebarButton"]{display:none}
[data-testid="stMainBlockContainer"]{max-width:1080px;padding:2.5rem 1.25rem 2rem}
.stApp h1,.stApp h2,.stApp h3,.stApp h4{font-family:'Jua','Noto Sans KR',sans-serif;font-weight:400;color:var(--ink)}
.stApp p,.stApp li,.stApp label,.stApp td,.stApp th{color:var(--ink)}
.stApp button[data-testid^="stBaseButton-"]{font-size:18px;border:3px solid var(--ink);border-radius:99px;background:#fff;color:var(--ink);min-height:48px;padding:6px 20px;box-shadow:0 4px 0 var(--ink);transition:transform .1s,box-shadow .1s}
.stApp button[data-testid^="stBaseButton-"] p{font-family:'Jua','Noto Sans KR',sans-serif;font-size:18px;color:var(--ink)}
.stApp button[data-testid^="stBaseButton-primary"]{background:#F6A15B}
.stApp button[data-testid^="stBaseButton-"]:hover{background:#FFD58A;color:var(--ink);border-color:var(--ink)}
.stApp button[data-testid^="stBaseButton-"]:active{transform:translateY(3px);box-shadow:0 1px 0 var(--ink)}
.stApp button[data-testid^="stBaseButton-"]:disabled{opacity:.5}
.stApp button:focus-visible{outline:3px solid #A8460B!important;outline-offset:3px}
.st-key-nav{margin-bottom:.5rem}
.st-key-nav button[data-testid^="stBaseButton-"]{box-shadow:none;border-color:transparent;background:transparent;min-height:44px;padding:4px 14px}
.st-key-nav button[data-testid="stBaseButton-primary"]{background:#FFD58A;border-color:var(--ink)}
.st-key-choices button[data-testid^="stBaseButton-"]{border-width:4px;border-radius:24px;box-shadow:0 6px 0 var(--ink);padding:14px 22px;justify-content:flex-start;text-align:left}
.st-key-choices button>div,.st-key-choices button [data-testid="stMarkdownContainer"]{width:100%;justify-content:flex-start;text-align:left}
.stApp [data-testid="stCaptionContainer"],.stApp [data-testid="stCaptionContainer"] *{color:#6a5a48!important;opacity:1!important}
.st-key-choices button p{font-size:23px!important;line-height:1.35}
.st-key-choices button p *{font:400 16px/1.5 'Noto Sans KR',sans-serif!important}
.st-key-newcomer button[data-testid^="stBaseButton-"]{background:#FFD58A}
.st-key-chips button[data-testid^="stBaseButton-"]{box-shadow:none;border-width:2.5px;min-height:44px;text-align:left}
.st-key-chips button p{font-family:'Noto Sans KR',sans-serif!important;font-size:16px!important}
.stApp [data-testid="stTextInputRootElement"],.stApp [data-testid="stTextArea"] div:has(>textarea),.stApp [data-baseweb="input"],.stApp [data-baseweb="textarea"],.stApp [data-baseweb="select"]>div,.stApp [data-testid="stChatInput"]>div{background:#fff!important;border:3px solid var(--ink)!important;border-radius:18px!important}
.stApp [data-baseweb="base-input"],.stApp [data-baseweb="input"]>div{background:#fff!important}
.stApp input,.stApp textarea{color:var(--ink)!important;-webkit-text-fill-color:var(--ink);font-size:17px!important;background:transparent!important}
.stApp input::placeholder,.stApp textarea::placeholder{color:#786a5b!important;-webkit-text-fill-color:#786a5b;opacity:1}
.stApp [data-testid="stForm"]{border:0;padding:0}
.st-key-newform [data-testid="stForm"],.st-key-paper,.st-key-boxlist{background:#fff;border:4px solid var(--ink);border-radius:26px;padding:22px 26px}
.st-key-boxlist{border-style:dashed}
.stApp [data-testid="stExpander"] details{background:#fff;border:2.5px solid var(--ink);border-radius:18px}
.jb-note{color:#6a5a48;font-size:14.5px;line-height:1.6}
.jb-note a{color:#A8460B;font-weight:700}
.jb-me{margin-left:auto;width:fit-content;max-width:88%;background:#FFD58A;border:3px solid #2b2b2b;border-radius:20px 20px 4px 20px;padding:8px 16px}
.jb-bubble{position:relative;background:#fff;color:#2b2b2b;border:4px solid #2b2b2b;border-radius:28px;padding:18px 24px;font:400 clamp(20px,2.3vw,25px)/1.45 'Jua','Noto Sans KR',sans-serif;white-space:pre-line;margin-left:12px}
.jb-bubble.long{font:400 17px/1.65 'Noto Sans KR',sans-serif}
.jb-bubble:before{content:"";position:absolute;left:-15px;top:50%;width:26px;height:26px;margin-top:-13px;background:#fff;border:solid #2b2b2b;border-width:0 0 4px 4px;transform:rotate(45deg)}
.jb-packs{display:flex;gap:5px;align-items:center}
.jb-packs span{flex:1;height:14px;border:2.5px solid #2b2b2b;border-radius:9px;background:#fff}
.jb-packs .on{background:#E8772E}
.jb-packs em{font:400 18px 'Jua',sans-serif;white-space:nowrap;margin-left:6px}
.jb-bot svg{width:100%;max-height:56vh;display:block;overflow:visible}
.jb-body{transform-box:fill-box;transform-origin:50% 100%;animation:jbbob 3s ease-in-out infinite}
.jb-doc{transition:transform .8s cubic-bezier(.3,1.5,.5,1)}
.jb-open{transform-box:fill-box;transform-origin:center;animation:jbblink 4.2s infinite}
.jb-ask .jb-face{transform:rotate(-6deg)}
.jb-think .jb-pupil{transform:translate(8px,-14px)}
.jb-yay .jb-body{animation:jbhop .55s ease-in-out 4}
.jb-talk{transform-box:fill-box;transform-origin:center;opacity:0}
.t0 .jb-talk{animation:jbt0 .24s 8 alternate}.t1 .jb-talk{animation:jbt1 .24s 8 alternate}
.jb-bubble.t0{animation:jbp0 .35s}.jb-bubble.t1{animation:jbp1 .35s}
@keyframes jbbob{50%{transform:translateY(-8px) rotate(.8deg)}}
@keyframes jbblink{0%,94%,100%{transform:scaleY(1)}97%{transform:scaleY(.1)}}
@keyframes jbhop{50%{transform:translateY(-30px) rotate(-3deg)}}
@keyframes jbt0{from{transform:scaleY(.35);opacity:1}to{opacity:1}}
@keyframes jbt1{from{transform:scaleY(.35);opacity:1}to{opacity:1}}
@keyframes jbp0{from{transform:scale(.94);opacity:.3}}
@keyframes jbp1{from{transform:scale(.94);opacity:.3}}
@media(max-width:640px){
 [data-testid="stMainBlockContainer"]{padding:3rem 1rem 1.5rem}
 .jb-bot svg{height:190px}
 [data-testid="stColumn"] [data-testid="stVerticalBlock"],[data-testid="stHorizontalBlock"]:has(.jb-bot){gap:.75rem}
 [data-testid="stMarkdownContainer"]:has(.jb-bot){margin-bottom:0}
 .st-key-nav{gap:.1rem}
 .st-key-nav button[data-testid^="stBaseButton-"]{padding:3px 6px}.st-key-nav button p{font-size:15px!important}
 .jb-bubble{margin:8px 0 0;padding:14px 18px}
 .jb-bubble:before{left:50%;top:-16px;margin:0 0 0 -13px;border-width:4px 0 0 4px}
 .st-key-newform [data-testid="stForm"],.st-key-paper,.st-key-boxlist{padding:16px}
}
@media(prefers-reduced-motion:reduce){.jb-bot *,.jb-bubble{animation:none!important;transition:none!important}}
</style>"""

EYES = {
    "open": '<g class="jb-pupil"><g class="jb-open" fill="#FFE9B8" stroke="none"><ellipse cx="-76" cy="-14" rx="27" ry="36"/><ellipse cx="76" cy="-14" rx="27" ry="36"/></g></g>',
    "smile": '<path d="M-106-8A32 32 0 0 1-46-8M46-8A32 32 0 0 1 106-8"/>',
}


def bot_svg(mood: str, word: str, lift: float, t: str) -> str:
    """로고와 같은 여행가방 캐릭터. lift(0~1)만큼 인수인계서가 가방 위로 올라와요."""
    eyes = EYES["smile" if mood in ("happy", "yay") else "open"]
    size = 70 if len(word) <= 2 else 54
    return (
        f'<div class="jb-bot"><svg class="jb-{mood} {t}" viewBox="-280 -490 640 740" role="img" aria-label="전임자봇 캐릭터" stroke-linejoin="round" stroke-linecap="round">'
        '<ellipse cx="0" cy="222" rx="220" ry="18" fill="#EBDCC2"/><g class="jb-body">'
        f'<g class="jb-doc" transform="translate(-62 {-250 * max(0.0, min(lift, 1.0)):.0f})"><g transform="rotate(-4)" stroke="#2b2b2b"><rect x="-125" y="-185" width="250" height="330" rx="26" fill="#fff" stroke-width="12"/>'
        '<text y="-120" text-anchor="middle" font-family="Jua,sans-serif" font-size="48" fill="#2b2b2b" stroke="none">인수인계서</text>'
        '<g fill="#FFD58A" stroke="none"><rect x="-92" y="-92" width="184" height="18" rx="9"/><rect x="-92" y="-58" width="130" height="18" rx="9"/></g></g></g>'
        '<g stroke="#2b2b2b" stroke-width="13" fill="none"><rect x="-82" y="-262" width="164" height="130" rx="34"/><path d="M-105 178V212M105 178V212"/>'
        '<g fill="#FFD58A"><rect x="-246" y="-62" width="48" height="110" rx="22"/><rect x="198" y="-62" width="48" height="110" rx="22"/></g>'
        '<rect x="-210" y="-170" width="420" height="348" rx="60" fill="#F6A15B"/><path d="M-138-166V174M138-166V174" stroke-width="11"/></g>'
        '<rect x="-168" y="-104" width="336" height="212" rx="62" fill="#2b2b2b"/>'
        f'<g class="jb-face" fill="none" stroke="#FFE9B8" stroke-width="15">{eyes}'
        '<path d="M-28 42A32 32 0 0 0 28 42" stroke-width="13"/><ellipse class="jb-talk" cx="0" cy="52" rx="25" ry="22" fill="#FFE9B8" stroke="none"/>'
        '<g fill="#F08A6B" stroke="none"><ellipse cx="-124" cy="38" rx="20" ry="12"/><ellipse cx="124" cy="38" rx="20" ry="12"/></g></g></g>'
        '<path d="M170-395H290A40 40 0 0 1 330-355V-305A40 40 0 0 1 290-265H222L144-219 166-265A40 40 0 0 1 130-305V-355A40 40 0 0 1 170-395Z" fill="#E8772E" stroke="#2b2b2b" stroke-width="12"/>'
        f'<text x="230" y="-307" text-anchor="middle" font-family="Jua,sans-serif" font-size="{size}" fill="#fff">{escape(word)}</text></svg></div>'
    )


def stage(text: str, mood: str = "happy", word: str = "안녕", lift: float = 1.0, packs: tuple[int, int] | None = None):
    """왼쪽에 캐릭터, 오른쪽에 말풍선을 그리고, 그 아래 내용을 넣을 자리를 돌려줘요."""
    if ss.get("_said") != text:  # 말이 바뀔 때만 입을 움직여요
        ss._said, ss._t = text, "t1" if ss.get("_t") == "t0" else "t0"
    left, right = st.columns([5, 7], gap="large", vertical_alignment="top")
    with left:
        st.markdown(bot_svg(mood, word, lift, ss._t), unsafe_allow_html=True)  # st.html 은 SVG를 지워요
    if packs:
        done, total = packs
        bar = "".join(f'<span class="{"on" if i < done else ""}"></span>' for i in range(total))
        right.html(f'<div class="jb-packs">{bar}<em>{done} / {total}</em></div>')
    long = " long" if len(text) > 130 else ""
    right.html(f'<div class="jb-bubble {ss._t}{long}" role="status">{escape(text)}</div>')
    return right


def nav() -> None:
    if "data" not in ss:
        return
    n_open = sum(1 for u in ss.data["unanswered"] if u["status"] == "open")
    items = [("home", "처음"), ("talk", "인터뷰"), ("doc", "인수인계서"), ("ask", "물어보기"),
             ("box", f"질문함 {n_open}" if n_open else "질문함")]
    with st.container(horizontal=True, key="nav"):
        for v, label in items:
            st.button(label, key=f"nav-{v}", on_click=go, args=(v,), type="primary" if ss.view == v else "secondary")


def footer() -> None:
    if llm_mod.available():
        ai = f"AI 연결됨 (남은 체험 횟수 {ai_left()} / {AI_CALL_LIMIT})" if PUBLIC else "AI 연결됨"
    else:
        ai = "AI 연결 없음: 인수인계서는 기본 방식으로, 물어보기는 비슷한 기록 찾기로 움직여요"
    where = ("공개 체험판이에요. 실제 회사 업무나 개인정보는 넣지 말고 가상 예시로 체험해 주세요. "
             "입력한 내용은 서버에 저장되지 않고, 탭을 닫으면 사라져요." if PUBLIC
             else f"{Q.PRIVACY_NOTICE} 기록은 이 PC의 data/sessions 폴더에만 저장돼요.")
    st.html(f'<p class="jb-note" style="margin-top:28px">{where}<br>{ai}</p>')


# ---------------- 처음 ----------------
def view_home() -> None:
    box = stage("안녕하세요, 전임자봇이에요!\n어떤 일로 오셨어요?", "happy", "안녕")
    with box.container(key="choices"):
        st.button("저 곧 떠나요  \n:small[질문에 답만 하면 인수인계서를 만들어 드려요]", on_click=go,
                  args=("new",), type="primary", width="stretch", key="leaver")
        st.button("새로 왔어요  \n:small[전임자 대신 궁금한 걸 답해 드려요]", on_click=go_newcomer, width="stretch", key="newcomer")
        st.button("그냥 구경할래요  \n:small[가상 예시로 완성된 인수인계서 보기]", on_click=go_demo, width="stretch", key="tour")
    names = record_names()
    if names:
        box.markdown("**이어서 볼 기록**")
        with box.container(horizontal=True, key="chips"):
            for n in names:
                st.button(n, key=f"rec-{n}", on_click=go_record, args=(n,))


def view_new() -> None:
    box = stage("만나서 반가워요!\n어떤 자리에서 떠나시는지 알려 주세요.", "idle", "반가워", 0)
    box.button("입력이 귀찮다면? 예시 업무로 연습하기", on_click=go_practice, type="primary", width="stretch")
    with box.container(key="newform"), st.form("new"):
        title = st.text_input("기록 이름", placeholder="예: 총무팀_출장비_인수인계")
        c1, c2 = st.columns(2)
        dept = c1.text_input("부서", placeholder="예: 총무팀")
        role = c2.text_input("직책", placeholder="예: 대리")
        reason = st.radio("떠나는 이유", ["부서 이동", "휴직", "퇴사", "기타"], horizontal=True)
        if st.form_submit_button("짐 싸기 시작", type="primary"):
            if title.strip():
                new_record(title.strip(), dept, role, reason)
                go("talk")
                st.rerun()
            st.error("기록 이름을 적어 주세요.")


# ---------------- ① 인터뷰 ----------------
def add_tasks_form() -> None:
    with st.form("tasks", clear_on_submit=True):
        text = st.text_area("업무를 한 줄에 하나씩 적어 주세요", placeholder="출장비 정산\n법인카드 관리")
        if st.form_submit_button("업무 담기", type="primary"):
            have = {t["name"] for t in ss.data["tasks"]}
            for line in (x.strip() for x in text.splitlines()):
                if line and line not in have:
                    have.add(line)
                    ss.data["tasks"].append(TaskInterview(line).to_dict())
            save()
            st.rerun()


def view_talk() -> None:
    data = ss.data
    names = [t["name"] for t in data["tasks"]]
    if not names:
        with stage("어떤 업무를 넘겨주실 거예요?\n하나씩 저한테 담아 주세요!", "ask", "뭘까?", 0):
            add_tasks_form()
        return

    sel = ss.get("sel")
    if sel not in names:
        sel = ss.sel = next((t["name"] for t in data["tasks"] if not t.get("done")), names[0])
    task = store.get_task(data, sel)
    iv = Interviewer(task, data["unanswered"])
    cur = iv.current()
    store.put_task(data, task)
    asked, total = iv.progress()
    n_open = sum(1 for u in data["unanswered"] if u["task"] == sel and u["status"] == "open")

    if cur is None:
        box = stage(f"짠! '{sel}' 짐 싸기 끝!\n이제 인수인계서를 만들 수 있어요.", "yay", "짠!", 1)
        with box:
            if ss.pop("just_done", False):
                st.balloons()
            st.button("인수인계서 보러 가기", on_click=go, args=("doc",), type="primary", width="stretch")
            if n_open:
                st.button(f"후임자 질문 {n_open}개에 더 답하기", on_click=ask_unanswered, args=(sel,), width="stretch")
    else:
        lead = {"follow": "", "unanswered": "후임자가 이걸 궁금해해요!\n", "closing": "마지막 질문이에요!\n"}.get(cur.kind, "")
        flash = ss.get("flash", "")
        mood, word = {"follow": ("ask", "더!"), "unanswered": ("ask", "질문")}.get(
            cur.kind, ("happy", "좋아") if flash else ("idle", "질문"))
        box = stage((flash + "\n" if flash else "") + lead + cur.q, mood, word, asked / total,
                    (min(asked, total), total))
        with box:
            topic = Q.TOPICS.get(Q.topic_of(cur.id), {}).get("name")
            st.caption(f"{sel} · {KIND_LABEL[cur.kind]} {cur.id}" + (f" · {topic}" if topic else ""))
            key = f"ans-{ss.name}-{sel}-{cur.id}"
            with st.form(f"form-{key}", clear_on_submit=True):
                ans = st.text_area("답변", height=110, label_visibility="collapsed", key=key,
                                   placeholder="편하게 말하듯이 적어 주세요. 실제 있었던 예가 있으면 좋아요.")
                with st.container(horizontal=True):
                    ok = st.form_submit_button("가방에 넣기", type="primary")
                    unk = st.form_submit_button("잘 모르겠어요")
                    skip = st.form_submit_button("넘어가기")
            if example := demo_examples().get(sel, {}).get(cur.id):
                st.button("예시 답 채워 보기", on_click=fill, args=(key, example))
            if ok and not ans.strip():
                st.info("한 줄만 적어 주세요. 모르면 넘어가도 괜찮아요!")
            elif ok or unk or skip:
                if ok:
                    follow = iv.answer(ans)
                    ss.flash = iv.empathy_for(cur) or ("오, 조금만 더 여쭤볼게요!" if follow else "쏙! 가방에 잘 넣었어요.")
                else:
                    iv.mark("unknown" if unk else "skipped")
                    ss.flash = "괜찮아요, 모를 수도 있죠!" if unk else "좋아요, 다음 거!"
                if iv.current() is None:
                    ss.just_done = True
                store.put_task(data, task)
                save()
                st.rerun()

    with box:
        st.markdown("**담당 업무**")
        with st.container(horizontal=True, key="chips"):
            for t in data["tasks"]:
                mark = " ✓" if (task.done if t["name"] == sel else t.get("done")) else ""
                st.button(t["name"] + mark, key=f"task-{t['name']}", on_click=pick_task, args=(t["name"],),
                          type="primary" if t["name"] == sel else "secondary")
        with st.expander("업무 더 담기"):
            add_tasks_form()
        with st.expander("지금까지의 질문과 답변"):
            shown = [i for i in task.items if i.status != "pending"]
            if not shown:
                st.caption("아직 답한 질문이 없어요.")
            for i in shown:
                st.markdown(f"**`{i.id}` {i.q}**  \n{STATUS_LABEL[i.status]}"
                            + (f": {i.a}" if i.status == "answered" else "") + (f" ({i.note})" if i.note and i.kind != "follow" else ""))


# ---------------- ② 인수인계서 ----------------
def view_doc() -> None:
    if not has_answers():
        box = stage("아직 가방이 비어 있어요.\n먼저 저랑 이야기해 볼까요?", "think", "텅!", 0)
        box.button("인터뷰하러 가기", on_click=go, args=("talk",), type="primary")
        return
    hand = ss.get("hand")
    box = stage("인수인계서가 완성됐어요!\n마음에 드세요?" if hand else "모은 이야기로\n인수인계서를 만들어 볼까요?",
                "yay" if hand else "happy", "짠!" if hand else "준비!", 1 if hand else .6)
    with box:
        can_ai = llm_mod.available() and ai_left() > 0
        use_ai = st.toggle("AI로 다듬기 (함정 지도·주의할 것 TOP 3 정리)", value=can_ai, disabled=not can_ai)
        if st.button("다시 만들기" if hand else "인수인계서 만들기", type="secondary" if hand else "primary"):
            with st.spinner("이야기를 차곡차곡 정리하는 중이에요…"):
                ss.hand = build_all(ss.data, get_llm() if use_ai else None)
            st.rerun()
        if hand:
            with st.container(horizontal=True):
                st.download_button("Word로 받기", to_docx(hand), file_name="인수인계서.docx", type="primary", on_click="ignore",
                                   mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
                st.download_button("마크다운으로 받기", to_markdown(hand), file_name="인수인계서.md", on_click="ignore")
                st.button("후임자가 되어 물어보기", on_click=go, args=("ask",))
    if hand:
        for name, d in hand["tasks"].items():
            if d.get("note"):
                st.warning(d["note"])
            if d.get("dropped"):
                st.info(f"'{name}': 근거가 확인되지 않은 문장 {d['dropped']}개는 넣지 않았어요.")
        with st.container(key="paper"):
            st.markdown(to_markdown(hand))


# ---------------- ③ 물어보기 ----------------
def view_ask() -> None:
    if not has_answers():
        box = stage("아직 전임자에게 들은 이야기가 없어요.\n예시 기록으로 먼저 물어볼래요?", "think", "음…", 0)
        with box.container(horizontal=True):
            st.button("예시로 물어보기", on_click=go_newcomer, type="primary")
            st.button("인터뷰하러 가기", on_click=go, args=("talk",))
        return
    r = ss.get("reply")
    if not r:
        box = stage("전임자한테 다 듣고 왔어요!\n뭐가 궁금하세요?", "happy", "척척", .75)
    else:
        mood, word = {"answer": ("happy", "답!"), "refuse": ("think", "쉿")}.get(r["status"], ("think", "음…"))
        box = stage(r["answer"], mood, word, .75)
    with box:
        if r:
            st.html(f'<div class="jb-me">{escape(r["q"])}</div>')
            if r["sources"]:
                st.caption("근거: " + " · ".join(f"{s['task']} {s['id']}" for s in r["sources"]))
                st.button("제가 찾던 답이 아니에요", on_click=not_my_answer)
        with st.form("ask", clear_on_submit=True):
            q = st.text_input("질문", placeholder="궁금한 걸 물어보세요", label_visibility="collapsed", max_chars=300)
            send = st.form_submit_button("물어보기", type="primary")
        if send and q.strip():
            with st.spinner("기억을 더듬는 중이에요…"):
                ask_bot(q.strip())
            st.rerun()
        asked = {m["q"] for m in ss.data.get("bot_log", [])}
        chips = [s for s in SUGGESTIONS if s not in asked] if any(
            t["name"] in demo_examples() for t in ss.data["tasks"]) else []
        if chips:
            picked = None
            with st.container(horizontal=True, key="chips"):
                for s in chips[:3]:
                    if st.button(s, key=f"sug-{s}"):
                        picked = s
            if picked:
                with st.spinner("기억을 더듬는 중이에요…"):
                    ask_bot(picked)
                st.rerun()
        log = ss.data.get("bot_log", [])
        if log:
            with st.expander(f"지난 대화 {len(log)}개"):
                for m in reversed(log):
                    st.html(f'<div class="jb-me">{escape(m["q"])}</div>')
                    st.markdown(m["answer"])
                    if m.get("sources"):
                        st.caption("근거: " + " · ".join(f"{s['task']} {s['id']}" for s in m["sources"]))


# ---------------- ④ 질문함 ----------------
def view_box() -> None:
    data = ss.data
    if not data["unanswered"]:
        box = stage("질문함이 비어 있어요!\n못 들은 질문이 생기면 여기에 모아 둘게요.", "happy", "텅!", .4)
        box.button("물어보러 가기", on_click=go, args=("ask",), type="primary")
        return
    names = [t["name"] for t in data["tasks"]]
    waiting = {n: sum(1 for u in data["unanswered"] if u["status"] == "open" and u["task"] == n) for n in names}
    n_open = sum(1 for u in data["unanswered"] if u["status"] == "open")
    box = stage(f"아직 답을 못 들은 질문이 {n_open}개 있어요.\n전임자에게 물어볼까요?" if n_open
                else "모은 질문을 전임자에게 다 물어봤어요!", "ask" if n_open else "yay", "질문" if n_open else "끝!", .4)
    with box:
        for n in names:
            if waiting[n]:
                st.button(f"전임자가 되어 '{n}' 질문에 답하기", key=f"go-{n}", on_click=ask_unanswered, args=(n,),
                          type="primary", width="stretch")
        label = {"open": "기다리는 중", "asked": "물었지만 모름", "answered": "답변 완료"}
        options = names + ["미분류"]
        with st.container(key="boxlist"):
            for u in data["unanswered"]:
                st.markdown(f"**{u['id']}** {u['q']}  \n{label[u['status']]} · {u['task']}")
                if u["status"] == "open":
                    new = st.selectbox("업무 바꾸기", options, key=f"u-{ss.name}-{u['id']}",
                                       index=options.index(u["task"]) if u["task"] in options else len(options) - 1)
                    if new != u["task"]:
                        u["task"] = new
                        save()
                        st.rerun()
            st.caption("한 번에 최대 3개씩 물어봐요. '미분류'는 업무를 골라 주세요.")


# ---------------- 시작 ----------------
st.html(CSS)
if "data" not in ss and ss.view not in ("home", "new"):
    ss.view = "home"
nav()
{"home": view_home, "new": view_new, "talk": view_talk, "doc": view_doc, "ask": view_ask, "box": view_box}[ss.view]()
footer()
