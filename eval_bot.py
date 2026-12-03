"""전임자봇 정확도 측정 (가상 데이터의 후임자 테스트 질문 15개).

실행:
  python eval_bot.py          # AI 없이 (비슷한 기록 찾기)
  python eval_bot.py --ai     # AI 사용 (API 키 필요)

채점 기준 (산출물/전임자봇/03_가상데이터_예시.md)
  answer : 근거 질문 ID 중 하나 이상을 맞게 제시
  unknown: '기록 없음'으로 답함
  refuse : 답하지 않음
"""
import json
import sys

from src.jeonim import store
from src.jeonim.bot import ask
from src.jeonim.interview import TaskInterview


def main():
    use_ai = "--ai" in sys.argv
    llm = None
    if use_ai:
        from src.jeonim.llm import get_llm
        llm = get_llm()
    demo = json.load(open("data/demo_interview.json", encoding="utf-8"))
    tasks = [TaskInterview.from_dict(t) for t in store.from_demo()["tasks"]]
    ok = 0
    rows = []
    for i, t in enumerate(demo["test_questions"], 1):
        r = ask(t["q"], tasks, llm)
        got_ids = {s["id"].replace("-f", "") for s in r.sources}
        if t["expect"] == "answer":
            hit = r.status == "answer" and bool(got_ids & set(t["source"]))
        else:
            hit = r.status == t["expect"]
        ok += hit
        rows.append(f"{'✅' if hit else '❌'} {i:2}. [{t['expect']:7} → {r.status:7}] {t['q']}"
                    + (f"  (근거 {', '.join(sorted(got_ids))})" if got_ids else ""))
    print("\n".join(rows))
    print(f"\n모드: {'AI' if use_ai else 'AI 없이'}  정확도: {ok}/{len(rows)} ({ok / len(rows):.0%})")


if __name__ == "__main__":
    main()
