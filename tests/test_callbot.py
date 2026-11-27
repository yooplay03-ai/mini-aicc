import pytest

from app.callbot import CallBot


@pytest.mark.parametrize("said, expected", [
    ("카드를 잃어버렸어요", "lost"),
    ("카드 분실 신고 하려고요", "lost"),
    ("결제일 좀 바꿀 수 있나요", "paydate"),
    ("해외에서 결제 안 되게 막아 주세요", "overseas"),
    ("이번 달 명세서 얼마 나왔는지 보고 싶어요", "statement"),
    ("비번을 까먹었어요", "password"),
    ("일시불을 할부로 바꾸고 싶은데요", "installment"),
])
def test_faq_matches_spoken_variants(faq, said, expected):
    top, score = faq.search(said)[0]
    assert top["id"] == expected, (said, top["id"], score)


@pytest.mark.parametrize("said", ["대출 받고 싶어요", "적금 들고 싶어요", "보험 가입하고 싶어요", "오늘 날씨 어때요"])
def test_out_of_scope_is_not_forced_into_a_faq(faq, said):
    from app import config
    assert faq.search(said)[0][1] < config.FAQ_MIN_SCORE  # 말끝 표현만 같다고 엉뚱한 답을 하지 않음


def test_answer_and_suggest_handoff(faq):
    bot = CallBot(faq)
    s, greeting = bot.start()
    assert "무엇을 도와드릴까요" in greeting
    r = bot.reply(s, "카드를 잃어버렸어요")
    assert r["intent"] == "faq" and r["faq_id"] == "lost"
    assert r["suggest_handoff"] is True  # 분실은 상담사 연결을 권함
    assert r["reply"].endswith("더 궁금하신 점 있으신가요?")
    assert not s.ended


def test_two_misses_hand_off_to_agent(faq):
    bot = CallBot(faq)
    s, _ = bot.start()
    assert bot.reply(s, "어 그 저기 뭐더라")["intent"] == "retry"
    r = bot.reply(s, "음 그러니까 그게")
    assert r["intent"] == "handoff" and s.ended


def test_miss_counter_resets_after_good_turn(faq):
    bot = CallBot(faq)
    s, _ = bot.start()
    bot.reply(s, "어 그 저기 뭐더라")
    bot.reply(s, "결제일 바꾸고 싶어요")
    assert bot.reply(s, "음 그러니까 그게")["intent"] == "retry"


def test_explicit_handoff_and_end(faq):
    bot = CallBot(faq)
    s, _ = bot.start()
    assert bot.reply(s, "상담사 연결해 주세요")["intent"] == "handoff"
    s2, _ = bot.start()
    assert bot.reply(s2, "아니요 됐어요")["intent"] == "end"


def test_llm_used_and_falls_back_on_error(faq):
    class GoodLLM:
        model_id = "x"
        def chat(self, system, user, max_tokens=0, history=None):
            assert "FAQ:" in user and "전화 상담 콜봇" in system
            return "앱에서 결제일을 바꾸실 수 있어요."

    class BrokenLLM:
        model_id = "x"
        def chat(self, *a, **k):
            raise TimeoutError

    s_bot = CallBot(faq, GoodLLM())
    s, _ = s_bot.start()
    assert s_bot.reply(s, "결제일 바꾸고 싶어요")["reply"].startswith("앱에서 결제일을")

    b_bot = CallBot(faq, BrokenLLM())
    s, _ = b_bot.start()
    r = b_bot.reply(s, "결제일 바꾸고 싶어요")
    assert r["intent"] == "faq" and "결제 관리 메뉴" in r["reply"]  # 장애에도 FAQ로 답함


def test_followup_keeps_topic_and_new_topic_breaks_it():
    from app.callbot import load_tenants
    bot = CallBot(load_tenants())
    s, _ = bot.start("shop")
    assert bot.reply(s, "반품하고 싶어요")["faq_id"] == "return_refund"
    r = bot.reply(s, "그럼 비용은 얼마예요")
    assert r["faq_id"] == "return_refund" and r["followup"] is True
    assert bot.reply(s, "언제까지 해야 돼요")["faq_id"] == "return_refund"
    r = bot.reply(s, "대출 받고 싶어요")  # 새 주제는 앞 주제에 붙이지 않음
    assert r["intent"] == "retry" and r["followup"] is False
    assert bot.reply(s, "쿠폰 어떻게 써요")["faq_id"] == "coupon"
    assert bot.reply(s, "그럼 기간은요")["faq_id"] == "coupon"


def test_filler_is_not_a_followup():
    from app.callbot import load_tenants
    bot = CallBot(load_tenants())
    s, _ = bot.start("shop")
    bot.reply(s, "사이즈 바꾸고 싶어요")
    assert bot.reply(s, "음 그러니까 그게")["intent"] == "retry"


def test_llm_gets_history_and_topic_faq():
    from app.callbot import load_tenants
    seen = {}

    class LLM:
        model_id = "x"
        def chat(self, system, user, max_tokens=0, history=None):
            seen["user"], seen["history"] = user, history
            return "교환 왕복 배송비는 6천 원입니다."

    bot = CallBot(load_tenants(), LLM())
    s, _ = bot.start("shop")
    bot.reply(s, "사이즈 바꾸고 싶어요")
    bot.reply(s, "그거 배송비는 얼마예요")
    # 앞 대화가 history로 넘어가고, 앞 주제(사이즈 교환) FAQ도 함께 들어감
    assert [h["role"] for h in seen["history"]] == ["assistant", "user", "assistant"]
    assert "사이즈를 바꾸고 싶어요" in seen["user"] and "배송비" in seen["user"]


def test_chat_llm_request_shape():
    """Groq(OpenAI 호환) 요청 모양 확인: 키, 모델, 시스템 → 이전 대화 → 고객 말 순서."""
    import json
    import httpx
    from app.models import ChatLLM

    seen = {}

    def handler(request):
        seen["auth"] = request.headers["Authorization"]
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": " 왕복 6천 원입니다. "}}]})

    llm = ChatLLM("test-key", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile")
    llm.client = httpx.Client(base_url="https://api.groq.com/openai/v1",
                              headers={"Authorization": "Bearer test-key"}, transport=httpx.MockTransport(handler))
    out = llm.chat("SYS", "고객 말", history=[{"role": "user", "content": "반품하고 싶어요"},
                                             {"role": "assistant", "content": "7일 안에 신청하세요"}])
    assert out == "왕복 6천 원입니다."
    assert seen["auth"] == "Bearer test-key" and seen["url"].endswith("/chat/completions")
    assert seen["body"]["model"] == "llama-3.3-70b-versatile"
    assert [m["role"] for m in seen["body"]["messages"]] == ["system", "user", "assistant", "user"]


def test_dotenv_loader(tmp_path, monkeypatch):
    from app import config
    env = tmp_path / ".env"
    env.write_text("# comment\nFOO_TEST_KEY=abc\nBAR_TEST_KEY='q'\n\nEXISTING_TEST=from_file\n", encoding="utf-8")
    monkeypatch.setenv("EXISTING_TEST", "from_shell")
    monkeypatch.delenv("AICC_IGNORE_DOTENV", raising=False)
    monkeypatch.delenv("FOO_TEST_KEY", raising=False)
    monkeypatch.delenv("BAR_TEST_KEY", raising=False)
    config._load_dotenv(env)
    import os
    assert os.environ["FOO_TEST_KEY"] == "abc" and os.environ["BAR_TEST_KEY"] == "q"
    assert os.environ["EXISTING_TEST"] == "from_shell"  # set으로 정한 값이 우선
    monkeypatch.delenv("FOO_TEST_KEY"); monkeypatch.delenv("BAR_TEST_KEY")


def test_followup_with_punctuation():
    """받아쓰기(STT)는 물음표를 붙이기도 해요. 문장부호가 있어도 이어지는 질문으로 알아들어야 해요."""
    from app.callbot import load_tenants
    bot = CallBot(load_tenants())
    s, _ = bot.start("shop")
    bot.reply(s, "반품하고 싶어요.")
    for q in ["그럼 비용은 얼마예요?", "언제까지 해야 돼요?", "언제까지요?!"]:
        r = bot.reply(s, q)
        assert r["faq_id"] == "return_refund" and r["followup"] is True, q


def test_llm_error_is_reported_not_hidden():
    import httpx
    from app.callbot import load_tenants

    class Unauthorized:
        model_id = "x"
        def chat(self, *a, **k):
            req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
            resp = httpx.Response(401, json={"error": {"message": "Invalid API Key"}}, request=req)
            raise httpx.HTTPStatusError("401", request=req, response=resp)

    bot = CallBot(load_tenants(), Unauthorized())
    s, _ = bot.start("shop")
    r = bot.reply(s, "반품하고 싶어요")
    assert r["intent"] == "faq" and "반품 신청" in r["reply"]  # 통화는 계속됨
    assert r["llm"].startswith("오류 HTTP 401") and "키가 틀렸어요" in r["llm"] and "Invalid API Key" in r["llm"]


def test_chat_llm_skips_unavailable_model():
    """계정에서 못 쓰는 모델(404)은 건너뛰고 다음 후보로 답해요."""
    import json
    import httpx
    from app.models import ChatLLM

    tried = []

    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "openai/gpt-oss-120b"}, {"id": "whisper-large-v3"}]})
        model = json.loads(request.content)["model"]
        tried.append(model)
        if model == "llama-3.3-70b-versatile":
            return httpx.Response(404, json={"error": {"message": f"The model `{model}` does not exist"}})
        body = json.loads(request.content)
        assert body.get("reasoning_effort") == "low"  # gpt-oss는 추론을 짧게
        return httpx.Response(200, json={"choices": [{"message": {"content": "6천 원을 빼고 환불돼요."}}]})

    llm = ChatLLM("k", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile, openai/gpt-oss-120b")
    llm.client = httpx.Client(base_url="https://api.groq.com/openai/v1", transport=httpx.MockTransport(handler))
    assert llm.chat("s", "u") == "6천 원을 빼고 환불돼요."
    assert tried == ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"] and llm.model_id == "openai/gpt-oss-120b"
    llm.chat("s", "u")  # 두 번째부터는 되는 모델로 바로
    assert tried[-1] == "openai/gpt-oss-120b" and len(tried) == 3
    assert llm.list_models() == ["openai/gpt-oss-120b", "whisper-large-v3"]


def test_chat_llm_all_unavailable_raises():
    import httpx
    import pytest
    from app.models import ChatLLM

    llm = ChatLLM("k", "https://x/v1", "a,b")
    llm.client = httpx.Client(base_url="https://x/v1", transport=httpx.MockTransport(
        lambda r: httpx.Response(404, json={"error": {"message": "nope"}})))
    with pytest.raises(httpx.HTTPStatusError):
        llm.chat("s", "u")


def test_strip_duplicate_closing():
    from app.callbot import strip_closing
    a = "주문서에서 포인트를 입력하시면 1포인트당 1원씩 차감됩니다. 추가로 궁금한 사항이 있으면 알려주세요."
    assert strip_closing(a) == "주문서에서 포인트를 입력하시면 1포인트당 1원씩 차감됩니다."
    assert strip_closing("반품 시 왕복 배송비 6,000원을 차감합니다. 더 궁금하신 점 있으신가요?") == "반품 시 왕복 배송비 6,000원을 차감합니다."
    assert strip_closing("받으신 날부터 7일 이내에 신청해 주세요.") == "받으신 날부터 7일 이내에 신청해 주세요."
    assert strip_closing("궁금하신 점 있으면 말씀해 주세요.") == "궁금하신 점 있으면 말씀해 주세요."  # 전부 지워지면 원문 유지


def test_followup_prefers_current_topic_in_hybrid():
    """하이브리드에서 '언제까지요?'가 '환불 기간'과 더 비슷해 보여도, 지금 주제(반품)로 답해요."""
    from app.callbot import load_tenants
    from app.models import FakeEmbedder
    ten = load_tenants()
    for t in ten.values():
        t.faq.enable_dense(FakeEmbedder(), weight=0.5, min_score=0.2)
    bot = CallBot(ten)
    s, _ = bot.start("shop")
    bot.reply(s, "반품하고 싶어요")
    for q in ["언제까지 해야 돼요?", "그럼 비용은 얼마예요?"]:
        r = bot.reply(s, q)
        assert r["faq_id"] == "return_refund" and r["followup"] is True, q


def test_strip_closing_more_variants():
    from app.callbot import strip_closing
    a = "포인트는 1원씩 차감됩니다. 필요하신 경우 언제든 알려주세요."
    assert strip_closing(a) == "포인트는 1원씩 차감됩니다."


def test_followup_sends_only_topic_faq_to_llm():
    """'그럼 비용은 얼마예요?'에 LLM이 다른 FAQ(일반 배송비)를 보고 답하지 않게, 앞 주제 FAQ만 넘겨요."""
    from app.callbot import load_tenants
    seen = []

    class LLM:
        model_id = "x"
        def chat(self, system, user, max_tokens=0, history=None):
            seen.append(user)
            return "답"

    bot = CallBot(load_tenants(), LLM())
    s, _ = bot.start("shop")
    bot.reply(s, "반품하고 싶어요")
    r = bot.reply(s, "그럼 비용은 얼마예요?")
    assert r["followup"] is True
    faq_part = seen[-1].split("고객 말:")[0]
    assert "반품하고 환불받고 싶어요" in faq_part
    assert "배송비가 얼마예요" not in faq_part and faq_part.count("- Q:") == 1
