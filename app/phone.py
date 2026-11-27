"""전화 연동: Asterisk AudioSocket 서버.

Asterisk(오픈소스 교환기)가 SIP 전화를 받으면, 다이얼플랜의 AudioSocket()이 통화 음성을
이 서버로 TCP로 넘겨요. 여기서 말이 끝나는 지점을 찾아(STT) 콜봇에 묻고, 답을 음성(TTS)으로
다시 전화로 흘려보내요.

AudioSocket 메시지 = 종류 1바이트 + 길이 2바이트(빅엔디언) + 내용
  0x00 끊기 · 0x01 통화 ID(UUID 16바이트) · 0x03 키패드(DTMF) · 0x10 음성(8kHz) · 0x11 음성(16kHz) · 0xff 오류
음성은 16비트 리틀엔디언, 모노(slin). 보통 20ms씩 와요. 최신 Asterisk는 통화 코덱에 따라 16kHz(0x11)로도
보내서 둘 다 받아요. 이쪽에서 보내는 음성은 항상 8kHz(0x10)예요.

실행:  python -m app.phone          (기본 포트 9092)
"""
import asyncio
import logging
import time
import uuid

import numpy as np
from scipy.signal import resample_poly

from . import config, models
from .callbot import CallBot, load_tenants

log = logging.getLogger("aicc.phone")

KIND_HANGUP, KIND_UUID, KIND_DTMF, KIND_AUDIO, KIND_AUDIO16, KIND_ERROR = 0x00, 0x01, 0x03, 0x10, 0x11, 0xFF
PHONE_SR = 8000
FRAME_BYTES = 320  # 20ms
FRAME_SEC = 0.02


def pack(kind: int, payload: bytes = b"") -> bytes:
    return bytes([kind]) + len(payload).to_bytes(2, "big") + payload


async def read_msg(reader: asyncio.StreamReader):
    head = await reader.readexactly(3)
    n = int.from_bytes(head[1:3], "big")
    return head[0], (await reader.readexactly(n) if n else b"")


def slin_to_float16k(data: bytes) -> np.ndarray:
    """전화 음성(8kHz int16) → STT 입력(16kHz float32)."""
    x = np.frombuffer(data, dtype="<i2").astype("float32") / 32768
    return resample_poly(x, 2, 1).astype("float32")


def float_to_slin8k(wav: np.ndarray, sr: int) -> bytes:
    """TTS 음성(아무 샘플레이트 float) → 전화 음성(8kHz int16)."""
    g = np.gcd(sr, PHONE_SR)
    x = resample_poly(wav, PHONE_SR // g, sr // g)
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


class Endpointer:
    """에너지 기반 발화 구간 감지(VAD).

    소리가 몇 프레임 이어지면 '말 시작', 그 뒤 정해진 시간 동안 조용하면 '말 끝'으로 보고
    그 구간을 통째로 돌려줘요. 말 시작 직전 소리도 조금 붙여서 첫 음절이 잘리지 않게 해요.
    """

    def __init__(self, threshold=400, start_frames=3, end_silence_ms=700, max_ms=15000, preroll_frames=10):
        self.threshold, self.start_frames = threshold, start_frames
        self.end_frames = end_silence_ms // 20
        self.max_frames = max_ms // 20
        self.preroll_frames = preroll_frames
        self.reset()

    def reset(self):
        self.pre, self.buf, self.loud, self.quiet, self.talking = [], [], 0, 0, False

    def feed(self, frame: bytes) -> bytes | None:
        x = np.frombuffer(frame, dtype="<i2").astype("float32")
        loud = x.size > 0 and float(np.sqrt(np.mean(x * x))) > self.threshold
        if not self.talking:
            self.pre = (self.pre + [frame])[-self.preroll_frames:]
            self.loud = self.loud + 1 if loud else 0
            if self.loud >= self.start_frames:
                self.talking, self.buf, self.quiet = True, list(self.pre), 0
            return None
        self.buf.append(frame)
        self.quiet = 0 if loud else self.quiet + 1
        if self.quiet >= self.end_frames or len(self.buf) >= self.max_frames:
            out = b"".join(self.buf[: len(self.buf) - self.quiet] or self.buf)
            self.reset()
            return out
        return None


class Call:
    """전화 한 통. 듣기(읽기)와 말하기(봇 처리)를 따로 돌려요."""

    def __init__(self, bot: CallBot, stt, tts, tenant: str, reader, writer, pace=True, endpointer=None):
        self.bot, self.stt, self.tts, self.tenant = bot, stt, tts, tenant
        self.reader, self.writer, self.pace = reader, writer, pace
        self.ep = endpointer or Endpointer()
        self.queue: asyncio.Queue = asyncio.Queue()
        self.playing = False
        self.closed = False
        self.call_id = "?"

    async def run(self):
        loop = asyncio.get_running_loop()
        kind, payload = await read_msg(self.reader)
        if kind != KIND_UUID:
            raise ConnectionError(f"첫 메시지가 통화 ID가 아니에요: {kind:#x}")
        self.call_id = str(uuid.UUID(bytes=payload))
        s, greeting = self.bot.start(self.tenant)
        log.info("[%s] 통화 시작 (%s)", self.call_id, s.tenant.company)
        listener = asyncio.create_task(self._listen())
        try:
            await self._say(greeting)
            while not self.closed:
                item = await self.queue.get()
                if item is None:
                    break
                kind, data = item
                t0 = time.perf_counter()
                if kind == "dtmf":
                    text = "상담사 연결해 주세요" if data == "0" else ""
                    stt_ms = 0
                else:
                    text = await loop.run_in_executor(None, self.stt.transcribe, slin_to_float16k(data))
                    stt_ms = round((time.perf_counter() - t0) * 1000)
                result = self.bot.reply(s, text)
                log.info("[%s] 고객: %r → %s(%s) stt=%dms", self.call_id, text, result["intent"], result["faq_id"], stt_ms)
                await self._say(result["reply"])
                if s.ended:
                    await self._hangup()
                    break
        finally:
            listener.cancel()
            self.closed = True
            try:
                self.writer.close()
            except Exception:
                pass
        return s

    async def _listen(self):
        """전화에서 들어오는 소리를 계속 읽어요. 봇이 말하는 동안 들어온 소리는 버려요(끼어들기 없음)."""
        try:
            while True:
                kind, payload = await read_msg(self.reader)
                if kind == KIND_HANGUP:
                    log.info("[%s] 고객이 끊음", self.call_id)
                    break
                if kind == KIND_ERROR:
                    log.warning("[%s] Asterisk 오류 %s", self.call_id, payload.hex())
                    break
                if kind == KIND_DTMF and payload:
                    await self.queue.put(("dtmf", payload.decode(errors="ignore")))
                elif kind in (KIND_AUDIO, KIND_AUDIO16) and not self.playing:
                    if kind == KIND_AUDIO16:  # 16kHz → 8kHz로 맞춰서 같은 방식으로 처리
                        x = np.frombuffer(payload, dtype="<i2").astype("float32")
                        payload = resample_poly(x, 1, 2).astype("<i2").tobytes()
                    utt = self.ep.feed(payload)
                    if utt:
                        await self.queue.put(("speech", utt))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.closed = True
            await self.queue.put(None)

    async def _say(self, text: str):
        loop = asyncio.get_running_loop()
        out = await loop.run_in_executor(None, self.tts.synthesize, text)
        if out is None:
            log.warning("[%s] 전화에는 서버 TTS가 필요해요 (TTS_BACKEND=mms). 음성 없이 넘어가요: %s", self.call_id, text)
            return
        audio = float_to_slin8k(*out)
        self.playing = True
        try:
            for i in range(0, len(audio), FRAME_BYTES):
                if self.closed:
                    break
                self.writer.write(pack(KIND_AUDIO, audio[i:i + FRAME_BYTES]))
                await self.writer.drain()
                if self.pace:  # 실제 재생 속도(20ms)에 맞춰 보내요
                    await asyncio.sleep(FRAME_SEC)
        finally:
            self.ep.reset()  # 봇 목소리 직후의 소리는 새로 듣기 시작
            self.playing = False

    async def _hangup(self):
        self.writer.write(pack(KIND_HANGUP))
        await self.writer.drain()
        log.info("[%s] 통화 종료", self.call_id)


async def serve(host=config.PHONE_HOST, port=config.PHONE_PORT, tenant=config.PHONE_TENANT,
                bot=None, stt=None, tts=None, pace=True, endpointer_factory=Endpointer):
    bot = bot or CallBot(load_tenants(), models.get_llm())
    stt = stt or models.get_stt()
    tts = tts or models.get_tts()

    async def handle(reader, writer):
        try:
            await Call(bot, stt, tts, tenant, reader, writer, pace, endpointer_factory()).run()
        except Exception:
            log.exception("통화 처리 중 오류")

    server = await asyncio.start_server(handle, host, port)
    log.info("AudioSocket 대기 중 %s:%d (고객사 %s)", host, port, tenant)
    return server


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log.info("모델 불러오는 중… (STT %s, TTS %s)", config.STT_MODEL, config.TTS_BACKEND)
    models.get_stt(), models.get_tts()

    async def run():
        server = await serve()
        async with server:
            await server.serve_forever()

    asyncio.run(run())


if __name__ == "__main__":
    main()
