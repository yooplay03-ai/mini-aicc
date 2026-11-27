"""켜져 있는 서버에 대화를 자동으로 보내서 확인해요 (손으로 말할 필요 없음).

    python scripts/smoke_test.py                 # http://localhost:8000
    python scripts/smoke_test.py https://xxx.trycloudflare.com

진짜 LLM(Groq)과 이어지는 질문, 엉뚱한 질문 거르기, 상담사 연결, 녹취 분석을 확인하고
마지막에 통과 개수와 처리 시간을 보여줘요. 음성 대신 텍스트로 보내서 STT는 빼고 확인해요.
"""
import sys
import time

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")

# (고객사, [(말, 기대 의도, 기대 FAQ, 이어지는 질문인지, 답에 있어야 할 말)])
SCENARIOS = [
    ("shop", "기본 질문", [
        ("사이즈 바꾸고 싶어요", "faq", "size_exchange", False, "교환"),
        ("환불 언제 들어와요", "faq", "refund_time", False, "일"),
        ("포인트 쓰고 싶어요", "faq", "point", False, "포인트"),
    ]),
    ("shop", "이어지는 질문", [
        ("반품하고 싶어요", "faq", "return_refund", False, "반품"),
        ("그럼 비용은 얼마예요?", "faq", "return_refund", True, ("6천", "6,000", "육천", "6000")),
        ("언제까지 해야 돼요?", "faq", "return_refund", True, ("7일", "7 일", "칠 일", "일주일")),
    ]),
    ("shop", "엉뚱한 질문 → 상담사", [
        ("대출 받고 싶어요", "retry", None, False, "다시"),
        ("오늘 날씨 어때요", "handoff", None, False, "상담사"),
    ]),
    ("card", "카드사", [
        ("카드를 잃어버렸어요", "faq", "lost", False, "분실"),
        ("결제 취소했는데 환불 언제 돼요", "faq", "refund", False, "일"),
        ("상담사 연결해 주세요", "handoff", None, False, "상담사"),
    ]),
]

SAMPLE_CALL = ("안녕하세요 모아카드 상담원입니다. 해외에서 모르는 결제가 찍혔어요. 본인 확인을 위해 성함 말씀 부탁드립니다. "
               "카드번호 1234-5678-9012-3456 이에요. 이런 일 또 생기면 해지할 거예요. 더 궁금하신 점 있으실까요? 이용해 주셔서 감사합니다.")


def main():
    c = httpx.Client(base_url=BASE, timeout=60)
    h = c.get("/health").json()
    print(f"서버: {BASE}")
    print(f"준비 {h.get('ready')} · STT {h.get('stt')} · LLM {h.get('llm') or '미연결'} · 검색 {h.get('retriever')}\n")
    if not h.get("ready"):
        print("⏳ 모델 준비 중이에요. 서버 창에 '모델 준비 완료'가 뜬 뒤 다시 실행하세요.")
        return

    passed = total = 0
    bot_ms, fails, llm_errors, llm_ok, faq_turns = [], [], [], 0, 0
    for tenant, title, turns in SCENARIOS:
        print(f"■ [{tenant}] {title}")
        sid = c.post("/api/call/start", data={"tenant": tenant}).json()["session_id"]
        for text, intent, faq_id, followup, must in turns:
            t0 = time.time()
            r = c.post("/api/call/turn", data={"session_id": sid, "text": text}).json()
            ms = r.get("latency_ms", {}).get("bot", round((time.time() - t0) * 1000))
            bot_ms.append(ms)
            ok = (r.get("intent") == intent and r.get("faq_id") == faq_id
                  and bool(r.get("followup")) == followup
                  and any(m in r.get("reply", "") for m in (must if isinstance(must, tuple) else (must,))))
            total += 1
            passed += ok
            tag = "이어짐 " if r.get("followup") else ""
            if r.get("intent") == "faq":
                faq_turns += 1
                if "llm" not in r:
                    llm_errors.append("서버가 예전 코드예요 (LLM 상태를 안 보냄) → 서버를 껐다 다시 켜세요")
                elif r["llm"] == "ok":
                    llm_ok += 1
                    tag += "[LLM] "
                elif r["llm"]:
                    llm_errors.append(r["llm"])
            print(f"  {'✅' if ok else '❌'} {text}")
            print(f"     → {r.get('intent')}:{r.get('faq_id')} {tag}({ms}ms) {r.get('reply', '')[:90]}")
            if not ok:
                fails.append(f"{text}: 기대 {intent}:{faq_id} 이어짐={followup} '{must}' / 실제 {r.get('intent')}:{r.get('faq_id')} 이어짐={r.get('followup')}")
        print()

    print("■ 녹취 분석")
    a = c.post("/api/analyze", data={"text": SAMPLE_CALL, "tenant": "card"}).json()
    checks = [("[카드번호]" in a["transcript_masked"], "카드번호 가림"),
              (any(x["type"] == "해지 위험" for x in a["alerts"]), "해지 위험 감지"),
              (any(x["type"] == "보안 사고" for x in a["alerts"]), "보안 사고 감지")]
    for ok, name in checks:
        total += 1
        passed += ok
        print(f"  {'✅' if ok else '❌'} {name}")
        if not ok:
            fails.append(name)
    print(f"  유형 {a['category']} · 응대 품질 {a['qa_score']} · 요약({a['summary_method']}):")
    print("   ", a["summary"].replace("\n", "\n    "))

    print(f"\n결과: {passed}/{total} 통과 · 봇 처리 시간 평균 {sum(bot_ms) // len(bot_ms)}ms (최대 {max(bot_ms)}ms)")
    if fails:
        print("\n실패:")
        for f in fails:
            print(" -", f)
    if h.get("llm"):
        if llm_ok == faq_turns and faq_turns:
            print(f"\n✅ LLM({h.get('llm')})이 FAQ 답변 {llm_ok}개를 모두 만들었어요. 위 답변에 [LLM] 표시가 붙어 있어요.")
        else:
            why = llm_errors[0] if llm_errors else "알 수 없음"
            print(f"\n⚠️ LLM이 답한 건 {llm_ok}/{faq_turns}개예요. 나머지는 FAQ 원문으로 대체됐어요. 원인: {why}")
    print("\n(음성 인식은 빼고 텍스트로 확인했어요. 받아쓰기 품질은 폰으로 직접 말해 봐야 알 수 있어요.)")


if __name__ == "__main__":
    main()
