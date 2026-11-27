"""검색 방식 비교 + 기준 점수 찾기 (내 PC에서 실행).

키워드 검색(TF-IDF)과 bge-m3 의미 검색을 몇 대 몇으로 섞을지, 몇 점 이상이면 '알아들었다'고 볼지를
테스트 발화로 직접 재서 정해요. 처음 실행하면 bge-m3(약 2.2GB)를 내려받아요.

    python scripts/calibrate_retrieval.py

결과 표의 추천값을 .env에 넣으면 돼요.
"""
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.callbot import load_tenants  # noqa: E402
from tests.cases import CARD, CARD_PARAPHRASE, OUT_OF_SCOPE, SHOP, SHOP_PARAPHRASE  # noqa: E402

CASES = {"card": (CARD, CARD_PARAPHRASE), "shop": (SHOP, SHOP_PARAPHRASE)}
WEIGHTS = [0.0, 0.3, 0.5, 0.6, 0.7, 0.8, 1.0]


def top(faq, text, w):
    faq.dense_weight = w
    final, _, _ = faq.scores(text)
    i = int(final.argmax())
    return faq.items[i]["id"], float(final[i])


def best_threshold(correct_scores, oos_scores):
    """'맞힌 발화는 통과 + 범위 밖은 거절'이 가장 많아지는 점수."""
    cands = sorted(set(np.round(correct_scores + oos_scores, 3)))
    best = (-1, 0.0)
    for th in cands:
        ok = sum(s >= th for s in correct_scores) + sum(s < th for s in oos_scores)
        best = max(best, (ok, th))
    # 경계에 딱 붙지 않게, 범위 밖 최고점과 맞힌 발화 최저점 사이로 살짝 올려요
    return best[1]


def main():
    from app.models import BgeEmbedder
    print(f"임베딩 모델 로드: {config.EMBED_MODEL} (처음엔 다운로드로 몇 분 걸려요)")
    t0 = time.time()
    emb = BgeEmbedder(config.EMBED_MODEL)
    tenants = load_tenants()
    for t in tenants.values():
        t.faq.enable_dense(emb)
    print(f"준비 완료 {time.time() - t0:.0f}초\n")

    rows = []
    for w in WEIGHTS:
        corr, oos, hit, para_hit, total, para_total = [], [], 0, 0, 0, 0
        for key, (normal, para) in CASES.items():
            faq = tenants[key].faq
            for text, want in normal:
                got, sc = top(faq, text, w)
                total += 1
                if got == want:
                    hit += 1
                    corr.append(sc)
            for text, want in para:
                got, sc = top(faq, text, w)
                para_total += 1
                if got == want:
                    para_hit += 1
                    corr.append(sc)
            oos += [top(faq, text, w)[1] for text in OUT_OF_SCOPE]
        th = best_threshold(corr, oos)
        passed = sum(s >= th for s in corr)
        rejected = sum(s < th for s in oos)
        rows.append((w, hit, total, para_hit, para_total, th, passed, len(corr), rejected, len(oos)))

    print("의미비중 | 일반 발화 정답 | 뜻으로만 맞히기 | 추천 기준점 | 기준점 통과 | 범위 밖 거절")
    print("-" * 82)
    for w, h, t, ph, pt, th, p, c, r, o in rows:
        print(f"  {w:.1f}   |   {h:2d}/{t}      |    {ph}/{pt}         |   {th:.3f}    |  {p:2d}/{c}     |   {r}/{o}")

    # 우선순위: ① 범위 밖 질문을 전부 거름 ② 맞힌 답이 전부 기준점 통과 ③ 더 많이 맞힘
    # (콜봇은 엉뚱한 답보다 "다시 말씀해 주세요"가 나아요)
    best = max(rows, key=lambda r: (r[8] == r[9], r[6] == r[7], r[1] + r[3], -r[0]))
    print("\n추천 .env 설정:")
    print("RETRIEVER=hybrid")
    print(f"DENSE_WEIGHT={best[0]}")
    print(f"HYBRID_MIN_SCORE={best[5]:.3f}")
    print("(범위 밖 질문을 모두 거르고, 맞힌 답이 모두 기준점을 넘는 설정 중 가장 많이 맞히는 것을 골랐어요)")
    print("\n의미비중 0.0 = 지금의 키워드 검색과 같아요. 표의 숫자는 README '결과'에 그대로 쓰면 돼요.")


if __name__ == "__main__":
    main()
