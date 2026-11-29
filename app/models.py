"""STT·TTS·LLM 백엔드. 진짜 모델과 가짜 모델이 같은 모양이라 바꿔 끼울 수 있어요."""
import logging
from functools import lru_cache

import httpx
import numpy as np

from . import config

log = logging.getLogger("aicc")


# ------------------------------------------------------------------ STT
class WhisperSTT:
    def __init__(self, model_id: str):
        from transformers import pipeline
        self.model_id = model_id
        self.pipe = pipeline("automatic-speech-recognition", model=model_id, chunk_length_s=30)

    def transcribe(self, audio: np.ndarray) -> str:
        out = self.pipe(audio.copy(), generate_kwargs={"language": "korean", "task": "transcribe"}, batch_size=4)
        return out["text"].strip()


class FakeSTT:
    """테스트용: 미리 넣어둔 문장을 차례로 돌려줘요."""
    model_id = "fake-stt"

    def __init__(self, script=None):
        self.script = list(script or [])

    def transcribe(self, audio: np.ndarray) -> str:
        return self.script.pop(0) if self.script else "카드를 잃어버렸어요"


# ------------------------------------------------------------------ TTS
class MmsTTS:
    """Meta MMS-TTS 한국어. 한글을 로마자로 바꿔(uroman) 읽기 때문에 억양은 어색할 수 있어요."""

    def __init__(self, model_id: str):
        import torch
        from transformers import AutoTokenizer, VitsModel
        self.torch = torch
        self.model_id = model_id
        self.tok = AutoTokenizer.from_pretrained(model_id)
        self.model = VitsModel.from_pretrained(model_id).eval()
        self.sr = self.model.config.sampling_rate

    def synthesize(self, text: str):
        inputs = self.tok(text, return_tensors="pt")
        with self.torch.no_grad():
            wav = self.model(**inputs).waveform[0].cpu().numpy()
        return wav.astype("float32"), self.sr


class BrowserTTS:
    """서버에서 음성을 만들지 않고, 브라우저의 음성 합성(Web Speech)에 맡겨요."""
    model_id = "browser"

    def synthesize(self, text: str):
        return None


class FakeTTS:
    model_id = "fake-tts"

    def synthesize(self, text: str):
        sr = 16000
        return np.zeros(int(sr * 0.2), dtype="float32"), sr


# ------------------------------------------------------------------ LLM
class ChatLLM:
    """OpenAI 호환 Chat Completions API (Groq, OpenAI, vLLM 등).

    model에 쉼표로 여러 후보를 적으면, 계정에서 쓸 수 없는 모델(404)은 건너뛰고 되는 모델을 써요.
    """

    def __init__(self, api_key: str, base_url: str, model: str):
        self.candidates = [m.strip() for m in model.split(",") if m.strip()]
        self.model_id = self.candidates[0]
        self.client = httpx.Client(base_url=base_url, headers={"Authorization": f"Bearer {api_key}"}, timeout=20)

    def _body(self, model, messages, max_tokens):
        body = {"model": model, "temperature": 0.2, "max_tokens": max_tokens, "messages": messages}
        if "gpt-oss" in model:  # 추론 모델: 생각은 짧게, 답할 토큰은 넉넉히
            body.update(reasoning_effort="low", max_tokens=max_tokens + 400)
        return body

    def chat(self, system: str, user: str, max_tokens: int = 300, history=None) -> str:
        messages = [{"role": "system", "content": system}, *(history or []), {"role": "user", "content": user}]
        order = [self.model_id] + [m for m in self.candidates if m != self.model_id]
        last = None
        for model in order:
            r = self.client.post("/chat/completions", json=self._body(model, messages, max_tokens))
            if r.status_code == 404 and model != order[-1]:
                log.warning("LLM 모델 %s 을(를) 쓸 수 없어 다음 후보로 넘어가요", model)
                last = r
                continue
            r.raise_for_status()
            if model != self.model_id:
                log.info("LLM 모델을 %s 로 바꿨어요", model)
                self.model_id = model
            content = (r.json()["choices"][0]["message"].get("content") or "").strip()
            if not content:
                raise ValueError("LLM이 빈 답을 보냈어요")
            return content
        last.raise_for_status()

    def chat_tools(self, messages: list, tools: list, max_tokens: int = 300) -> dict:
        """도구를 줄 수 있는 대화. 돌려주는 값은 assistant 메시지 그대로예요 (content 또는 tool_calls)."""
        body = self._body(self.model_id, messages, max_tokens)
        body.update(tools=tools, tool_choice="auto")
        r = self.client.post("/chat/completions", json=body)
        r.raise_for_status()
        msg = r.json()["choices"][0]["message"]
        return {"role": "assistant", "content": msg.get("content") or "", "tool_calls": msg.get("tool_calls") or []}

    def list_models(self) -> list[str]:
        r = self.client.get("/models")
        r.raise_for_status()
        return sorted(m["id"] for m in r.json().get("data", []))


# ------------------------------------------------------------------ 임베딩 (의미 검색)
class BgeEmbedder:
    """bge-m3 dense 임베딩: [CLS] 벡터를 정규화. 문장 뜻이 비슷하면 코사인 유사도가 높아요."""

    def __init__(self, model_id: str):
        import torch
        from transformers import AutoModel, AutoTokenizer
        self.torch = torch
        self.model_id = model_id
        self.tok = AutoTokenizer.from_pretrained(model_id)
        self.model = AutoModel.from_pretrained(model_id).eval()

    def encode(self, texts: list[str]) -> np.ndarray:
        with self.torch.no_grad():
            batch = self.tok(texts, padding=True, truncation=True, max_length=256, return_tensors="pt")
            cls = self.model(**batch).last_hidden_state[:, 0]
            cls = self.torch.nn.functional.normalize(cls, dim=-1)
        return cls.cpu().numpy()


class FakeEmbedder:
    """테스트용: 글자 2-gram을 해시해서 만든 벡터. 진짜 모델 없이 결합 로직을 검증해요."""
    model_id = "fake-embed"

    def encode(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), 256), dtype="float32")
        for i, t in enumerate(texts):
            t = t.replace(" ", "")
            for a, b in zip(t, t[1:]):
                out[i, (ord(a) * 31 + ord(b)) % 256] += 1
        n = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(n == 0, 1, n)


# ------------------------------------------------------------------ 생성 (한 번만 로드)
@lru_cache
def get_stt():
    return FakeSTT() if config.FAKE_MODELS else WhisperSTT(config.STT_MODEL)


@lru_cache
def get_tts():
    if config.FAKE_MODELS:
        return FakeTTS()
    if config.TTS_BACKEND == "mms":
        try:
            return MmsTTS(config.TTS_MODEL)
        except Exception as e:  # 모델을 못 받으면 브라우저 음성으로 대신
            log.warning("MMS-TTS 로드 실패, 브라우저 음성으로 대체: %s", e)
    return BrowserTTS()


@lru_cache
def get_llm():
    if config.FAKE_MODELS or not config.LLM_API_KEY:
        return None
    return ChatLLM(config.LLM_API_KEY, config.LLM_BASE_URL, config.LLM_MODEL)


@lru_cache
def get_embedder():
    if config.RETRIEVER != "hybrid":
        return None
    return FakeEmbedder() if config.FAKE_MODELS else BgeEmbedder(config.EMBED_MODEL)
