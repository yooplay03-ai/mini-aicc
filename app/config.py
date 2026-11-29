"""환경 변수로 바꾸는 설정. 서버마다 코드를 고치지 않고 .env만 바꾸면 돼요."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path):
    """프로젝트 폴더의 .env를 읽어요. 이미 set으로 정한 값이 있으면 그게 우선이에요."""
    if not path.exists() or os.getenv("AICC_IGNORE_DOTENV") == "1":
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")

# 1이면 진짜 모델 대신 가짜 모델을 써요 (테스트, 모델 없이 화면 확인할 때)
FAKE_MODELS = os.getenv("AICC_FAKE", "0") == "1"

STT_MODEL = os.getenv("STT_MODEL", "openai/whisper-small")  # Colab에서 학습한 내 모델 ID로 교체
TTS_BACKEND = os.getenv("TTS_BACKEND", "mms")  # mms | browser
TTS_MODEL = os.getenv("TTS_MODEL", "facebook/mms-tts-kor")

# OpenAI 호환 API (Groq 등). 키가 없으면 LLM 없이 FAQ 답변을 그대로 읽어줘요.
LLM_API_KEY = os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
# 쉼표로 여러 개 적으면 앞에서부터 쓸 수 있는 모델을 골라요.
# .env에 하나만 적어도, 그 모델이 안 될 때를 대비해 기본 후보를 뒤에 붙여요.
_LLM_FALLBACKS = ["llama-3.3-70b-versatile", "openai/gpt-oss-120b", "llama-3.1-8b-instant", "openai/gpt-oss-20b"]
_llm_pref = [m.strip() for m in os.getenv("LLM_MODEL", "").split(",") if m.strip()]
LLM_MODEL = ",".join(dict.fromkeys(_llm_pref + _LLM_FALLBACKS))

FAQ_PATH = Path(os.getenv("FAQ_PATH", BASE_DIR / "data" / "faq.json"))
TENANTS_PATH = Path(os.getenv("TENANTS_PATH", BASE_DIR / "data" / "tenants.json"))  # 고객사 목록
FAQ_MIN_SCORE = float(os.getenv("FAQ_MIN_SCORE", "0.18"))  # 이보다 낮으면 '못 알아들음'
MAX_MISSES = int(os.getenv("MAX_MISSES", "2"))  # 연속으로 못 알아들으면 상담사 연결
MAX_AUDIO_SEC = int(os.getenv("MAX_AUDIO_SEC", "600"))
COMPANY = os.getenv("COMPANY_NAME", "모아카드")
QA_MODE = os.getenv("QA_MODE", "regex")  # regex | llm (응대 품질 판정 방식, scripts/eval_qa.py로 비교)

# 검색 방식: tfidf(키워드) | hybrid(키워드 + bge-m3 의미 검색)
RETRIEVER = os.getenv("RETRIEVER", "tfidf")
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-m3")
DENSE_WEIGHT = float(os.getenv("DENSE_WEIGHT", "0.6"))  # hybrid에서 의미 검색 비중
HYBRID_MIN_SCORE = float(os.getenv("HYBRID_MIN_SCORE", "0.45"))  # scripts/calibrate_retrieval.py로 정하세요

# 이어지는 질문: (기준점 + 이 값) 이상이면 앞 주제 없이 새 질문으로 봐요.
# 검색 방식마다 점수 크기가 달라서 기준점에 더하는 방식으로 정해요 (키워드: 0.18 + 0.27 = 0.45)
FOLLOWUP_MARGIN = float(os.getenv("FOLLOWUP_MARGIN", "0.27"))
HISTORY_TURNS = int(os.getenv("HISTORY_TURNS", "6"))  # LLM에 넘기는 최근 대화 수

# 전화(Asterisk AudioSocket)
PHONE_HOST = os.getenv("PHONE_HOST", "0.0.0.0")
PHONE_PORT = int(os.getenv("PHONE_PORT", "9092"))
PHONE_TENANT = os.getenv("PHONE_TENANT", "card")
