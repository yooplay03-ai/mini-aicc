import base64

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import audio
from app.main import app


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def wav_bytes():
    return audio.to_wav_bytes(np.zeros(16000, dtype="float32"), 16000)


def test_health_and_page(client):
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["fake"] is True and h["faq"] == {"card": 15, "shop": 20}
    assert "Mini AICC" in client.get("/").text


def test_full_call_by_voice_and_text(client):
    start = client.post("/api/call/start").json()
    sid = start["session_id"]
    assert base64.b64decode(start["audio_b64"])[:4] == b"RIFF"  # TTS 음성이 wav로 옴

    r = client.post("/api/call/turn", data={"session_id": sid, "phone": "true"},
                    files={"file": ("speech.wav", wav_bytes(), "audio/wav")}).json()
    assert r["user_text"] == "카드를 잃어버렸어요"  # FakeSTT
    assert r["faq_id"] == "lost" and set(r["latency_ms"]) == {"stt", "bot", "tts"}

    r = client.post("/api/call/turn", data={"session_id": sid, "text": "상담사 바꿔 주세요"}).json()
    assert r["intent"] == "handoff" and r["ended"] is True

    log = client.get(f"/api/call/{sid}").json()
    assert [t["role"] for t in log["turns"]] == ["bot", "user", "bot", "user", "bot"]

    assert client.post("/api/call/turn", data={"session_id": sid, "text": "여보세요"}).status_code == 409


def test_call_errors(client):
    assert client.post("/api/call/turn", data={"session_id": "nope", "text": "hi"}).status_code == 404
    sid = client.post("/api/call/start").json()["session_id"]
    assert client.post("/api/call/turn", data={"session_id": sid}).status_code == 400
    bad = client.post("/api/call/turn", data={"session_id": sid}, files={"file": ("x.wav", b"garbage" * 20, "audio/wav")})
    assert bad.status_code == 400
    assert any(w in bad.json()["detail"] for w in ("읽을 수 없어요", "ffmpeg"))  # ffmpeg 없는 PC에서도 400


def test_stt_endpoint(client):
    r = client.post("/api/stt", data={"phone": "true"}, files={"file": ("a.wav", wav_bytes(), "audio/wav")}).json()
    assert r["phone_quality"] is True and r["audio_sec"] == 1.0


def test_analyze_text_and_audio(client):
    r = client.post("/api/analyze", data={"text": "안녕하세요 모아카드 상담원입니다. 해외 결제 막아 주세요."}).json()
    assert r["category"] == "해외결제" and "qa" in r
    r = client.post("/api/analyze", files={"file": ("a.wav", wav_bytes(), "audio/wav")}).json()
    assert r["category"] == "분실·도난" and "stt" in r["latency_ms"]
    assert client.post("/api/analyze").status_code == 400


def test_not_ready_returns_503_fast(client):
    app.state.ready.clear()
    try:
        r = client.post("/api/call/start")
        assert r.status_code == 503 and "준비" in r.json()["detail"]
        assert client.get("/health").json()["ready"] is False
        # 텍스트 녹취 분석은 모델이 필요 없어서 그대로 돼요
        assert client.post("/api/analyze", data={"text": "해외 결제 막아 주세요"}).status_code == 200
    finally:
        app.state.ready.set()
    assert client.get("/health").json()["ready"] is True


def test_warm_up_sets_ready_even_on_failure(monkeypatch):
    import threading
    from types import SimpleNamespace
    from app import main, models

    class Broken:
        def transcribe(self, x):
            raise RuntimeError("download failed")

    monkeypatch.setattr(models, "get_stt", lambda: Broken())
    fake_app = SimpleNamespace(state=SimpleNamespace(ready=threading.Event(), warm_error=None))
    main.warm_up(fake_app)
    assert fake_app.state.ready.is_set() and "download failed" in fake_app.state.warm_error


def test_tenants_and_shop_call(client):
    ts = {t["key"]: t for t in client.get("/api/tenants").json()}
    assert ts["shop"]["company"] == "모아몰" and len(ts["shop"]["questions"]) == 20

    start = client.post("/api/call/start", data={"tenant": "shop"}).json()
    assert "모아몰" in start["reply"] and start["tenant"] == "shop"
    r = client.post("/api/call/turn", data={"session_id": start["session_id"], "text": "사이즈 바꾸고 싶어요"}).json()
    assert r["faq_id"] == "size_exchange" and "교환 신청" in r["reply"]
    r = client.post("/api/call/turn", data={"session_id": start["session_id"], "text": "대출 받고 싶어요"}).json()
    assert r["intent"] == "retry" and "사이즈 교환" in r["reply"]  # 고객사별 안내 문구

    assert client.post("/api/call/start", data={"tenant": "nope"}).status_code == 404
    a = client.post("/api/analyze", data={"text": "환불 언제 들어와요", "tenant": "shop"}).json()
    assert a["category"] == "반품·환불"


def test_warm_up_enables_hybrid(monkeypatch):
    import threading
    from types import SimpleNamespace
    from app import main, models
    from app.callbot import load_tenants

    monkeypatch.setattr(models, "get_embedder", lambda: models.FakeEmbedder())
    ten = load_tenants()
    fake_app = SimpleNamespace(state=SimpleNamespace(ready=threading.Event(), warm_error=None, tenants=ten))
    main.warm_up(fake_app)
    assert fake_app.state.warm_error is None
    assert all(t.faq.dense is not None for t in ten.values())
