"""원음(16kHz) vs 전화 음질(8kHz 대역)에서 STT 글자 오류율(CER) 비교.

Colab(GPU)에서 실행하는 걸 추천해요:
    !pip -q install "transformers>=4.46,<5" "datasets[audio]>=3.0,<4" evaluate jiwer librosa scipy soundfile
    !python scripts/eval_telephone.py --model 내아이디/whisper-small-ko-meeting --n 200

면접에서 "콜센터 음질에서는 성능이 얼마나 떨어지나요?"에 숫자로 답할 수 있게 해 줘요.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.audio import telephone  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="openai/whisper-small")
    ap.add_argument("--dataset", default="Bingsu/zeroth-korean")
    ap.add_argument("--n", type=int, default=200, help="평가 문장 수")
    ap.add_argument("--out", default="eval_telephone.json")
    args = ap.parse_args()

    import evaluate
    import torch
    from datasets import Audio, load_dataset
    from transformers import pipeline

    device = 0 if torch.cuda.is_available() else -1
    asr = pipeline("automatic-speech-recognition", model=args.model, device=device)
    ds = load_dataset(args.dataset, split="test").select(range(args.n)).cast_column("audio", Audio(sampling_rate=16000))
    cer = evaluate.load("cer")
    gen = {"language": "korean", "task": "transcribe"}

    refs, wide, narrow = [], [], []
    t0 = time.time()
    for i, ex in enumerate(ds):
        x = ex["audio"]["array"].astype("float32")
        refs.append(ex["text"])
        wide.append(asr(x.copy(), generate_kwargs=gen)["text"])
        narrow.append(asr(telephone(x), generate_kwargs=gen)["text"])
        if (i + 1) % 50 == 0:
            print(f"{i + 1}/{args.n} 완료")

    result = {
        "model": args.model,
        "samples": args.n,
        "cer_16k": round(100 * cer.compute(predictions=wide, references=refs), 2),
        "cer_phone_8k": round(100 * cer.compute(predictions=narrow, references=refs), 2),
        "seconds": round(time.time() - t0),
        "examples": [{"ref": r, "16k": w, "8k": n} for r, w, n in list(zip(refs, wide, narrow))[:5]],
    }
    print(f"\n원음 CER {result['cer_16k']}%  →  전화 음질 CER {result['cer_phone_8k']}%")
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("저장:", args.out)


if __name__ == "__main__":
    main()
