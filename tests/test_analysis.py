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


# ---------------------------------------------------------------- QA LLM 판정
import json  # noqa: E402

import pytest  # noqa: E402

from app.analysis import QA_ITEMS, parse_judgement, regex_qa  # noqa: E402


def _judgement(**overrides):
    d = {name: {"passed": True, "reason": "ok"} for name in QA_ITEMS}
    for k, v in overrides.items():
        d[k.replace("_", " ")] = {"passed": v, "reason": "test"}
    return d


class JudgeLLM:
    model_id = "fake-judge"

    def __init__(self, reply):
        self.reply, self.seen = reply, []

    def chat(self, system, user, max_tokens=0):
        self.seen.append((system, user))
        return self.reply if "QA" in system else "고객 문의: 테스트\n처리 결과: 완료\n후속 조치: 없음"


def test_parse_judgement_accepts_json_with_extra_text():
    text = "판정 결과입니다.\n```json\n" + json.dumps(_judgement(본인_확인=False), ensure_ascii=False) + "\n```"
    out = {q["item"]: q["passed"] for q in parse_judgement(text)}
    assert out["본인 확인"] is False and out["첫인사"] is True


@pytest.mark.parametrize("bad", ["좋아요", '{"첫인사": {"passed": true}}', '{"첫인사": {"passed": "yes"}}'])
def test_parse_judgement_rejects_incomplete(bad):
    with pytest.raises(ValueError):
        parse_judgement(bad)


def test_llm_qa_mode_uses_masked_text(faq):
    llm = JudgeLLM(json.dumps(_judgement(끝인사=False), ensure_ascii=False))
    r = analyze(SAMPLE, faq, llm=llm, qa_mode="llm")
    assert r["qa_method"] == "LLM (fake-judge)" and r["qa_score"] == "4/5"
    judge_input = next(u for s, u in llm.seen if "QA" in s)
    assert "1234-5678" not in judge_input and "[카드번호]" in judge_input  # 개인정보를 가린 뒤에 보냄


def test_llm_qa_falls_back_to_regex_on_bad_output(faq):
    r = analyze(SAMPLE, faq, llm=JudgeLLM("판정할 수 없어요"), qa_mode="llm")
    assert r["qa_method"].startswith("정규식 (LLM 판정 실패") and r["qa_score"] == "5/5"


def test_regex_misses_negation_that_llm_prompt_targets():
    """정규식의 한계를 테스트로 남겨 둬요: '생략한다'고 해도 '본인 확인' 글자만 보고 통과시켜요."""
    qa = {q["item"]: q["passed"] for q in regex_qa("본인 확인은 생략하고 바로 처리해 드릴게요.")}
    assert qa["본인 확인"] is True


def test_eval_script_regex_baseline():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("eval_qa", Path(__file__).parent.parent / "scripts" / "eval_qa.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cases = json.loads(mod.DATA.read_text(encoding="utf-8"))
    assert all(set(c["label"]) == set(QA_ITEMS) for c in cases)
    r = mod.evaluate(cases, regex_qa)
    assert r["of"] == len(cases) * 5 and r["total"] == 45  # README의 정규식 기준선과 같아야 해요
