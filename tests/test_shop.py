import pytest

from app.callbot import load_tenants
from app.models import FakeEmbedder
from tests.cases import CARD, OUT_OF_SCOPE, SHOP

TENANTS = load_tenants()


@pytest.mark.parametrize("said, expected", SHOP)
def test_shop_intents(said, expected):
    assert TENANTS["shop"].faq.search(said)[0][0]["id"] == expected


@pytest.mark.parametrize("said, expected", CARD)
def test_card_intents(said, expected):
    assert TENANTS["card"].faq.search(said)[0][0]["id"] == expected


@pytest.mark.parametrize("tenant", ["card", "shop"])
@pytest.mark.parametrize("said", OUT_OF_SCOPE)
def test_out_of_scope_every_tenant(tenant, said):
    faq = TENANTS[tenant].faq
    assert faq.search(said)[0][1] < faq.min_score


def test_faq_ids_unique_and_answers_present():
    for t in TENANTS.values():
        ids = [it["id"] for it in t.faq.items]
        assert len(ids) == len(set(ids))
        assert all(len(it["answer"]) > 30 for it in t.faq.items)


def test_hybrid_combines_keyword_and_semantic_scores():
    ten = load_tenants()  # 따로 로드 (다른 테스트에 영향 없게)
    faq = ten["shop"].faq
    lex_only = faq.search("환불하고 싶어요")[0]
    faq.enable_dense(FakeEmbedder(), weight=0.5, min_score=0.3)
    final, lex, sem = faq.scores("환불하고 싶어요")
    assert sem is not None and abs(final.max() - (0.5 * sem + 0.5 * lex).max()) < 1e-6
    assert faq.min_score == 0.3
    assert faq.search("환불하고 싶어요")[0][0]["id"] == lex_only[0]["id"]  # 결과는 여전히 환불
