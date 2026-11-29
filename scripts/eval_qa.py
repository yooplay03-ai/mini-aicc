"""응대 품질(QA) 판정 비교: 정규식 vs LLM.

data/qa_eval.json의 상담 원문마다 사람이 붙인 정답(label)과 비교해 항목별 정확도를 내요.

    python scripts/eval_qa.py               # 정규식만 (모델·키 없이)
    python scripts/eval_qa.py --llm         # 정규식 + LLM (.env의 LLM_API_KEY 필요)
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.analysis import QA_ITEMS, llm_qa, mask_pii, regex_qa  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data" / "qa_eval.json"


def evaluate(cases, judge) -> dict:
    """judge(masked_text) -> [{"item", "passed"}]. 항목별 맞힌 수와 틀린 사례를 돌려줘요."""
    correct = {name: 0 for name in QA_ITEMS}
    misses, failed = [], []
    for c in cases:
        masked, _ = mask_pii(c["text"])
        try:
            got = {q["item"]: q["passed"] for q in judge(masked)}
        except Exception as e:  # LLM이 형식을 어기면 그 건은 전부 틀린 것으로 세요
            failed.append((c["id"], str(e)[:80]))
            got = {}
        for name in QA_ITEMS:
            if got.get(name) == c["label"][name]:
                correct[name] += 1
            else:
                misses.append((c["id"], name, c["label"][name], got.get(name)))
    n = len(cases)
    return {"n": n, "per_item": correct, "total": sum(correct.values()), "of": n * len(QA_ITEMS),
            "misses": misses, "failed": failed}


def print_table(results: dict):
    names = list(results)
    print("| 항목 | " + " | ".join(names) + " |")
    print("|---|" + "---|" * len(names))
    n = next(iter(results.values()))["n"]
    for item in QA_ITEMS:
        print(f"| {item} | " + " | ".join(f"{r['per_item'][item]}/{n}" for r in results.values()) + " |")
    print("| **전체** | " + " | ".join(f"**{r['total']}/{r['of']} ({r['total'] / r['of']:.0%})**"
                                     for r in results.values()) + " |")
    for name, r in results.items():
        if r["failed"]:
            print(f"\n[{name}] 판정 실패: {r['failed']}")
        if r["misses"]:
            print(f"\n[{name}] 틀린 판정 (사례, 항목, 정답, 판정):")
            for m in r["misses"]:
                print("  ", m)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="LLM 판정도 같이 비교")
    args = ap.parse_args()
    cases = json.loads(DATA.read_text(encoding="utf-8"))
    results = {"정규식": evaluate(cases, regex_qa)}
    if args.llm:
        from app import models
        llm = models.get_llm()
        if llm is None:
            sys.exit("LLM이 없어요. .env에 LLM_API_KEY를 넣고 AICC_FAKE 없이 실행하세요.")
        results[f"LLM ({llm.model_id})"] = evaluate(cases, lambda t: llm_qa(t, llm))
    print_table(results)


if __name__ == "__main__":
    main()
