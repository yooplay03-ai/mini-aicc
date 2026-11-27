# GitHub에 올리고, Hugging Face Spaces로 공개하기

PC를 꺼도 돌아가는 **https 데모 링크**를 무료로 만드는 방법이에요. https라서 휴대폰 마이크도 바로 돼요.
면접관에게는 GitHub 링크(코드)와 Space 링크(데모)를 함께 주면 돼요.

> ⚠️ **API 키는 절대 GitHub에 올리지 마세요.** `.env`는 `.gitignore`에 들어 있어서 자동으로 빠져요.
> 올리기 전에 `git status`로 `.env`가 목록에 없는지 꼭 확인하세요.

---

## 1. GitHub에 올리기 (10분)

1. https://github.com/new 에서 저장소를 만들어요. 이름은 `mini-aicc`, **README 추가는 체크하지 마세요.**
2. Anaconda Prompt에서 프로젝트 폴더로 가서 실행해요.

```bat
cd %USERPROFILE%\mini-aicc\mini-aicc
git init
git add .
git status
```

`git status` 목록에 `.env`가 **없는지** 확인한 뒤 계속해요.

```bat
git commit -m "Mini AICC: AI 콜봇 + 상담 녹취 분석"
git branch -M main
git remote add origin https://github.com/yooplay03-ai/mini-aicc.git
git push -u origin main
```

처음 push할 때 GitHub 로그인 창이 뜨면 로그인하면 돼요.

**나중에 수정한 걸 올릴 때**

```bat
git add .
git commit -m "무엇을 바꿨는지"
git push
```

---

## 2. Hugging Face Space 만들기 (10분 + 빌드 10~15분)

> ⚠️ **2026년 현재 신규 무료 계정은 CPU Space를 실행할 수 없는 경우가 많아요.**
> 올린 뒤 상태가 PAUSED이고 `Quota exceeded for flavor cpu-basic ... limit=0`이 보이면 계정 할당량 문제예요.
> PRO(유료)로 바꾸거나, 내 PC 서버 + Cloudflare 터널로 시연하세요.
> Space를 쓰려면 README 맨 위에 아래 설정 블록을 다시 넣어야 해요.
>
> ```
> ---
> title: Mini AICC
> sdk: docker
> app_port: 8000
> ---
> ```

1. https://huggingface.co/new-space 에 들어가요.
   - Space name: `mini-aicc`
   - SDK: **Docker** → **Blank**
   - Hardware: **CPU basic (무료)**
   - 공개 범위: Public (면접관이 볼 수 있게)
2. 만든 Space의 **Settings → Variables and secrets**에서 값을 넣어요.

| 종류 | 이름 | 값 |
|---|---|---|
| **Secret** | `LLM_API_KEY` | Groq 키 (Secret은 남에게 안 보여요) |
| Variable | `AICC_FAKE` | `0` |
| Variable | `STT_MODEL` | `openai/whisper-small` 또는 내 파인튜닝 모델 ID |
| Variable | `TTS_BACKEND` | `browser` |
| Variable | `RETRIEVER` | `tfidf` (보정 후 `hybrid`로) |

3. 코드를 Space에 올려요. GitHub에 올린 그 폴더에서 실행하면 돼요.

```bat
git remote add space https://huggingface.co/spaces/내아이디/mini-aicc
git push space main
```

비밀번호를 물으면 Hugging Face **Write 토큰**(Colab에서 쓴 것)을 넣으세요.

4. Space 페이지의 **Logs**에서 빌드를 지켜봐요. `모델 준비 완료`가 뜨면 끝이에요.
   주소는 `https://내아이디-mini-aicc.hf.space`이고, 휴대폰에서 바로 열 수 있어요.

**알아둘 점**
- 무료 Space는 이틀 정도 아무도 안 쓰면 잠들어요. 다시 열면 깨어나는 데 몇 분 걸리니, **면접 전에 한 번 열어 두세요.**
- README 맨 위의 `---`로 감싼 부분은 Space 설정이에요. 지우면 Space가 실행되지 않아요.
- 무료 CPU라 한 번 말하면 답이 오기까지 몇 초 걸려요. 화면의 처리 시간(STT/BOT/TTS ms)이 그 근거가 돼요.
