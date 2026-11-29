"""상담 녹취 분석: 개인정보 가리기, 상담 유형, 품질(QA) 체크, 위험 신호, 요약."""
import json
import re

from . import config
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

QA_ITEMS = [name for name, _ in QA_CHECKS]

# LLM 판정: 정규식은 "본인 확인은 생략할게요"도 통과시키고, "다른 건 필요하신 거 없으세요?"는 놓쳐요.
QA_JUDGE_PROMPT = (
    "너는 콜센터 상담 품질(QA) 평가자야. 받아쓰기라 오타가 있고 화자 구분이 없어. "
    "상담사가 아래 항목을 실제로 했는지 판정해. 고객이 한 말이나, 하지 않겠다고 한 말은 통과가 아니야.\n"
    "- 첫인사: 상담을 시작하며 회사나 상담사를 밝히고 인사함\n"
    "- 본인 확인: 성함, 생년월일, 인증번호 등으로 고객 본인임을 확인함\n"
    "- 요청 재확인: 고객이 원하는 내용을 상담사가 다시 말해 맞는지 확인함\n"
    "- 추가 문의 확인: 끝나기 전에 더 필요한 게 있는지 고객에게 물어봄\n"
    "- 끝인사: 상담을 마치며 감사나 작별 인사를 함\n"
    "JSON 하나만 출력해. 형식: "
    '{"첫인사": {"passed": true, "reason": "짧은 근거"}, "본인 확인": {...}, '
    '"요청 재확인": {...}, "추가 문의 확인": {...}, "끝인사": {...}}'
)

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


def regex_qa(masked: str) -> list[dict]:
    sentences = split_sentences(masked)
    closing = " ".join(sentences[-2:])  # 끝인사는 마지막 두 문장에서 찾아요
    return [{"item": name, "passed": bool(pat.search(masked if name != "끝인사" else closing))}
            for name, pat in QA_CHECKS]


def parse_judgement(text: str) -> list[dict]:
    """LLM 답에서 JSON을 꺼내 항목별 결과로. 항목이 빠지거나 형식이 틀리면 ValueError."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("LLM 답에 JSON이 없어요")
    data = json.loads(m.group())
    out = []
    for name in QA_ITEMS:
        v = data.get(name)
        if not isinstance(v, dict) or not isinstance(v.get("passed"), bool):
            raise ValueError(f"'{name}' 판정이 없어요")
        out.append({"item": name, "passed": v["passed"], "reason": str(v.get("reason", ""))[:80]})
    return out


def llm_qa(masked: str, llm) -> list[dict]:
    return parse_judgement(llm.chat(QA_JUDGE_PROMPT, masked, max_tokens=400))


def analyze(transcript: str, faq: FaqIndex, llm=None, qa_mode: str | None = None) -> dict:
    masked, pii = mask_pii(transcript)
    sentences = split_sentences(masked)

    top, score = faq.search(masked, k=1)[0]
    category = top["category"] if score >= 0.1 else "기타"

    qa, qa_method = regex_qa(masked), "정규식"
    if (qa_mode or config.QA_MODE) == "llm" and llm:
        try:  # 개인정보를 가린 뒤에만 LLM으로 보내요
            qa, qa_method = llm_qa(masked, llm), f"LLM ({llm.model_id})"
        except Exception as e:
            from .callbot import describe_error
            qa_method = f"정규식 (LLM 판정 실패: {describe_error(e)})"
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
        "qa_method": qa_method,
        "alerts": alerts,
        "summary": summary,
        "summary_method": method,
    }
