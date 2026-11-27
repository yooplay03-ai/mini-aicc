"""Hugging Face Space에 설정값(Secret/Variable)을 한 번에 넣어요.

내 PC의 .env에서 값을 읽어서 넣기 때문에 키를 복사하거나 화면에 띄울 필요가 없어요.
실행하면 Hugging Face Write 토큰을 물어봐요 (입력해도 화면에 안 보여요).

    python scripts/setup_hf_space.py yoomaismart/mini-aicc
"""
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config  # noqa: E402  (.env를 읽어요)

repo_id = sys.argv[1] if len(sys.argv) > 1 else "yoomaismart/mini-aicc"

VARIABLES = {
    "AICC_FAKE": "0",
    "STT_MODEL": config.STT_MODEL,
    "LLM_MODEL": os.getenv("LLM_MODEL", "openai/gpt-oss-120b").split(",")[0].strip(),
    "TTS_BACKEND": "browser",
    "RETRIEVER": config.RETRIEVER,
    "DENSE_WEIGHT": str(config.DENSE_WEIGHT),
    "HYBRID_MIN_SCORE": str(config.HYBRID_MIN_SCORE),
}


def main():
    if not config.LLM_API_KEY:
        print("❌ .env에 LLM_API_KEY가 없어요. 먼저 .env에 Groq 키를 넣으세요.")
        sys.exit(1)
    from huggingface_hub import HfApi

    token = os.getenv("HF_TOKEN", "").strip()
    if not token:
        token = getpass.getpass("Hugging Face Write 토큰 (hf_로 시작, 입력해도 안 보여요): ").strip()
    if not token.startswith("hf_"):
        # Windows 명령창은 안 보이는 입력칸에 붙여넣기가 안 될 때가 있어요 → 보이는 칸으로 다시
        print(f"(토큰이 제대로 안 들어왔어요: 길이 {len(token)}) 이번엔 보이는 칸에 붙여넣으세요. 마우스 오른쪽 클릭 = 붙여넣기")
        token = input("Hugging Face Write 토큰: ").strip()
    if not token.startswith("hf_"):
        print("❌ 토큰은 hf_로 시작해야 해요. https://huggingface.co/settings/tokens 에서 Write 토큰을 복사하세요.")
        sys.exit(1)
    api = HfApi(token=token)
    try:
        who = api.whoami()["name"]
    except Exception as e:
        print(f"❌ 토큰 확인 실패: {type(e).__name__}. 토큰이 잘렸거나 삭제된 토큰일 수 있어요. 새 Write 토큰으로 다시 해 보세요.")
        sys.exit(1)
    print(f"로그인: {who} → Space {repo_id}")

    api.add_space_secret(repo_id, "LLM_API_KEY", config.LLM_API_KEY, description="Groq API key")
    print("  🔒 Secret LLM_API_KEY 저장 (값은 표시하지 않아요)")
    for k, v in VARIABLES.items():
        api.add_space_variable(repo_id, k, v)
        print(f"  ✅ {k} = {v}")
    print(f"\n완료! 설정이 바뀌면 Space가 자동으로 다시 시작돼요: https://huggingface.co/spaces/{repo_id}")


if __name__ == "__main__":
    main()
