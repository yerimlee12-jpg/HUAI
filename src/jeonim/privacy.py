"""전임자봇 개인정보·인증정보 감지 및 마스킹 유틸리티.

주의: 정규표현식만으로 모든 개인정보를 완벽하게 찾을 수는 없습니다.
이 모듈은 저장 전 1차 필터이며, 실제 서비스에서는 접근권한·암호화·보존기간 관리가
함께 적용되어야 합니다.
"""
from __future__ import annotations

import re

# 한국 성씨와 '이름 + 직위/호칭' 형태를 탐지합니다.
SURNAMES = (
    "김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민"
    "진나지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어"
    "은편용예봉"
)
TITLES = (
    "씨|님|대리|과장|차장|부장|주임|팀장|사원|선배|주무관|사무관|서기관|실장|처장|국장"
    "|본부장|센터장|원장|교수|책임|선임|수석"
)
NAME_RE = re.compile(
    rf"(?<![가-힣])([{SURNAMES}][가-힣]{{1,2}})\s*(?=(?:{TITLES})(?:님|씨)?(?:께서|께|은|는|이|가|을|를|에게|한테)?(?:\b|[가-힣]|$))"
)

# 숫자형 식별정보. 날짜(예: 2026-12-07)를 계좌번호로 오인하지 않도록
# 계좌번호는 아래의 '계좌/통장' 라벨이 있는 경우에만 별도로 마스킹합니다.
PII_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?<!\d)\d{6}\s*-\s*[1-4]\d{6}(?!\d)"), "[주민번호]"),
    (re.compile(r"(?<!\d)01[016789][\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)"), "[휴대전화]"),
    (re.compile(r"(?<!\d)0\d{1,2}[\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)"), "[전화번호]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[이메일]"),
    (re.compile(r"(?<!\w)(?:\d[ -]?){13,19}(?!\w)"), "[카드번호]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "[인증키]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[인증키]"),
    (re.compile(r"\bAKIA[A-Z0-9]{16}\b"), "[인증키]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}"), "Bearer [인증토큰]"),
]

# 라벨이 명시된 계좌번호만 숫자 부분을 가립니다.
SECRET_ASSIGN_RE = re.compile(
    r"(?i)(?P<label>비밀번호|패스워드|password|api[_ -]?key|인증키|access[_ -]?token|secret[_ -]?key)"
    r"\s*[:：=]\s*(?P<value>[^\s,;]+)"
)

ACCOUNT_RE = re.compile(
    r"(?P<label>계좌(?:번호)?|통장번호)\s*[:：]?\s*"
    r"(?P<number>\d{2,6}(?:[- ]\d{2,6}){1,3}|\d{8,16})"
)

# 주소는 자유 형식이어서 임의의 숫자·지명을 폭넓게 마스킹하면 정상 업무 내용이
# 손상될 수 있습니다. '주소:'처럼 라벨이 있는 경우에만 해당 값 일부를 가립니다.
ADDRESS_RE = re.compile(
    r"(?P<label>주소|거주지)\s*[:：]\s*(?P<value>[^\n,;]{4,})"
)

# 전임자봇에 개인정보 또는 인증정보를 직접 요구하는 질문은 답변하지 않습니다.
SENSITIVE_ASK_RE = re.compile(
    r"비밀번호|패스워드|password|로그인\s?(정보|아이디|계정)|인증\s?(번호|코드|키)|"
    r"접근\s?(키|토큰|권한)|api\s?key|secret\s?key|access\s?token|"
    r"휴대폰|핸드폰|휴대전화|전화번호|연락처|주민\s?번호|주민등록번호|"
    r"계좌\s?번호|통장\s?번호|카드\s?번호|집\s?주소|거주지|개인\s?주소",
    re.IGNORECASE,
)


def has_name(text: str) -> bool:
    """이름 뒤에 직위·호칭이 붙은 개인정보 패턴이 있는지 확인합니다."""
    if not isinstance(text, str) or not text:
        return False
    return bool(NAME_RE.search(text))


def has_pii(text: str) -> bool:
    """현재 모듈이 탐지하는 개인정보·인증정보 패턴이 있는지 확인합니다."""
    if not isinstance(text, str) or not text:
        return False
    if has_name(text) or ACCOUNT_RE.search(text) or ADDRESS_RE.search(text) or SECRET_ASSIGN_RE.search(text):
        return True
    return any(pattern.search(text) for pattern, _ in PII_PATTERNS)


def _mask_labeled_value(match: re.Match[str], replacement: str) -> str:
    """라벨은 남기고 라벨 뒤의 값만 마스킹합니다."""
    label = match.group("label")
    return f"{label}: {replacement}"


def mask(text: str) -> str:
    """문자열에 포함된 주요 개인정보·인증정보를 마스킹합니다.

    기존 호출부와 호환되도록 함수명과 문자열 반환 형식을 유지합니다.
    None 등 문자열이 아닌 값은 빈 문자열 또는 문자열로 안전하게 변환합니다.
    """
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)

    # 먼저 명시적 라벨이 있는 계좌번호·주소를 처리합니다.
    text = ACCOUNT_RE.sub(lambda m: _mask_labeled_value(m, "[계좌번호]"), text)
    text = SECRET_ASSIGN_RE.sub(lambda m: _mask_labeled_value(m, "[인증정보]"), text)
    text = ADDRESS_RE.sub(lambda m: _mask_labeled_value(m, "[주소]"), text)

    # 일반적인 숫자형 개인정보 및 인증키를 처리합니다.
    for pattern, replacement in PII_PATTERNS:
        text = pattern.sub(replacement, text)

    # 이름은 직위/호칭을 남기고 이름 부분만 치환합니다.
    text = NAME_RE.sub("[이름] ", text)

    # 마스킹 과정에서 생길 수 있는 중복 공백만 정리합니다.
    text = re.sub(r"[ \t]{2,}", " ", text)
    return text.strip()


def is_sensitive_question(text: str) -> bool:
    """비밀번호·연락처·개인식별정보 등 민감정보를 요구하는 질문인지 확인합니다."""
    if not isinstance(text, str) or not text:
        return False
    return bool(SENSITIVE_ASK_RE.search(text))
