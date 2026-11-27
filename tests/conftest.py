import os
import sys
from pathlib import Path

os.environ["AICC_FAKE"] = "1"  # 진짜 모델을 받지 않고 테스트
os.environ["AICC_IGNORE_DOTENV"] = "1"  # 내 .env(API 키 등)가 테스트에 섞이지 않게
os.environ["RETRIEVER"] = "tfidf"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def faq():
    from app.callbot import FaqIndex
    return FaqIndex.load()
