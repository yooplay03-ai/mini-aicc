"""Groq(LLM) 연결만 따로 확인해요. 서버를 켜지 않아도 돼요.

    python scripts/check_llm.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config  # noqa: E402  (.env를 여기서 읽어요)
from app.callbot import describe_error  # noqa: E402
from app.models import ChatLLM  # noqa: E402

key = config.LLM_API_KEY
print(f".env 위치: {config.BASE_DIR / '.env'}  (있음: {(config.BASE_DIR / '.env').exists()})")
if not key:
    print("❌ LLM_API_KEY가 비어 있어요. .env의 'LLM_API_KEY=' 뒤에 키를 넣고 저장하세요.")
    sys.exit(1)
masked = key[:4] + "…" + key[-4:] if len(key) > 10 else "(너무 짧음)"
print(f"키: {masked} (길이 {len(key)}) · 주소: {config.LLM_BASE_URL}")
print(f"모델 후보: {config.LLM_MODEL}")
if not key.startswith("gsk_"):
    print("⚠️ Groq 키는 보통 'gsk_'로 시작해요. 복사가 잘렸거나 앞뒤에 다른 글자가 붙지 않았는지 확인하세요.")

llm = ChatLLM(key, config.LLM_BASE_URL, config.LLM_MODEL)
try:
    available = llm.list_models()
    chat_models = [m for m in available if not any(w in m for w in ("whisper", "tts", "guard", "embed"))]
    print(f"이 키로 쓸 수 있는 대화 모델 {len(chat_models)}개: {', '.join(chat_models) or '없음'}")
    usable = [m for m in llm.candidates if m in available]
    print(f"설정한 후보 중 쓸 수 있는 것: {', '.join(usable) or '없음 ⚠️'}")
    if not usable and chat_models:
        good = [m for m in chat_models if any(w in m for w in ("gpt-oss", "qwen", "llama", "gemma"))]
        print(f"→ .env의 LLM_MODEL을 '{(good or chat_models)[0]}' 로 바꾸세요. (한국어가 되는 범용 모델 기준)")
except Exception as e:
    print(f"(모델 목록을 못 가져왔어요: {describe_error(e)})")
t0 = time.time()
try:
    out = llm.chat("한 문장으로 짧게 답해.", "반품 배송비가 6천 원이면 얼마를 빼고 환불돼요?", max_tokens=60)
    print(f"✅ 연결 성공 · 모델 {llm.model_id} ({(time.time() - t0) * 1000:.0f}ms): {out}")
except Exception as e:
    print(f"❌ 연결 실패 ({(time.time() - t0) * 1000:.0f}ms): {describe_error(e)}")
    print("   401 → 키를 다시 복사해서 넣기 / 429 → 잠시 후 다시 / 연결 오류 → 인터넷·회사 방화벽 확인")
    sys.exit(1)
