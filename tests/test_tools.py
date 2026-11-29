"""주문 조회 tool calling: 규칙 경로(LLM 없음)와 LLM 경로(가짜 LLM)를 모두 확인해요."""
import json

import pytest

from app import tools
from app.callbot import CallBot, load_tenants


@pytest.fixture
def shop_bot():
    return CallBot(load_tenants())


def start_shop(bot):
    s, _ = bot.start("shop")
    return s


# ---------------------------------------------------------------- 도구 자체
@pytest.mark.parametrize("said, expected", [
    ("주문번호 260412요", "260412"),
    ("이 육 공 사 일 이 아니고 2 6 0 4 1 2요", "260412"),  # 받아쓰기가 띄어 쓴 숫자
    ("260-412", "260412"),
    ("01012345678로 연락 주세요", None),  # 전화번호를 주문번호로 오해하지 않음
    ("주문번호 몰라요", None),
])
def test_extract_order_no(said, expected):
    assert tools.extract_order_no(said) == expected


@pytest.mark.parametrize("said, expected", [
    ("주문한 거 어디쯤 왔어요", True),
    ("택배 어디쯤 왔어요", True),
    ("제 주문 상태 확인하고 싶어요", True),
    ("어제 시킨 거 언제 와요", True),
    ("배송 언제 와요", False),  # 일반적인 배송 기간 질문은 FAQ
    ("배송 조회는 어떻게 해요", False),  # 방법을 묻는 말은 FAQ
    ("환불하고 싶어요", False),
])
def test_order_intent(said, expected):
    assert tools.wants_order_status(said) is expected


def test_lookup_and_unknown_tool():
    assert tools.lookup_order("260412")["status"] == "배송 중"
    assert tools.lookup_order("999999") == {"found": False, "order_no": "999999"}
    assert "error" in tools.run_tool("delete_order", {"order_no": "260412"})  # 등록 안 된 도구는 실행 안 함


# ---------------------------------------------------------------- 콜봇 대화 (LLM 없음)
def test_asks_for_order_number_then_answers(shop_bot):
    s = start_shop(shop_bot)
    r = shop_bot.reply(s, "주문한 거 어디쯤 왔어요?")
    assert r["intent"] == "tool_ask" and "주문번호" in r["reply"]
    r = shop_bot.reply(s, "2 6 0 4 1 2요")
    assert r["intent"] == "tool" and r["tool"] == {"name": "lookup_order", "order_no": "260412", "found": True}
    assert "서울 강서 터미널" in r["reply"] and "11월 30일" in r["reply"]
    assert r["reply"].endswith("더 궁금하신 점 있으신가요?")


def test_number_in_first_sentence_answers_at_once(shop_bot):
    s = start_shop(shop_bot)
    r = shop_bot.reply(s, "주문번호 260518 배송 상태 확인하고 싶어요")
    assert r["intent"] == "tool" and "배송 완료" in r["reply"]


def test_unknown_order_retries_then_hands_off(shop_bot):
    s = start_shop(shop_bot)
    shop_bot.reply(s, "택배 어디쯤 왔어요")
    r = shop_bot.reply(s, "123456")
    assert r["intent"] == "tool_retry" and "조회되는 주문이 없습니다" in r["reply"]
    r = shop_bot.reply(s, "654321")
    assert r["intent"] == "handoff" and s.ended


def test_general_delivery_question_still_uses_faq(shop_bot):
    s = start_shop(shop_bot)
    r = shop_bot.reply(s, "배송 언제 와요")
    assert r["intent"] == "faq" and r["faq_id"] == "delivery_time"


def test_changing_topic_while_waiting_for_number(shop_bot):
    s = start_shop(shop_bot)
    shop_bot.reply(s, "주문한 거 어디쯤 왔어요")
    r = shop_bot.reply(s, "아 그냥 반품하고 싶어요")
    assert r["intent"] == "faq" and r["faq_id"] == "return_refund" and not s.order_pending


def test_card_tenant_has_no_order_tool():
    bot = CallBot(load_tenants())
    s, _ = bot.start("card")
    assert "tool" not in bot.reply(s, "주문한 거 어디쯤 왔어요")


# ---------------------------------------------------------------- LLM이 도구를 고르는 경로
class FakeToolLLM:
    """OpenAI 호환 tool calling 응답을 흉내 내요. 첫 호출은 도구 호출, 두 번째는 답변."""
    model_id = "fake-tool-llm"

    def __init__(self, order_no="260412", answer="주문하신 가디건은 서울 강서 터미널에 있고 11월 30일 도착 예정입니다."):
        self.order_no, self.answer, self.calls = order_no, answer, []

    def chat_tools(self, messages, tools_spec, max_tokens=300):
        self.calls.append([dict(m) for m in messages])
        if messages[-1]["role"] == "tool":
            return {"role": "assistant", "content": self.answer, "tool_calls": []}
        return {"role": "assistant", "content": "", "tool_calls": [{
            "id": "call_1", "type": "function",
            "function": {"name": "lookup_order", "arguments": json.dumps({"order_no": self.order_no})}}]}

    def chat(self, *a, **k):
        return "FAQ 답변"


def test_llm_calls_tool_and_answers_from_result():
    llm = FakeToolLLM()
    bot = CallBot(load_tenants(), llm)
    s, _ = bot.start("shop")
    r = bot.reply(s, "주문번호 260412 어디쯤 왔어요")
    assert r["intent"] == "tool" and r["llm"] == "ok" and r["reply"].startswith("주문하신 가디건은")
    tool_msg = llm.calls[1][-1]  # 두 번째 호출에 도구 결과가 들어감
    assert tool_msg["role"] == "tool" and json.loads(tool_msg["content"])["status"] == "배송 중"


def test_llm_cannot_swap_order_number():
    """LLM이 다른 번호로 부르려 해도 고객이 말한 번호로만 조회해요 (남의 주문 노출 방지)."""
    llm = FakeToolLLM(order_no="260901")
    bot = CallBot(load_tenants(), llm)
    s, _ = bot.start("shop")
    r = bot.reply(s, "주문번호 260412 어디쯤 왔어요")
    assert r["tool"]["order_no"] == "260412"
    assert json.loads(llm.calls[1][-1]["content"])["item"].startswith("오버핏 니트")


def test_llm_failure_falls_back_to_rule_answer():
    class Broken(FakeToolLLM):
        def chat_tools(self, *a, **k):
            raise RuntimeError("timeout")
    bot = CallBot(load_tenants(), Broken())
    s, _ = bot.start("shop")
    r = bot.reply(s, "주문번호 260412 어디쯤 왔어요")
    assert r["intent"] == "tool" and r["llm"].startswith("오류") and "서울 강서 터미널" in r["reply"]
