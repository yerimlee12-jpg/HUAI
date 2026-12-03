"""인수인계 기록 저장 (사람별 JSON 파일, 내 PC에만 저장).

data/sessions/<이름>.json
{
  "meta": {"title", "dept", "role", "reason", "created"},
  "tasks": [TaskInterview.to_dict(), ...],
  "unanswered": [{"id": "U-1", "task": "출장비 정산", "q": "...", "status": "open|asked|answered"}],
  "bot_log": [{"q", "status", "answer", "sources"}]
}
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from .interview import Item, TaskInterview

SESSIONS = Path("data/sessions")


def safe_name(name: str) -> str:
    return re.sub(r"[^\w가-힣-]+", "_", name).strip("_") or "기록"


def new_session(title: str, dept: str = "", role: str = "", reason: str = "") -> dict:
    return {"meta": {"title": title, "dept": dept, "role": role, "reason": reason,
                     "created": date.today().isoformat()},
            "tasks": [], "unanswered": [], "bot_log": []}


def list_sessions(folder: Path = SESSIONS) -> list[str]:
    return sorted(p.stem for p in folder.glob("*.json")) if folder.exists() else []


def load(name: str, folder: Path = SESSIONS) -> dict:
    return json.loads((folder / f"{safe_name(name)}.json").read_text(encoding="utf-8"))


def save(name: str, data: dict, folder: Path = SESSIONS) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{safe_name(name)}.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def get_task(data: dict, name: str) -> TaskInterview:
    for t in data["tasks"]:
        if t["name"] == name:
            return TaskInterview.from_dict(t)
    return TaskInterview(name)


def put_task(data: dict, task: TaskInterview) -> None:
    for i, t in enumerate(data["tasks"]):
        if t["name"] == task.name:
            data["tasks"][i] = task.to_dict()
            return
    data["tasks"].append(task.to_dict())


def add_unanswered(data: dict, task: str, question: str) -> dict:
    for u in data["unanswered"]:
        if u["q"].strip() == question.strip() and u["status"] == "open":
            return u
    n = len(data["unanswered"]) + 1
    u = {"id": f"U-{n}", "task": task, "q": question.strip(), "status": "open"}
    data["unanswered"].append(u)
    return u


def sync_unanswered(data: dict) -> None:
    """인터뷰에서 답한 미답변 질문은 상태를 바꿔요."""
    by_id = {u["id"]: u for u in data["unanswered"]}
    for t in data["tasks"]:
        for i in t["items"]:
            if i["kind"] == "unanswered" and i["id"] in by_id and i["status"] != "pending":
                by_id[i["id"]]["status"] = "answered" if i["status"] == "answered" else "asked"


def from_demo(path: str | Path = "data/demo_interview.json") -> dict:
    """가상 예시 데이터(03_가상데이터_예시)를 기록 형식으로 바꿔요."""
    demo = json.loads(Path(path).read_text(encoding="utf-8"))
    m = demo["meta"]
    data = new_session(f"[예시] {m['org']} {m['dept']}", m["dept"], m["role"], m["reason"])
    for t in demo["tasks"]:
        items = []
        for x in t["qa"]:
            status = {"모름": "unknown", "건너뛰기": "skipped"}.get(x["a"], "answered")
            kind = "closing" if x["id"] == "E-1" else "base"
            items.append(Item(x["id"], x["q"], kind, x["a"], status))
            if "follow_up" in x:
                f = x["follow_up"]
                items.append(Item(f"{x['id']}-f", f["q"], "follow", f["a"], "answered", parent=x["id"]))
        data["tasks"].append(TaskInterview(t["name"], items, done=True).to_dict())
    return data
