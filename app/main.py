"""미니 AICC 서버: 콜봇(STT → FAQ/LLM → TTS) + 상담 녹취 분석."""
import base64
import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import audio, config, models
from .analysis import analyze
from .callbot import CallBot, load_tenants

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("aicc")
STATIC = config.BASE_DIR / "app" / "static"


def warm_up(app: FastAPI):
    """서버가 켜질 때 모델을 미리 내려받고 불러와요. 첫 요청이 오래 걸려 끊기는 걸 막아요."""
    try:
        t0 = time.perf_counter()
        import numpy as np
        models.get_stt().transcribe(np.zeros(audio.SR, dtype="float32"))  # 한 번 돌려서 예열
        models.get_tts().synthesize("준비 완료")
        emb = models.get_embedder()
        if emb is not None:  # 의미 검색(bge-m3) 켜기
            for t in app.state.tenants.values():
                t.faq.enable_dense(emb)
            log.info("하이브리드 검색 켜짐: %s (의미 비중 %.1f, 기준점 %.2f)",
                     emb.model_id, config.DENSE_WEIGHT, config.HYBRID_MIN_SCORE)
        log.info("모델 준비 완료 (%.0f초)", time.perf_counter() - t0)
    except Exception as e:
        app.state.warm_error = str(e)
        log.exception("모델 준비 실패")
    finally:
        app.state.ready.set()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.tenants = load_tenants()
    app.state.bot = CallBot(app.state.tenants, models.get_llm())
    app.state.ready = threading.Event()
    app.state.warm_error = None
    if config.FAKE_MODELS:
        warm_up(app)  # 가짜 모델은 금방 끝나니 바로 (실제와 같은 경로로 검증)
    else:
        threading.Thread(target=warm_up, args=(app,), daemon=True).start()
        log.info("모델 준비를 시작했어요. 처음에는 다운로드 때문에 몇 분 걸려요.")
    log.info("고객사 %s 로드, fake=%s", {k: len(t.faq.items) for k, t in app.state.tenants.items()}, config.FAKE_MODELS)
    yield


def require_ready():
    """모델이 아직 준비 중이면 기다리게 하지 않고 바로 알려줘요 (프록시 타임아웃 방지)."""
    if not app.state.ready.is_set():
        raise HTTPException(503, "모델을 준비하고 있어요. 잠시 후 다시 시도해 주세요.")
    if app.state.warm_error:
        raise HTTPException(500, f"모델을 불러오지 못했어요: {app.state.warm_error[:200]}")


app = FastAPI(title="Mini AICC", version="1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class Timer:
    """단계별 처리 시간(ms). 어디가 병목인지 바로 보이게."""

    def __init__(self):
        self.ms = {}

    def run(self, name, fn, *args):
        t0 = time.perf_counter()
        try:
            return fn(*args)
        finally:
            self.ms[name] = round((time.perf_counter() - t0) * 1000)


def read_audio(data: bytes, phone: bool):
    try:
        x = audio.load_audio(data)
    except audio.AudioError as e:
        raise HTTPException(400, str(e))
    if audio.duration_sec(x) > config.MAX_AUDIO_SEC:
        raise HTTPException(413, f"{config.MAX_AUDIO_SEC // 60}분 이하 녹음만 처리해요.")
    return audio.telephone(x) if phone else x


def speak(text: str, timer: Timer):
    out = timer.run("tts", models.get_tts().synthesize, text)
    if out is None:
        return None  # 브라우저가 읽어줌
    wav, sr = out
    return base64.b64encode(audio.to_wav_bytes(wav, sr)).decode()


# ---------------------------------------------------------------- 화면·상태
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "ready": app.state.ready.is_set() and not app.state.warm_error,
        "warm_error": app.state.warm_error,
        "fake": config.FAKE_MODELS,
        "stt": config.STT_MODEL if not config.FAKE_MODELS else "fake-stt",
        "tts": config.TTS_BACKEND if not config.FAKE_MODELS else "fake-tts",
        "llm": models.get_llm().model_id if models.get_llm() else None,
        "retriever": config.RETRIEVER,
        "faq": {k: len(t.faq.items) for k, t in app.state.tenants.items()},
    }


# ---------------------------------------------------------------- STT 단독
@app.post("/api/stt")
async def stt(file: UploadFile = File(...), phone: bool = Form(False)):
    require_ready()
    t = Timer()
    x = read_audio(await file.read(), phone)
    text = t.run("stt", models.get_stt().transcribe, x)
    return {"text": text, "phone_quality": phone, "audio_sec": round(audio.duration_sec(x), 1), "latency_ms": t.ms}


# ---------------------------------------------------------------- 콜봇
@app.get("/api/tenants")
def tenants():
    return [{"key": k, "company": t.company, "faq": len(t.faq.items),
             "questions": [it["question"] for it in t.faq.items]} for k, t in app.state.tenants.items()]


def get_tenant(key: str):
    t = app.state.tenants.get(key)
    if t is None:
        raise HTTPException(404, f"없는 고객사예요: {key}")
    return t


@app.post("/api/call/start")
def call_start(tenant: str = Form("card")):
    require_ready()
    get_tenant(tenant)
    t = Timer()
    s, greeting = app.state.bot.start(tenant)
    return {"session_id": s.id, "tenant": tenant, "company": s.tenant.company, "reply": greeting, "audio_b64": speak(greeting, t), "latency_ms": t.ms}


@app.post("/api/call/turn")
async def call_turn(session_id: str = Form(...), text: str | None = Form(None),
                    file: UploadFile | None = File(None), phone: bool = Form(True)):
    s = app.state.bot.get(session_id)
    if s is None:
        raise HTTPException(404, "통화 세션이 없어요. 다시 시작해 주세요.")
    if s.ended:
        raise HTTPException(409, "이미 종료된 통화예요.")
    if not text and file is None:
        raise HTTPException(400, "음성 파일이나 텍스트 중 하나는 보내 주세요.")
    require_ready()

    t = Timer()
    if file is not None:
        x = read_audio(await file.read(), phone)
        text = t.run("stt", models.get_stt().transcribe, x)
    result = t.run("bot", app.state.bot.reply, s, text or "")
    result["audio_b64"] = speak(result["reply"], t)
    log.info("call=%s intent=%s faq=%s score=%.2f ms=%s", s.id, result["intent"], result["faq_id"], result["score"], t.ms)
    return {"session_id": s.id, "user_text": text, **result, "ended": s.ended, "latency_ms": t.ms}


@app.get("/api/call/{session_id}")
def call_log(session_id: str):
    s = app.state.bot.get(session_id)
    if s is None:
        raise HTTPException(404, "통화 세션이 없어요.")
    return {"session_id": s.id, "ended": s.ended, "turns": s.turns}


# ---------------------------------------------------------------- 녹취 분석
@app.post("/api/analyze")
async def analyze_call(file: UploadFile | None = File(None), text: str | None = Form(None),
                       phone: bool = Form(False), tenant: str = Form("card")):
    ten = get_tenant(tenant)
    if not text and file is None:
        raise HTTPException(400, "녹취 파일이나 텍스트 중 하나는 보내 주세요.")
    if file is not None:
        require_ready()
    t = Timer()
    if file is not None:
        x = read_audio(await file.read(), phone)
        text = t.run("stt", models.get_stt().transcribe, x)
    report = t.run("analyze", analyze, text, ten.faq, models.get_llm())
    return {**report, "latency_ms": t.ms}
