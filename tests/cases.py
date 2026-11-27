"""검색 평가용 발화 모음. 테스트와 scripts/calibrate_retrieval.py가 같이 써요."""

CARD = [
    ("카드를 잃어버렸어요", "lost"), ("카드 분실 신고 하려고요", "lost"),
    ("결제일 좀 바꿀 수 있나요", "paydate"), ("해외에서 결제 안 되게 막아 주세요", "overseas"),
    ("이번 달 명세서 얼마 나왔는지 보고 싶어요", "statement"), ("비번을 까먹었어요", "password"),
    ("일시불을 할부로 바꾸고 싶은데요", "installment"),
    ("결제 취소했는데 환불 언제 돼요", "refund"), ("삼성페이에 카드 등록하고 싶어요", "easypay"),
    ("미리 결제하고 싶어요", "prepay"), ("포인트로 결제할 수 있어요", "point"),
]

SHOP = [
    ("사이즈 바꾸고 싶어요", "size_exchange"), ("사이즈 변경하고 싶어요", "size_exchange"),
    ("옷이 작아서 큰 걸로 교환하고 싶어요", "size_exchange"),
    ("환불하고 싶어요", "return_refund"), ("환불해 주세요", "return_refund"), ("반품하려고요", "return_refund"),
    ("환불 언제 들어와요", "refund_time"), ("돈이 아직 안 들어왔어요", "refund_time"), ("환불 며칠 걸려요", "refund_time"),
    ("카드로 결제하려면 어떻게 해요", "pay_method"), ("결제 방법 뭐 있어요", "pay_method"),
    ("포인트 쓰고 싶어요", "point"), ("적립금 얼마 쌓였어요", "point"),
    ("쿠폰 어떻게 써요", "coupon"), ("쿠폰이 적용이 안 돼요", "coupon"),
    ("배송 언제 와요", "delivery_time"), ("배송 며칠 걸려요", "delivery_time"), ("택배 어디쯤 왔어요", "delivery_status"),
    ("주문 취소할래요", "order_cancel"), ("불량이 왔어요", "defect"), ("다른 상품이 왔어요", "defect"),
    ("주소 바꾸고 싶어요", "address_change"), ("배송비 얼마예요", "shipping_fee"),
    ("현금영수증 받고 싶어요", "receipt"), ("결제가 안 돼요", "pay_error"), ("무이자 할부 되나요", "installment"),
    ("재입고 언제 돼요", "restock"), ("몇 사이즈 사야 돼요", "size_guide"),
    ("하나만 반품돼요", "partial_refund"), ("탈퇴하고 싶어요", "withdraw"),
]

# 키워드가 거의 안 겹치는 '뜻으로만' 맞힐 수 있는 발화. 의미 검색(bge-m3)의 효과를 보는 용도예요.
SHOP_PARAPHRASE = [
    ("돈 돌려받고 싶어요", "return_refund"), ("옷이 너무 꽉 껴요", "size_exchange"),
    ("물건이 찢어져서 왔어요", "defect"), ("택배가 아직도 안 왔네요", "delivery_time"),
    ("할인 받는 방법 알려 주세요", "coupon"),
]
CARD_PARAPHRASE = [
    ("지갑을 통째로 잃어버렸어요", "lost"), ("외국에서 내 카드 못 쓰게 해 주세요", "overseas"),
    ("이 카드 이제 안 쓸래요", "cancel"),
]

OUT_OF_SCOPE = ["대출 받고 싶어요", "오늘 날씨 어때요", "어 그 저기 뭐더라", "적금 들고 싶어요", "보험 가입하고 싶어요"]
