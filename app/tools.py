"""콜봇이 부르는 업무 도구 (tool calling).

지금은 가짜 주문 DB(data/orders.json)를 읽어요. 실제 고객사에 붙일 때는 lookup_order만
주문 시스템 API 호출로 바꾸면 되고, 콜봇 쪽 코드는 그대로예요.
"""
import json
import re

from . import config

ORDERS_PATH = config.BASE_DIR / "data" / "orders.json"

# 받아쓰기는 "2 6 0 4 1 2"나 "260-412"처럼 숫자 사이에 공백·하이픈을 넣기도 해요
_DIGIT_GAP = re.compile(r"(?<=\d)[\s\-]+(?=\d)")
ORDER_NO = re.compile(r"(?<!\d)\d{6}(?!\d)")

# "주문한 거 어디쯤이에요?", "택배 어디쯤 왔어요?"처럼 '내 주문'의 상태를 묻는 말.
# "배송 언제 와요?", "배송 조회는 어떻게 해요?"처럼 일반적인 질문은 FAQ가 답하게 둬요.
ORDER_INTENT = re.compile(
    r"(주문한|주문했|시킨|산\s*거|구매한|택배|[제내]\s*(주문|물건))"
    r".{0,12}(어디|언제|조회|도착|상태|왔|와요|오나|오는|출발|보냈|확인)"
)

TOOL_SPECS = [{
    "type": "function",
    "function": {
        "name": "lookup_order",
        "description": "주문번호(숫자 6자리)로 주문 상품과 배송 상태를 조회한다.",
        "parameters": {
            "type": "object",
            "properties": {"order_no": {"type": "string", "description": "고객이 말한 주문번호 6자리"}},
            "required": ["order_no"],
        },
    },
}]


def load_orders(path=ORDERS_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


_ORDERS = None


def lookup_order(order_no: str) -> dict:
    global _ORDERS
    if _ORDERS is None:
        _ORDERS = load_orders()
    order = _ORDERS.get(str(order_no))
    return {"found": False, "order_no": order_no} if order is None else {"found": True, "order_no": order_no, **order}


REGISTRY = {"lookup_order": lookup_order}


def run_tool(name: str, args: dict) -> dict:
    """LLM이 부른 도구 실행. 등록되지 않은 이름은 실행하지 않아요."""
    if name not in REGISTRY:
        return {"error": f"알 수 없는 도구: {name}"}
    return REGISTRY[name](**args)


def extract_order_no(text: str) -> str | None:
    m = ORDER_NO.search(_DIGIT_GAP.sub("", text))
    return m.group() if m else None


def wants_order_status(text: str) -> bool:
    return bool(ORDER_INTENT.search(text))


def describe_order(r: dict) -> str:
    """LLM 없이도 전화로 읽을 수 있는 한두 문장."""
    if not r.get("found"):
        return f"주문번호 {r['order_no']}로 조회되는 주문이 없습니다."
    item, status = r["item"], r["status"]
    if status == "배송 중":
        return f"주문하신 {item}은 지금 {r['location']}에 있고, {r['eta']} 도착 예정입니다."
    if status == "배송 완료":
        return f"주문하신 {item}은 {r['delivered']}에 {r['location']}으로 배송 완료됐습니다."
    return f"주문하신 {item}은 현재 {status} 단계이고, {r['eta']}쯤 출고될 예정입니다."
