"""가짜 Asterisk(테스트 클라이언트)로 전화 한 통을 처음부터 끝까지 흉내 내요."""
import asyncio
import uuid

import numpy as np

from app import phone
from app.callbot import CallBot, load_tenants
from app.models import FakeSTT, FakeTTS


def frames(sec, amp):
    n = int(phone.PHONE_SR * sec)
    t = np.arange(n) / phone.PHONE_SR
    x = (amp * np.sin(2 * np.pi * 300 * t)).astype("<i2").tobytes()
    return [x[i:i + phone.FRAME_BYTES] for i in range(0, len(x), phone.FRAME_BYTES)]


def test_pack_and_audio_conversions():
    assert phone.pack(phone.KIND_HANGUP) == b"\x00\x00\x00"
    assert phone.pack(phone.KIND_AUDIO, b"ab") == b"\x10\x00\x02ab"
    x = phone.slin_to_float16k(b"".join(frames(0.5, 8000)))
    assert len(x) == 8000 and x.dtype == np.float32  # 0.5초 → 16kHz 8000샘플
    slin = phone.float_to_slin8k(np.zeros(16000, dtype="float32"), 16000)
    assert len(slin) == 16000  # 1초 → 8kHz 8000샘플 × 2바이트


def test_endpointer_finds_one_utterance():
    ep = phone.Endpointer(end_silence_ms=300)
    outs = [ep.feed(f) for f in frames(0.5, 0) + frames(0.6, 8000) + frames(0.5, 0)]
    utts = [o for o in outs if o]
    assert len(utts) == 1
    sec = len(utts[0]) / 2 / phone.PHONE_SR
    assert 0.55 <= sec <= 0.9  # 말한 0.6초 + 앞 여유(최대 0.2초)


def test_endpointer_ignores_silence_and_short_clicks():
    ep = phone.Endpointer()
    assert all(ep.feed(f) is None for f in frames(1.0, 0) + frames(0.04, 8000) + frames(1.0, 0))


async def _receive_until_quiet(reader, quiet=0.3):
    """서버가 보내는 메시지를 조용해질 때까지 모아요."""
    got = []
    while True:
        try:
            got.append(await asyncio.wait_for(phone.read_msg(reader), quiet))
        except asyncio.TimeoutError:
            return got
        if got[-1][0] == phone.KIND_HANGUP:
            return got


def test_full_phone_call():
    async def scenario():
        bot = CallBot(load_tenants())
        stt = FakeSTT(["결제일 바꾸고 싶어요", "상담사 연결해 주세요"])
        server = await phone.serve("127.0.0.1", 0, "card", bot=bot, stt=stt, tts=FakeTTS(), pace=False,
                                   endpointer_factory=lambda: phone.Endpointer(end_silence_ms=200))
        port = server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port)

        writer.write(phone.pack(phone.KIND_UUID, uuid.uuid4().bytes))
        greeting = await _receive_until_quiet(reader)
        assert greeting and all(k == phone.KIND_AUDIO for k, _ in greeting)  # 인사말 음성

        for f in frames(0.6, 8000) + frames(0.4, 0):  # 고객이 한마디 하고 조용해짐
            writer.write(phone.pack(phone.KIND_AUDIO, f))
        await writer.drain()
        answer = await _receive_until_quiet(reader)
        assert answer and answer[0][0] == phone.KIND_AUDIO  # 봇 답변 음성

        for f in frames(0.6, 8000) + frames(0.4, 0):  # "상담사 연결해 주세요"
            writer.write(phone.pack(phone.KIND_AUDIO, f))
        await writer.drain()
        last = await _receive_until_quiet(reader, quiet=1.0)
        assert last[-1][0] == phone.KIND_HANGUP  # 안내 후 전화를 끊어 상담사에게 넘김

        writer.close()
        server.close()
        await server.wait_closed()
        s = next(iter(bot.sessions.values()))
        users = [t["text"] for t in s.turns if t["role"] == "user"]
        assert users == ["결제일 바꾸고 싶어요", "상담사 연결해 주세요"]
        assert [t.get("intent") for t in s.turns if t["role"] == "bot"][1:] == ["faq", "handoff"]

    asyncio.run(scenario())


def test_dtmf_zero_hands_off():
    async def scenario():
        bot = CallBot(load_tenants())
        server = await phone.serve("127.0.0.1", 0, "shop", bot=bot, stt=FakeSTT(), tts=FakeTTS(), pace=False)
        port = server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(phone.pack(phone.KIND_UUID, uuid.uuid4().bytes))
        await _receive_until_quiet(reader)
        writer.write(phone.pack(phone.KIND_DTMF, b"0"))  # 0번 = 상담사
        await writer.drain()
        last = await _receive_until_quiet(reader, quiet=1.0)
        assert last[-1][0] == phone.KIND_HANGUP
        writer.close()
        server.close()
        await server.wait_closed()

    asyncio.run(scenario())


def test_caller_hangup_ends_call_cleanly():
    async def scenario():
        bot = CallBot(load_tenants())
        server = await phone.serve("127.0.0.1", 0, "card", bot=bot, stt=FakeSTT(), tts=FakeTTS(), pace=False)
        port = server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(phone.pack(phone.KIND_UUID, uuid.uuid4().bytes))
        await _receive_until_quiet(reader)
        writer.write(phone.pack(phone.KIND_HANGUP))
        await writer.drain()
        assert await reader.read() == b""  # 서버가 연결을 정리함
        server.close()
        await server.wait_closed()

    asyncio.run(scenario())


def test_accepts_16khz_audio_from_newer_asterisk():
    async def scenario():
        bot = CallBot(load_tenants())
        stt = FakeSTT(["포인트 쓰고 싶어요"])
        server = await phone.serve("127.0.0.1", 0, "shop", bot=bot, stt=stt, tts=FakeTTS(), pace=False,
                                   endpointer_factory=lambda: phone.Endpointer(end_silence_ms=200))
        port = server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(phone.pack(phone.KIND_UUID, uuid.uuid4().bytes))
        await _receive_until_quiet(reader)
        n = 16000  # 16kHz 0.6초 소리 + 0.4초 조용
        t = np.arange(int(n * 0.6)) / n
        loud = (8000 * np.sin(2 * np.pi * 300 * t)).astype("<i2").tobytes() + bytes(int(n * 0.4) * 2)
        for i in range(0, len(loud), 640):  # 16kHz 20ms = 640바이트
            writer.write(phone.pack(phone.KIND_AUDIO16, loud[i:i + 640]))
        await writer.drain()
        answer = await _receive_until_quiet(reader)
        assert answer and answer[0][0] == phone.KIND_AUDIO
        writer.close()
        server.close()
        await server.wait_closed()
        s = next(iter(bot.sessions.values()))
        assert [t["text"] for t in s.turns if t["role"] == "user"] == ["포인트 쓰고 싶어요"]

    asyncio.run(scenario())
