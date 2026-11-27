"""상담 녹취 분석: 개인정보 가리기, 상담 유형, 품질(QA) 체크, 위험 신호, 요약."""
import re

from .callbot import FaqIndex

PII_PATTERNS = [
    ("카드번호", re.compile(r"\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b")),
    ("주민번호", re.compile(r"\b\d{6}[- ]?[1-4]\d{6}\b")),
    ("전화번호", re.compile(r"\b01[016789][- ]?\d{3,4}[- ]?\d{4}\b")),
    # 생년월일 6자리(YYMMDD). 카드번호·전화번호를 먼저 가린 뒤라 남은 6자리 날짜만 잡혀요.
    ("생년월일", re.compile(r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d)")),
]

# 상담사가 지켜야 할 기본 응대 항목 (금융권 콜센터에서 흔히 보는 체크리스트를 단순화)
QA_CHECKS = [
    ("첫인사", re.compile(r"(안녕하세요|감사합니다).{0,20}(입니다|상담)")),
    ("본인 확인", re.compile(r"본인\s*확인|성함|생년월일|본인\s*인증")),
    ("요청 재확인", re.compile(r"(말씀|문의)하신.{0,15}(맞으|말씀이)|확인해\s*드리")),
    ("추가 문의 확인", re.compile(r"(더|다른|추가).{0,6}(궁금|문의|도와)")),
    ("끝인사", re.compile(r"감사합니다|좋은 하루|이용해 주셔서|안녕히")),
]

ALERTS = {
    "해지 위험": ("해지", "탈퇴", "그만 쓸", "다른 카드"),
    "민원 위험": ("민원", "금감원", "금융감독원", "불만", "화가", "어이가 없", "책임자"),
    "보안 사고": ("도용", "모르는 결제", "쓴 적 없는", "부정 사용", "사기", "해킹", "분실", "도난"),
}

SUMMARY_PROMPT = (
    "너는 콜센터 상담 내용을 정리하는 비서야. 받아쓰기라 오타가 있을 수 있어. "
    "원문에 없는 내용은 지어내지 말고, 한국어로 아래 형식만 출력해.\n"
    "고객 문의: (한 문장)\n처리 결과: (한 문장)\n후속 조치: (없으면 '없음')"
)


def mask_pii(text: str) -> tuple[str, list[str]]:
    found = []
    for name, pat in PII_PATTERNS:
        text, n = pat.subn(f"[{name}]", text)
        found += [name] * n
    return text, found


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.?!요다])\s+", text.strip())
    return [p for p in parts if p]


def extractive_summary(sentences: list[str]) -> str:
    if len(sentences) <= 3:
        return " ".join(sentences)
    return " ".join(sentences[:2] + ["…", sentences[-1]])


def analyze(transcript: str, faq: FaqIndex, llm=None) -> dict:
    masked, pii = mask_pii(transcript)
    sentences = split_sentences(masked)

    top, score = faq.search(masked, k=1)[0]
    category = top["category"] if score >= 0.1 else "기타"

    closing = " ".join(sentences[-2:])  # 끝인사는 마지막 두 문장에서 찾아요
    qa = [{"item": name, "passed": bool(pat.search(masked if name != "끝인사" else closing))}
          for name, pat in QA_CHECKS]
    alerts = [{"type": t, "words": [w for w in words if w in masked]}
              for t, words in ALERTS.items() if any(w in masked for w in words)]

    summary, method = None, "추출 요약 (LLM 미연결)"
    if llm:
        try:
            summary, method = llm.chat(SUMMARY_PROMPT, masked, max_tokens=300), f"LLM ({llm.model_id})"
        except Exception as e:
            from .callbot import describe_error
            method = f"추출 요약 (LLM 오류: {describe_error(e)})"
    if summary is None:
        summary = extractive_summary(sentences)

    passed = sum(q["passed"] for q in qa)
    return {
        "transcript_masked": masked,
        "pii_masked": pii,
        "category": category,
        "qa": qa,
        "qa_score": f"{passed}/{len(qa)}",
        "alerts": alerts,
        "summary": summary,
        "summary_method": method,
    }
