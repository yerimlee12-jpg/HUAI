"""전임자봇 — Streamlit 앱

실행:  streamlit run app.py
"""
from __future__ import annotations

import os

import streamlit as st

from src.jeonim import llm as llm_mod
from src.jeonim import questions as Q
from src.jeonim import store
from src.jeonim.bot import ask, guess_task
from src.jeonim.export import to_docx, to_markdown
from src.jeonim.handover import SECTIONS, build_all
from src.jeonim.interview import Interviewer, TaskInterview

st.set_page_config(page_title="전임자봇", page_icon="🧳", layout="wide")

# .streamlit/secrets.toml 의 키를 환경 변수로
try:
    for k in ("LLM_PROVIDER", "LLM_MODEL", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OLLAMA_URL",
              "PUBLIC_DEMO", "AI_CALL_LIMIT"):
        if k in st.secrets and not os.environ.get(k):
            os.environ[k] = str(st.secrets[k])
except Exception:
    pass

# 공개 체험 모드 (링크로 배포할 때 켜요)
# - 기록을 서버 디스크에 저장하지 않고, 방문자 각자의 브라우저 탭(session_state)에만 둬요.
#   → 다른 방문자의 인터뷰 기록이 보이지 않아요.
# - 방문자 한 명당 AI 호출 횟수를 제한해요. (API 비용 보호, 넘으면 AI 없이 동작)
PUBLIC = os.environ.get("PUBLIC_DEMO", "").lower() in ("1", "true", "yes")
AI_CALL_LIMIT = int(os.environ.get("AI_CALL_LIMIT", "20"))

KIND_LABEL = {"base": "기본 질문", "follow": "꼬리 질문", "unanswered": "후임자가 궁금해한 질문", "closing": "마무리 질문"}
STATUS_LABEL = {"answered": "✅ 답변", "unknown": "❔ 모름", "skipped": "⏭ 건너뛰기",
                "limit": "⏭ 질문 수 제한", "auto_skip": "↪ 앞에서 다룸", "pending": "· 대기"}


def save():
    store.sync_unanswered(st.session_state.data)
    if PUBLIC:  # 공개 모드: 서버 디스크 대신 이 브라우저 탭 안에만 보관
        st.session_state.setdefault("mine", {})[st.session_state.name] = st.session_state.data
    else:
        store.save(st.session_state.name, st.session_state.data)


def ai_left() -> int:
    return max(AI_CALL_LIMIT - st.session_state.get("ai_calls", 0), 0) if PUBLIC else 10**9


def get_llm():
    if not llm_mod.available() or ai_left() <= 0:
        return None
    call = llm_mod.get_llm()

    def counted(prompt: str) -> str:
        st.session_state.ai_calls = st.session_state.get("ai_calls", 0) + 1
        return call(prompt)

    return counted


# ---------------- 사이드바: 기록 선택 ----------------
with st.sidebar:
    st.header("🧳 전임자봇")
    st.caption("떠나는 사람의 머릿속을 남기는 AI")
    st.divider()

    # 공개 모드: 내 탭에서 만든 기록 하나만 보여요 (다른 방문자 기록 목록 숨김)
    sessions = list(st.session_state.get("mine", {})) if PUBLIC else store.list_sessions()
    # 새 기록을 만들거나 예시를 불러온 직후에는 선택 상자를 그 기록으로 옮겨요
    if goto := st.session_state.pop("_goto", None):
        st.session_state.session_choice = goto
    choice = st.selectbox("인수인계 기록", ["(새로 만들기)"] + sessions, key="session_choice")
    if choice == "(새로 만들기)":
        for k in ("data", "name", "hand"):
            st.session_state.pop(k, None)
        with st.form("new"):
            title = st.text_input("기록 이름", placeholder="예: 총무팀_출장비_인수인계")
            dept = st.text_input("부서", placeholder="예: 총무팀")
            role = st.text_input("직책", placeholder="예: 대리")
            reason = st.selectbox("인계 사유", ["부서 이동", "휴직", "퇴사", "기타"])
            if st.form_submit_button("만들기", type="primary") and title.strip():
                st.session_state.name = store.safe_name(title)
                st.session_state.data = store.new_session(title, dept, role, reason)
                save()
                st.session_state._goto = st.session_state.name
                st.rerun()
        if st.button("🧪 가상 예시 불러오기", help="가상공사 총무팀 대리의 인터뷰 기록 (실제 데이터 아님)"):
            st.session_state.name = "예시_가상공사_총무팀"
            st.session_state.data = store.from_demo()
            save()
            st.session_state._goto = st.session_state.name
            st.rerun()
    elif choice != st.session_state.get("name"):
        st.session_state.name = choice
        st.session_state.data = st.session_state.mine[choice] if PUBLIC else store.load(choice)
        st.session_state.pop("hand", None)
        st.rerun()

    st.divider()
    st.write("AI:", "✅ 연결됨" if llm_mod.available() else "⛔ 키 없음")
    if PUBLIC and llm_mod.available():
        st.caption(f"체험용 AI 사용 가능 횟수: {ai_left()} / {AI_CALL_LIMIT}")
    st.caption("AI가 없어도 인터뷰는 할 수 있어요. 인수인계서는 기본 방식으로, 전임자봇은 비슷한 기록 찾기로 동작해요.")

if PUBLIC:
    st.warning("🧪 공개 체험판이에요. 실제 회사 업무나 개인정보는 넣지 말고 **가상 예시**로 체험해 주세요. "
               "입력한 내용은 서버에 저장되지 않고, 브라우저 탭을 닫으면 사라져요.")
else:
    st.warning(f"🔒 {Q.PRIVACY_NOTICE}  기록은 이 PC의 `data/sessions` 폴더에만 저장돼요.")

if "data" not in st.session_state:
    st.title("🧳 전임자봇")
    st.markdown(
        "인수인계서에는 '무엇을 하는지'만 남고, '**왜 이렇게 하는지**', '**어디서 사고가 났었는지**', "
        "'**누구에게 물어야 하는지**'는 빠지기 쉬워요.\n\n"
        "전임자봇은 떠나는 사람을 **AI가 인터뷰**해서 이런 경험을 끌어내고, 인수인계서로 정리한 뒤, "
        "후임자의 질문에 **전임자 대신** 답해요.\n\n"
        "👈 왼쪽에서 새 기록을 만들거나 **가상 예시**를 불러와 보세요."
    )
    st.stop()

data = st.session_state.data
tab_iv, tab_doc, tab_bot, tab_u = st.tabs(["① 인터뷰", "② 인수인계서", "③ 전임자봇", "④ 미답변 질문함"])

# ---------------- ① 인터뷰 ----------------
with tab_iv:
    st.subheader(f"📝 {data['meta']['title']}")
    with st.expander("담당 업무 추가", expanded=not data["tasks"]):
        new_tasks = st.text_area("업무를 한 줄에 하나씩 적어 주세요", placeholder="출장비 정산\n법인카드 관리")
        if st.button("업무 추가"):
            have = {t["name"] for t in data["tasks"]}
            for line in new_tasks.splitlines():
                if line.strip() and line.strip() not in have:
                    data["tasks"].append(TaskInterview(line.strip()).to_dict())
            save()
            st.rerun()

    if data["tasks"]:
        names = [t["name"] for t in data["tasks"]]
        done_mark = {t["name"]: ("✅ " if t.get("done") else "") for t in data["tasks"]}
        sel = st.radio("인터뷰할 업무", names, horizontal=True, format_func=lambda n: done_mark[n] + n)
        task = store.get_task(data, sel)
        iv = Interviewer(task, data["unanswered"])

        asked, total = iv.progress()
        st.progress(min(asked / total, 1.0),
                    text=f"질문 {asked}개 완료" if task.done else f"질문 {asked} / {total}")

        if msg := st.session_state.pop("flash", None):
            st.success(msg)

        cur = iv.current()
        store.put_task(data, task)
        if cur is None:
            st.success(f"'{sel}' 인터뷰를 마쳤어요. ② 인수인계서 탭에서 결과를 확인하세요.")
            n_open = sum(1 for u in data["unanswered"] if u["task"] == sel and u["status"] == "open")
            if n_open and st.button(f"후임자 미답변 질문 {n_open}개로 추가 인터뷰 하기"):
                iv.reopen_for_unanswered(data["unanswered"])
                store.put_task(data, task)
                save()
                st.rerun()
        else:
            with st.container(border=True):
                st.caption(f"`{cur.id}` · {KIND_LABEL[cur.kind]}"
                           + (f" · {Q.TOPICS[Q.topic_of(cur.id)]['name']}" if Q.topic_of(cur.id) in Q.TOPICS else ""))
                st.markdown(f"### {cur.q}")
                with st.form(f"ans-{sel}-{cur.id}", clear_on_submit=True):
                    ans = st.text_area("답변", height=110, label_visibility="collapsed",
                                       placeholder="편하게 말하듯이 적어 주세요. 실제 있었던 예가 있으면 좋아요.")
                    c1, c2, c3 = st.columns([2, 1, 1])
                    ok = c1.form_submit_button("답변 저장", type="primary", use_container_width=True)
                    unk = c2.form_submit_button("모름", use_container_width=True)
                    skip = c3.form_submit_button("건너뛰기", use_container_width=True)
                if ok and ans.strip():
                    answered_item = cur
                    fu = iv.answer(ans)
                    if emp := iv.empathy_for(answered_item):
                        st.session_state.flash = emp
                    elif fu:
                        st.session_state.flash = "조금만 더 여쭤볼게요."
                elif unk:
                    iv.mark("unknown")
                elif skip:
                    iv.mark("skipped")
                if ok or unk or skip:
                    store.put_task(data, task)
                    save()
                    st.rerun()

        with st.expander("이 업무의 질문과 답변 전체 보기"):
            for i in task.items:
                if i.status == "pending":
                    continue
                st.markdown(f"**`{i.id}` {i.q}**  \n{STATUS_LABEL[i.status]}"
                            + (f" — {i.a}" if i.status == "answered" else "")
                            + (f"  \n<small>{i.note}</small>" if i.note else ""), unsafe_allow_html=True)

# ---------------- ② 인수인계서 ----------------
with tab_doc:
    if not any(store.get_task(data, t["name"]).items for t in data["tasks"]):
        st.info("먼저 ① 인터뷰를 진행해 주세요.")
    else:
        use_ai = st.toggle("AI로 다듬기 (함정 지도·주의할 것 TOP 3 정리)", value=llm_mod.available(),
                           disabled=not llm_mod.available())
        if st.button("인수인계서 만들기", type="primary"):
            with st.spinner("인터뷰 기록을 정리하는 중이에요…"):
                st.session_state.hand = build_all(data, get_llm() if use_ai else None)
        hand = st.session_state.get("hand")
        if hand:
            for name, d in hand["tasks"].items():
                if d.get("note"):
                    st.warning(d["note"])
                if d.get("dropped"):
                    st.info(f"'{name}': 근거가 확인되지 않은 문장 {d['dropped']}개는 넣지 않았어요.")
            c1, c2 = st.columns(2)
            c1.download_button("📥 Word로 내려받기", to_docx(hand), file_name="인수인계서.docx",
                               mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                               use_container_width=True)
            c2.download_button("📥 마크다운으로 내려받기", to_markdown(hand), file_name="인수인계서.md",
                               use_container_width=True)
            with st.container(border=True):
                st.markdown(to_markdown(hand))

# ---------------- ③ 전임자봇 ----------------
with tab_bot:
    st.caption("후임자 화면이에요. 전임자 대신 인터뷰 기록을 근거로 답해요. 기록에 없으면 지어내지 않고 미답변 질문함에 넣어요.")
    tasks = [store.get_task(data, t["name"]) for t in data["tasks"]]
    for m in data.get("bot_log", []):
        with st.chat_message("user"):
            st.write(m["q"])
        with st.chat_message("assistant", avatar="🧳"):
            st.write(m["answer"])
            if m.get("sources"):
                st.caption("근거: " + " · ".join(f"{s['task']} {s['id']}" for s in m["sources"]))
    q = st.chat_input("예: 12월에는 출장비 신청 마감이 언제예요?")
    if q:
        with st.spinner("기록을 찾는 중이에요…"):
            r = ask(q, tasks, get_llm())
        if r.status == "unknown":
            target = r.task or guess_task(q, tasks) or (tasks[0].name if len(tasks) == 1 else "미분류")
            u = store.add_unanswered(data, target, q)
            r.answer += f" (미답변 질문 {u['id']}, 업무: {target})"
        data.setdefault("bot_log", []).append({"q": q, "status": r.status, "answer": r.answer, "sources": r.sources})
        save()
        st.rerun()

# ---------------- ④ 미답변 질문함 ----------------
with tab_u:
    st.caption("후임자가 물었지만 기록에 없던 질문이에요. 다음 인터뷰 때 전임자에게 최대 3개씩 물어봐요.")
    if not data["unanswered"]:
        st.info("아직 미답변 질문이 없어요.")
    else:
        label = {"open": "⏳ 대기", "asked": "❔ 물었지만 모름", "answered": "✅ 답변 완료"}
        names = [t["name"] for t in data["tasks"]] + ["미분류"]
        for u in data["unanswered"]:
            c1, c2, c3 = st.columns([1, 5, 2])
            c1.write(f"`{u['id']}`")
            c2.write(f"{u['q']}  \n{label[u['status']]}")
            if u["status"] == "open":
                new = c3.selectbox("업무", names, index=names.index(u["task"]) if u["task"] in names else len(names) - 1,
                                   key=f"u-{u['id']}", label_visibility="collapsed")
                if new != u["task"]:
                    u["task"] = new
                    save()
                    st.rerun()
            else:
                c3.write(u["task"])
