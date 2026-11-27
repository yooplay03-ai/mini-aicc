# Linux 서버 배포 가이드 (Ubuntu 22.04 / 24.04)

이 과정을 한 번 직접 해보면 이력서에 **"Linux 서버에 AI 서비스 배포·운영"**이라고 쓸 수 있어요.
명령어마다 무엇을 하는지 적어 뒀으니, 따라 치면서 익히세요.

## 0. 서버 준비

무료로 쓰려면 **Oracle Cloud 무료 티어**(Ampere A1, 메모리 최대 24GB)가 넉넉해요. 다른 클라우드 무료 크레딧도 괜찮아요.
Ubuntu로 VM을 만들고, 보안 규칙(방화벽)에서 **TCP 8000 포트**를 열어 두세요. HTTPS까지 할 거면 80과 443도 열어요.

```bash
ssh -i 내키.key ubuntu@서버IP        # 서버 접속
```

## 1. 기본 패키지 설치

```bash
sudo apt update && sudo apt upgrade -y          # 패키지 목록 갱신 + 업데이트
sudo apt install -y python3-venv python3-pip ffmpeg git   # 파이썬, 오디오 변환기, git
python3 --version && ffmpeg -version | head -1   # 설치 확인
```

## 2. 코드 받기와 가상환경

```bash
git clone https://github.com/yooplay03-ai/mini-aicc.git   # 내 깃허브에 올린 뒤
cd mini-aicc
python3 -m venv .venv && source .venv/bin/activate      # 프로젝트 전용 파이썬 환경
pip install torch --index-url https://download.pytorch.org/whl/cpu   # CPU용 torch (용량 작음)
pip install -r requirements.txt
cp .env.example .env && nano .env                        # 설정 (STT_MODEL, LLM_API_KEY 등)
```

## 3. 먼저 손으로 실행해보기

```bash
set -a && source .env && set +a                         # .env 값을 환경변수로
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

다른 터미널에서 확인해요.

```bash
curl localhost:8000/health
```

첫 요청 때 모델을 내려받느라 1~3분 걸려요. `Ctrl+C`로 끄고 다음 단계로 가요.

## 4. 서비스로 등록 (서버가 재부팅돼도 자동 실행)

```bash
sudo cp deploy/aicc.service /etc/systemd/system/        # 서비스 파일 복사 (경로·사용자명 확인!)
sudo systemctl daemon-reload                             # systemd에 새 서비스 알리기
sudo systemctl enable --now aicc                         # 부팅 시 자동 시작 + 지금 시작
systemctl status aicc                                    # 상태 확인 (active (running)이면 성공)
```

## 5. 운영할 때 자주 쓰는 명령어

| 상황 | 명령어 |
|---|---|
| 로그 실시간 보기 | `journalctl -u aicc -f` |
| 에러만 찾기 | `journalctl -u aicc --since "1 hour ago" \| grep -i error` |
| 콜봇 처리 시간 보기 | `journalctl -u aicc \| grep "call="` |
| 코드 수정 후 재시작 | `git pull && sudo systemctl restart aicc` |
| 포트가 열렸는지 | `ss -tlnp \| grep 8000` |
| 메모리·CPU | `free -h`, `top` |
| 디스크 (모델 캐시가 큼) | `df -h`, `du -sh ~/.cache/huggingface` |

## 6. 마이크를 쓰려면 HTTPS가 필요해요

브라우저는 **HTTPS 주소나 localhost에서만** 마이크를 허용해요. 방법은 두 가지예요.

**간단: SSH 터널 (나만 쓸 때)**

```bash
# 내 컴퓨터에서 실행 → 브라우저로 http://localhost:8000 열기
ssh -i 내키.key -L 8000:localhost:8000 ubuntu@서버IP
```

**공개 데모: Caddy로 HTTPS 자동 발급**

무료 도메인(예: DuckDNS)을 서버 IP에 연결한 뒤 실행해요.

```bash
sudo apt install -y caddy
echo "내도메인.duckdns.org {
  reverse_proxy localhost:8000
}" | sudo tee /etc/caddy/Caddyfile
sudo systemctl restart caddy
```

이러면 `https://내도메인.duckdns.org`로 누구나 접속할 수 있어요.

## Docker로 한 번에 (선택)

```bash
sudo apt install -y docker.io
sudo docker build -t mini-aicc .
sudo docker run -d --name aicc --env-file .env -p 8000:8000 -v aicc-cache:/app/.cache --restart unless-stopped mini-aicc
sudo docker logs -f aicc
```
