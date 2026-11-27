import shutil
import subprocess

import numpy as np
import pytest

from app import audio


def tone(freq, sec=1.0, sr=16000):
    t = np.arange(int(sr * sec)) / sr
    return (0.5 * np.sin(2 * np.pi * freq * t)).astype("float32")


def rms(x):
    return float(np.sqrt(np.mean(x[2000:-2000] ** 2)))


def test_telephone_keeps_voice_band_and_cuts_highs():
    assert rms(audio.telephone(tone(1000))) > 0.3  # 1kHz(말소리 대역)는 남고
    assert rms(audio.telephone(tone(5000))) < 0.01  # 5kHz는 사라짐
    assert len(audio.telephone(tone(1000))) == 16000  # 길이는 그대로 16kHz


def test_load_wav_resamples_to_16k():
    wav = audio.to_wav_bytes(tone(440, sr=44100), 44100)
    x = audio.load_audio(wav)
    assert abs(len(x) - 16000) < 10


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg 없음")
def test_load_webm_from_browser(tmp_path):
    src = tmp_path / "a.wav"
    src.write_bytes(audio.to_wav_bytes(tone(440), 16000))
    dst = tmp_path / "a.webm"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(src), "-c:a", "libopus", str(dst)], check=True)
    x = audio.load_audio(dst.read_bytes())
    assert abs(audio.duration_sec(x) - 1.0) < 0.1


def test_bad_audio_raises():
    with pytest.raises(audio.AudioError):
        audio.load_audio(b"")
    with pytest.raises(audio.AudioError):
        audio.load_audio(b"not audio at all" * 10)
