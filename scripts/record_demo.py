"""시연 영상을 자동으로 찍어요 (직접 녹화할 필요 없음).

켜져 있는 서버에 브라우저를 띄워 모아몰 콜봇과 대화하고, 녹취 분석까지 보여주는 장면을
영상(mp4)과 스크린샷(png)으로 demo/ 폴더에 저장해요. 대답은 진짜 서버(STT·LLM)가 만들어요.
말소리 대신 글자를 입력해서 대화해요.

처음 한 번만:
    pip install playwright
    python -m playwright install chromium
찍기:
    python scripts/record_demo.py http://localhost:8001
"""
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
OUT = Path(__file__).resolve().parent.parent / "demo"
W, H = 430, 900  # 휴대폰 화면 크기

SCRIPT = [  # (고객이 하는 말, 이 장면 스크린샷 이름 또는 None)
    ("사이즈 바꾸고 싶어요", None),
    ("반품하고 싶어요", None),
    ("그럼 비용은 얼마예요?", "02_followup"),
    ("대출 받고 싶어요", None),
    ("상담사 연결해 주세요", "03_handoff"),
]


def wait_ready(page, timeout=300):
    t0 = time.time()
    while time.time() - t0 < timeout:
        txt = page.inner_text("#health")
        if "✅" in txt or "가짜" in txt:
            return txt
        if "실패" in txt:
            raise SystemExit(f"서버 모델 로드 실패: {txt}")
        time.sleep(2)
    raise SystemExit("서버가 준비되지 않았어요. 서버 창에 '모델 준비 완료'가 떴는지 확인하세요.")


def say(page, text):
    before = page.locator("#log .msg").count()
    page.click("#textIn")
    page.type("#textIn", text, delay=70)  # 사람이 치는 속도로
    page.click("#sendBtn")
    page.wait_for_function(f"document.querySelectorAll('#log .msg').length >= {before + 2}", timeout=60000)
    page.locator("#log").evaluate("el => el.scrollTop = el.scrollHeight")
    page.evaluate("window.scrollTo({top: document.body.scrollHeight, behavior: 'smooth'})")  # 대화가 화면에 보이게
    page.wait_for_timeout(1800)  # 답을 읽을 시간


def main():
    OUT.mkdir(exist_ok=True)
    tmp = OUT / "_video"
    shutil.rmtree(tmp, ignore_errors=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=2, locale="ko-KR",
                                  record_video_dir=str(tmp), record_video_size={"width": W, "height": H})
        page = ctx.new_page()
        print("서버 여는 중:", BASE)
        page.goto(BASE)
        print("모델 상태:", wait_ready(page))
        page.wait_for_timeout(1500)

        page.select_option("#tenant", "shop")
        page.wait_for_timeout(600)
        before = page.locator("#log .msg").count()
        page.click("#startBtn")
        page.wait_for_function(f"document.querySelectorAll('#log .msg').length > {before}", timeout=60000)
        page.wait_for_timeout(1500)
        page.screenshot(path=str(OUT / "01_start.png"))
        page.evaluate("window.scrollTo({top: document.body.scrollHeight, behavior: 'smooth'})")
        page.wait_for_timeout(800)

        for text, shot in SCRIPT:
            print("  고객:", text)
            say(page, text)
            if shot:
                page.locator("#log").evaluate("el => el.scrollTop = el.scrollHeight")
                page.screenshot(path=str(OUT / f"{shot}.png"), full_page=True)

        print("  녹취 분석")
        page.evaluate("window.scrollTo(0, 0)")
        page.click("nav button[data-tab=analyze]")
        page.wait_for_timeout(800)
        page.click("#sampleBtn")
        page.wait_for_timeout(800)
        page.click("#analyzeBtn")
        page.wait_for_selector("#result:not(.hidden)", timeout=90000)
        page.wait_for_timeout(1200)
        page.mouse.wheel(0, 600)
        page.wait_for_timeout(1500)
        page.screenshot(path=str(OUT / "04_analysis.png"), full_page=True)
        page.wait_for_timeout(1000)

        video = page.video.path()
        ctx.close()
        browser.close()

    webm = OUT / "demo.webm"
    shutil.move(video, webm)
    shutil.rmtree(tmp, ignore_errors=True)
    print("\n저장:", webm)

    if shutil.which("ffmpeg"):  # GitHub에 올리기 좋은 mp4로 (10MB 이하)
        mp4 = OUT / "demo.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(webm), "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "28", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4)], check=True)
        print(f"저장: {mp4} ({mp4.stat().st_size / 1e6:.1f}MB)")
    else:
        print("(ffmpeg가 없어서 mp4 변환은 건너뛰었어요. demo.webm도 GitHub에 올릴 수 있어요.)")
    for png in sorted(OUT.glob("*.png")):
        print("스크린샷:", png)


if __name__ == "__main__":
    main()
