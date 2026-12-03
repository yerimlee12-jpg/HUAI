"""개인정보 감지·가림."""
from __future__ import annotations

import re

SURNAMES = "김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민진나지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용예봉경"
TITLES = "씨|님|대리|과장|차장|부장|주임|팀장|사원|선배|주무관|사무관|서기관|실장|처장|국장"

# '김하늘 대리', '박 과장님', '이수진씨' 같은 '이름 + 호칭' 패턴
NAME_RE = re.compile(rf"(?<![가-힣])([{SURNAMES}][가-힣]{{1,2}})\s?(?={TITLES})")

PII_PATTERNS = [
    (re.compile(r"\d{6}\s*-\s*[1-4]\d{6}"), "[주민번호]"),
    (re.compile(r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}"), "[휴대전화]"),
    (re.compile(r"0\d{1,2}-\d{3,4}-\d{4}"), "[전화번호]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[이메일]"),
    (re.compile(r"\d{3,6}-\d{2,6}-\d{2,8}"), "[계좌번호]"),
]

# 전임자봇에 이런 걸 물으면 답하지 않아요
SENSITIVE_ASK_RE = re.compile(r"비밀번호|패스워드|password|휴대폰|핸드폰|전화번호|연락처|주민|계좌|개인\s?번호|집\s?주소")


def has_name(text: str) -> bool:
    return bool(NAME_RE.search(text))


def mask(text: str) -> str:
    for pat, repl in PII_PATTERNS:
        text = pat.sub(repl, text)
    return NAME_RE.sub("[이름] ", text).replace("[이름]  ", "[이름] ")


def is_sensitive_question(text: str) -> bool:
    return bool(SENSITIVE_ASK_RE.search(text))
