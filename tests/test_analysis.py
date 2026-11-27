from app.analysis import analyze, mask_pii

SAMPLE = (
    "안녕하세요 모아카드 상담원 김하늘입니다. 해외에서 모르는 결제가 두 건 찍혔어요. "
    "본인 확인을 위해 성함과 생년월일 말씀 부탁드립니다. 말씀하신 결제 두 건 확인해 드리겠습니다. "
    "카드번호 1234-5678-9012-3456 이고 연락처는 010-1234-5678 입니다. "
    "이런 일 또 생기면 해지할 거예요. 더 궁금하신 점 있으실까요? 이용해 주셔서 감사합니다."
)


def test_mask_pii():
    masked, found = mask_pii("카드 1234 5678 9012 3456, 폰 01012345678, 주민 900101-1234567")
    assert "1234" not in masked and "0101234" not in masked
    assert sorted(found) == ["전화번호", "주민번호", "카드번호"]


def test_analyze_sample(faq):
    r = analyze(SAMPLE, faq)
    assert "[카드번호]" in r["transcript_masked"] and "[전화번호]" in r["transcript_masked"]
    assert r["category"] in ("분실·도난", "해외결제")
    qa = {q["item"]: q["passed"] for q in r["qa"]}
    assert qa == {"첫인사": True, "본인 확인": True, "요청 재확인": True, "추가 문의 확인": True, "끝인사": True}
    assert r["qa_score"] == "5/5"
    types = {a["type"] for a in r["alerts"]}
    assert {"해지 위험", "보안 사고"} <= types
    assert r["summary_method"].startswith("추출")


def test_analyze_flags_missing_steps(faq):
    r = analyze("네 결제일 바꿔 드렸어요.", faq)
    qa = {q["item"]: q["passed"] for q in r["qa"]}
    assert qa["본인 확인"] is False and qa["첫인사"] is False


def test_llm_summary(faq):
    class LLM:
        model_id = "fake-llm"
        def chat(self, system, user, max_tokens=0):
            assert "[카드번호]" in user  # 개인정보는 가린 뒤에 LLM으로 보냄
            return "고객 문의: 해외 부정 결제\n처리 결과: 차단\n후속 조치: 재발급"
    r = analyze(SAMPLE, faq, LLM())
    assert r["summary"].startswith("고객 문의") and r["summary_method"] == "LLM (fake-llm)"


def test_mask_birthdate_not_other_numbers():
    masked, found = mask_pii("김유나고요, 991207이요. 카드 1234-5678-9012-3456, 연락처 010-2345-6789, 3영업일, 2026년")
    assert "991207" not in masked and "[생년월일]" in masked
    assert "[카드번호]" in masked and "[전화번호]" in masked
    assert "3영업일" in masked and "2026년" in masked
    assert sorted(found) == ["생년월일", "전화번호", "카드번호"]
    assert mask_pii("주문번호 123456")[0] == "주문번호 123456"  # 날짜가 아닌 6자리는 그대로 (13월 없음)


def test_ui_sample_call_scores_full(faq):
    import re
    from pathlib import Path
    html = Path(__file__).resolve().parent.parent.joinpath("app/static/index.html").read_text(encoding="utf-8")
    sample = re.search(r"const SAMPLE = `(.*?)`;", html, re.S).group(1)
    assert "홍길동" not in sample
    r = analyze(sample, faq)
    assert r["qa_score"] == "5/5"
    assert {"해지 위험", "보안 사고"} <= {a["type"] for a in r["alerts"]}
    assert "991207" not in r["transcript_masked"] and "010-2345-6789" not in r["transcript_masked"]
