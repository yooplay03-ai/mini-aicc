"""오디오 처리: 어떤 형식이든 16kHz 모노로 바꾸고, 전화 음질을 흉내 내요."""
import io
import subprocess

import numpy as np
import soundfile as sf
from scipy.signal import butter, resample_poly, sosfiltfilt

SR = 16000


class AudioError(ValueError):
    pass


def load_audio(data: bytes) -> np.ndarray:
    """wav/flac/ogg는 바로, 브라우저 녹음(webm)이나 mp3·m4a는 ffmpeg로 읽어요."""
    if not data:
        raise AudioError("빈 오디오 파일이에요.")
    try:
        x, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
        x = x.mean(axis=1)
        if sr != SR:
            g = np.gcd(sr, SR)
            x = resample_poly(x, SR // g, sr // g).astype("float32")
        return x
    except Exception:
        pass
    try:
        out = subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", "pipe:0",
             "-f", "f32le", "-ac", "1", "-ar", str(SR), "pipe:1"],
            input=data, capture_output=True, check=True, timeout=120,
        ).stdout
    except FileNotFoundError as e:
        raise AudioError("ffmpeg가 설치되어 있지 않아요. (Windows: winget install ffmpeg / Ubuntu: sudo apt install ffmpeg)") from e
    except subprocess.CalledProcessError as e:
        raise AudioError("오디오 파일을 읽을 수 없어요: " + e.stderr.decode(errors="ignore")[:200]) from e
    x = np.frombuffer(out, dtype="float32").copy()
    if x.size == 0:
        raise AudioError("오디오에 소리가 없어요.")
    return x


def telephone(x: np.ndarray) -> np.ndarray:
    """전화 음질 시뮬레이션: 8kHz로 낮추고 300~3400Hz만 남긴 뒤 다시 16kHz로.

    실제 콜센터 녹취는 이 대역만 담기기 때문에, 이렇게 바꿔서 인식률이
    얼마나 떨어지는지 미리 확인할 수 있어요.
    """
    narrow = resample_poly(x, 1, 2)  # 16k -> 8k
    sos = butter(4, [300, 3400], btype="bandpass", fs=8000, output="sos")
    narrow = sosfiltfilt(sos, narrow)
    return resample_poly(narrow, 2, 1).astype("float32")  # 8k -> 16k (모델 입력용)


def duration_sec(x: np.ndarray) -> float:
    return len(x) / SR


def to_wav_bytes(x: np.ndarray, sr: int) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, x, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()
