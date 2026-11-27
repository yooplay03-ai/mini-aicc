# 실제 전화로 콜봇 받기 (Asterisk + AudioSocket)

휴대폰 소프트폰 앱으로 전화를 걸면 Asterisk(오픈소스 교환기, PBX)가 받아서 통화 음성을 이 프로젝트로 넘겨요.
아이엘 공고의 **"컨택센터(CTI, IVR, PBX), VoIP(SIP)"** 우대사항과 바로 연결되는 부분이에요.

```
[휴대폰 소프트폰] --SIP/RTP--> [Asterisk PBX] --AudioSocket(TCP 9092)--> [app/phone.py]
                                                                   STT → 콜봇 → TTS
```

> **현재 상태를 솔직하게 적어 두면:** `app/phone.py`는 Asterisk 공식 AudioSocket 규격대로 만들었고,
> 가짜 Asterisk 테스트(`tests/test_phone.py`: 통화 ID, 발화 감지, 답변 음성, 0번 상담사 연결, 끊기, 16kHz 음성)로 검증했어요.
> **실제 Asterisk로는 아직 시험하지 않았어요.** 아래 순서대로 연결해 보고, 나온 문제와 해결 과정을 README에 남기면
> 그게 그대로 면접 이야깃거리가 돼요.

## 1. 준비물

- Ubuntu 서버 1대 (LINUX_DEPLOY.md에서 만든 서버, 또는 Windows의 WSL2 Ubuntu)
- 휴대폰 소프트폰 앱: Linphone, Zoiper 등 무료 SIP 앱
- 서버에 mini-aicc 설치 완료, `.env`에 `TTS_BACKEND=mms` (**전화는 서버가 음성을 만들어야 해서 browser는 안 돼요**)

## 2. Asterisk 설치

```bash
sudo apt update && sudo apt install -y asterisk
asterisk -V                                         # 버전 확인 (AudioSocket은 18 이상에 있어요)
sudo asterisk -rx "module show like audiosocket"    # app_audiosocket이 보이면 OK
```

`app_audiosocket`이 안 보이면 `sudo asterisk -rx "module load app_audiosocket.so"`를 실행해 보세요.
그래도 없으면 그 배포판 패키지에 빠진 거라서, Asterisk 20 이상을 소스로 설치하거나 Docker 이미지를 써야 해요.

## 3. 소프트폰 계정 만들기 (`/etc/asterisk/pjsip.conf` 맨 아래에 추가)

```ini
[transport-udp]
type=transport
protocol=udp
bind=0.0.0.0

[6001]
type=endpoint
context=aicc
disallow=all
allow=ulaw
auth=6001
aors=6001

[6001]
type=auth
auth_type=userpass
username=6001
password=바꿔야하는긴비밀번호

[6001]
type=aor
max_contacts=1
```

## 4. 100번으로 전화하면 콜봇 연결 (`/etc/asterisk/extensions.conf` 맨 아래에 추가)

```ini
[aicc]
exten => 100,1,Answer()
 same => n,Set(UUID=${SHELL(cat /proc/sys/kernel/random/uuid):0:36})
 same => n,AudioSocket(${UUID},127.0.0.1:9092)
 same => n,Hangup()
```

`AudioSocket()`은 자동으로 전화를 받지 않아서 앞에 `Answer()`가 꼭 있어야 하고, 첫 값은 UUID 형식이어야 해요.

```bash
sudo asterisk -rx "core reload"
```

## 5. 콜봇 전화 서버 켜기

```bash
cd ~/mini-aicc && source .venv/bin/activate
set -a && source .env && set +a
PHONE_TENANT=shop python -m app.phone       # 모아몰로 받기 (기본은 card)
```

`AudioSocket 대기 중 0.0.0.0:9092`가 뜨면 준비 완료예요.

## 6. 전화 걸기

1. 소프트폰 앱에 계정을 추가해요. 사용자 `6001`, 비밀번호는 3번에서 정한 것, 도메인은 서버 IP예요.
2. **100**으로 전화를 걸어요. 인사말이 들리면 성공이에요.
3. 말하고 0.7초쯤 조용히 있으면 봇이 답해요. **0번**을 누르면 상담사 연결 안내 후 전화가 끊겨요.

**확인하는 곳**
- 콜봇 로그: `python -m app.phone` 창 (`고객: '...' → faq(...) stt=...ms`)
- Asterisk 로그: `sudo asterisk -rvvv`

## 7. 막히면 볼 것

| 증상 | 확인할 것 |
|---|---|
| 소프트폰 등록 실패 | 서버 방화벽에서 UDP 5060, RTP용 UDP 10000~20000 열기 |
| 전화는 되는데 소리가 없음 | RTP 포트, NAT 설정 (`pjsip.conf`의 `external_media_address`) |
| 인사말이 안 들림 | `.env`의 `TTS_BACKEND=mms` 확인, 콜봇 로그에 "서버 TTS가 필요해요" 경고가 있는지 |
| 봇이 말을 못 알아들음 | 콜봇 로그의 받아쓰기 확인. 주변 소음이 크면 `Endpointer(threshold=...)` 값 올리기 |
| 답이 너무 늦음 | 로그의 `stt=...ms`. CPU면 `STT_MODEL=openai/whisper-base`로 줄이거나 GPU 사용 |

## 아직 없는 것 (다음 단계)

- **끼어들기(barge-in)**: 봇이 말하는 중에 고객이 말을 시작하면 봇이 멈추는 기능이에요. 지금은 봇이 말하는 동안 들어온 소리는 버려요.
- **스트리밍 STT**: 말이 끝나기를 기다리지 않고 말하는 중에 인식하는 방식이에요.
- **상담사 실제 연결**: 지금은 안내 후 끊어요. 실제로는 Asterisk 다이얼플랜에서 상담사 대기열(Queue)로 넘겨요.
