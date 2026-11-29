# 📞 Mini AICC: AI 콜봇 + 상담 녹취 분석

컨택센터에 들어가는 AI 기능을 직접 만들고 연동한 포트폴리오 프로젝트예요.
가상의 고객사 두 곳, **모아카드**(카드사 FAQ 15개)와 **모아몰**(쇼핑몰 FAQ 20개)을 하나의 콜봇이 함께 서비스해요.

1. **AI 콜봇**: 말하면 받아쓰고(STT), 고객사 FAQ에서 답을 찾고, LLM이 물은 것만 골라 전화 말투로 답해요(TTS). "그럼 비용은요?" 같은 이어지는 질문도 앞 주제로 이해해요.
2. **상담 녹취 분석**: 녹음을 받아써서 개인정보를 가리고, 상담 유형, 응대 품질(QA), 위험 신호, 요약을 뽑아요.
3. **전화 연동**: Asterisk(PBX)의 AudioSocket으로 실제 SIP 전화를 받을 수 있어요 ([docs/ASTERISK.md](docs/ASTERISK.md)).
4. **업무 도구 호출(tool calling)**: "주문한 거 어디쯤 왔어요?"라고 물으면 주문번호를 받아 주문 조회 도구를 불러 답해요. LLM이 도구를 고르고, 서버는 고객이 말한 번호로만 조회하게 막아요.

## 🎬 시연

| 이어지는 질문 | 엉뚱한 질문 → 상담사 연결 | 녹취 분석 |
|---|---|---|
| <img src="demo/02_followup.png" width="260"> | <img src="demo/03_handoff.png" width="260"> | <img src="demo/04_analysis.png" width="260"> |

▶ [시연 영상 (demo/demo.mp4)](demo/demo.mp4)

`scripts/record_demo.py`가 실제 서버(파인튜닝 Whisper + Groq LLM + 하이브리드 검색)에 브라우저로 접속해
모아몰 콜봇과 대화하고 녹취를 분석하는 장면을 자동으로 찍은 거예요. 대화는 글자로 입력했어요.

```mermaid
flowchart LR
    P([휴대폰 SIP 전화]) --> AST[Asterisk PBX] -->|AudioSocket| PH[app/phone.py<br/>발화 구간 감지]
    W([웹 브라우저 마이크]) --> API[FastAPI]
    PH --> S[STT<br/>Whisper 한국어]
    API --> S
    S --> B{콜봇}
    B -->|고객사별 FAQ 검색<br/>키워드 + bge-m3| F[(모아카드 15 · 모아몰 20)]
    B -->|물은 것만 골라 답하기<br/>최근 대화 포함| L[LLM · Groq]
    B -->|못 알아들음 2회 · 요청 · 0번| H([상담사 연결])
    B --> V[TTS] --> R([음성 응답])
    S --> N[녹취 분석<br/>개인정보 가림 · QA · 위험 신호 · 요약]
```

## 공고 업무와의 연결 (주식회사 아이엘 프로젝트 엔지니어)

| 공고 주요업무·우대사항 | 이 프로젝트에서 한 것 |
|---|---|
| STT·TTS·콜봇 구축 | Whisper STT, TTS, FAQ 검색 + LLM 콜봇을 하나의 서버로 연동, 고객사별 FAQ 분리 |
| 녹취 | 녹취 분석: 개인정보 마스킹, 응대 품질 5개 항목, 해지·민원·보안 위험 감지 |
| PBX·VoIP(SIP) | Asterisk AudioSocket 어댑터: 8/16kHz 음성 수신, 발화 구간 감지, 응답 음성 송출, DTMF 0번 상담사 연결 |
| 설치·연동·테스트 | FastAPI REST API, 단계별 처리 시간 측정, pytest 138개 (가짜 모델과 가짜 Asterisk로 모델·장비 없이 테스트) |
| 유지보수·장애 대응 | LLM 장애 시 FAQ 원문으로 대체, TTS 실패 시 브라우저 음성으로 대체, 모델 사전 로딩으로 프록시 타임아웃 방지 |
| Linux 기본 사용 | Ubuntu 배포 가이드 ([docs/LINUX_DEPLOY.md](docs/LINUX_DEPLOY.md)), Docker, systemd |
| 콜센터 환경 이해 | 전화 음질(8kHz, 300~3400Hz) 시뮬레이션, 인식률 비교 평가 노트북 |
| 업무 시스템 연동 | LLM tool calling으로 주문 조회 API 호출, 도구 실패 시 정해진 문장으로 대체 |

## 바로 실행해보기 (모델 없이, 1분)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m pytest -q                                     # 138 passed
AICC_FAKE=1 uvicorn app.main:app --reload               # Windows: set AICC_FAKE=1 후 uvicorn ...
```

http://localhost:8000 을 열면 돼요. 가짜 모델 모드에서는 음성을 보내면 항상 "카드를 잃어버렸어요"로 인식해요.
예시 질문 버튼이나 입력창으로 대화해 보세요.

## 진짜 모델로 실행하기

```bash
pip install -r requirements.txt
cp .env.example .env          # Windows: copy .env.example .env
```

`.env`를 열어서 값을 넣어요. 서버가 켜질 때 자동으로 읽어요.

- **`LLM_API_KEY`**: Groq 키(https://console.groq.com/keys). 넣으면 FAQ 원문 대신 **물은 것만 골라** 전화 말투로 답해요. 비워두면 FAQ 원문을 읽어요.
- **`STT_MODEL`**: Colab에서 파인튜닝한 내 모델 ID로 바꾸세요.
- **`TTS_BACKEND`**: 웹 데모는 `browser`, 실제 전화는 `mms`예요.
- **`RETRIEVER`**: `scripts/calibrate_retrieval.py`를 돌린 뒤 추천값대로 `hybrid`로 바꿔요.
- **`QA_MODE`**: 응대 품질 판정 방식이에요. `regex`(기본) 또는 `llm`. `python scripts/eval_qa.py --llm`으로 비교해 보고 정하세요.

```bash
uvicorn app.main:app --port 8000
```

화면 위쪽이 ⏳에서 ✅로 바뀌면 준비 완료예요.

## 측정하기

| 무엇을 | 어떻게 | 어디서 |
|---|---|---|
| STT 오류율 (원본 vs 파인튜닝, 원음 vs 전화 음질) | [notebooks/eval_aicc.ipynb](notebooks/eval_aicc.ipynb) | Colab T4 |
| 검색 방식 비교와 기준점 (키워드 vs bge-m3) | `python scripts/calibrate_retrieval.py` | 내 PC |
| 한 턴 처리 시간 | 화면의 STT / BOT / TTS ms, 서버 로그 | 내 PC 또는 Space |

파인튜닝은 [notebooks/train_whisper_ko.ipynb](notebooks/train_whisper_ko.ipynb)로 해요.
학습한 모델: [yoomaismart/whisper-small-ko-meeting](https://huggingface.co/yoomaismart/whisper-small-ko-meeting)
(Whisper-small, Zeroth-Korean 8,000문장, 1,000스텝, Colab T4. 평가는 test 300문장)

## 결과

| 항목 | 값 |
|---|---|
| STT CER 원음 (원본 → 파인튜닝) | **12.96% → 8.81%** (−4.15%p, 오류 약 32% 감소) |
| 검색: 일반 발화 정답 (키워드 → 하이브리드 0.5) | 41/41 → 41/41 |
| 검색: 뜻으로만 맞히기 (키워드 → 하이브리드 0.5) | **4/8 → 6/8** |
| 검색: 범위 밖 질문 거르기 (키워드 → 하이브리드 0.5) | 10/10 → 10/10 |
| 봇 응답 시간 (하이브리드 검색 + Groq `gpt-oss-120b`) | **평균 451ms, 최대 828ms** (텍스트 11턴, `scripts/smoke_test.py`) |
| 응대 품질 판정 정확도, 정규식 (평가셋 12건 × 5항목) | **45/60 (75%)**, 요청 재확인 5/12로 가장 약함 (`scripts/eval_qa.py`) |
| 응대 품질 판정 정확도, LLM (`gpt-oss-120b`) | **54/60 (90%)**, 요청 재확인 5/12 → **12/12**, 본인 확인 10/12 → 7/12 (`--llm`) |
| 자동 점검 (파인튜닝 STT + Groq + 하이브리드 검색) | **14/14 통과**, LLM이 FAQ 답변 8/8 생성 |

**LLM 연결 전후** (모아몰, 같은 대화)

| 고객 | FAQ 원문만 (LLM 없음) | LLM 연결 후 |
|---|---|---|
| 반품하고 싶어요 → **그럼 비용은 얼마예요?** | 반품 절차 전체(3문장)를 다시 읽음 | "반품 시 왕복 배송비 6,000원을 차감하고 환불됩니다." |
| → **언제까지 해야 돼요?** | 반품 절차 전체를 다시 읽음 | "상품을 받으신 날부터 7일 이내에 반품 신청을 해 주세요." |

## API

| 메서드 | 경로 | 하는 일 |
|---|---|---|
| GET | `/health` | 서버, 모델 준비 상태, 검색 방식 |
| GET | `/api/tenants` | 고객사 목록과 FAQ 질문 |
| POST | `/api/stt` | 음성 → 텍스트 (`phone=true`면 전화 음질로) |
| POST | `/api/call/start` | 통화 시작 (`tenant=card` 또는 `shop`) |
| POST | `/api/call/turn` | 한 턴: 음성 또는 텍스트 → 답변, 음성, 의도, 이어지는 질문 여부, 처리 시간 |
| GET | `/api/call/{id}` | 통화 기록 |
| POST | `/api/analyze` | 녹취 → 개인정보 가림, 유형, QA, 위험 신호, 요약 |

자세한 내용은 서버 실행 후 http://localhost:8000/docs 에서 볼 수 있어요.

## 배포

- **내 PC + Cloudflare 터널 (면접 시연용 https 링크)**: 서버를 켜고 `cloudflared tunnel --url http://localhost:8000`
- **Hugging Face Spaces**: [docs/DEPLOY_HF_GITHUB.md](docs/DEPLOY_HF_GITHUB.md) (신규 무료 계정은 CPU 할당량이 0이라 실행되지 않아요. 아래 참고)
- **내 Ubuntu 서버 (systemd, Docker)**: [docs/LINUX_DEPLOY.md](docs/LINUX_DEPLOY.md)
- **실제 전화 (Asterisk)**: [docs/ASTERISK.md](docs/ASTERISK.md)

## 만들면서 고친 문제들

- **엉뚱한 답보다 "다시 말씀해 주세요"가 낫다.** "대출 받고 싶어요"가 '재발급' FAQ로 연결됐어요. "~받고 싶어요" 같은 말끝이 점수를 올렸기 때문이에요. 말끝을 빼고 검색하게 고쳐서 범위 밖 질문이 0점으로 떨어지게 했어요.
- **키워드가 겹치면 엉뚱한 FAQ로 간다.** 쇼핑몰 FAQ를 넣자 "환불하고 싶어요"가 '환불 기간'으로, "사이즈 바꾸고 싶어요"가 '사이즈 추천'으로 갔어요. 키워드를 겹치지 않게 다듬어 발화 30개를 모두 맞췄어요.
- **이어지는 질문을 너무 쉽게 인정하면 새 주제를 놓친다.** 처음엔 짧은 말을 모두 이어지는 질문으로 봐서, 사이즈 교환 이야기 중 "대출 받고 싶어요"에 사이즈 교환 답을 했어요. "얼마, 언제, 어떻게"처럼 무언가를 묻는 말이 있을 때만 앞 주제와 잇도록 바꿨어요.
- **첫 요청이 프록시 타임아웃(100초)에 걸렸다.** Cloudflare 터널로 휴대폰 테스트를 하자, 첫 요청에서 Whisper를 내려받느라 524 오류가 났어요. 서버를 켤 때 모델을 미리 불러오고, 준비 전 요청에는 바로 "준비 중"(503)을 돌려주도록 바꿨어요.
- **LLM 오류가 조용히 숨겨졌다.** 장애 대비로 LLM이 실패하면 FAQ 원문을 읽게 했는데, 오류를 아무 데도 남기지 않아 "연결됐는데 왜 원문만 나오지?" 상태가 됐어요. 오류 원인을 응답·로그·화면에 표시하고 `scripts/check_llm.py`로 따로 점검할 수 있게 했어요.
- **계정에서 쓸 수 없는 모델이었다.** 원인을 표시하자 `HTTP 404 llama-3.3-70b-versatile does not exist`가 보였어요. 문서상 운영 모델이어도 계정마다 다를 수 있어서, 모델 후보 목록을 두고 404면 다음 후보로 자동 전환하게 했어요(현재 `openai/gpt-oss-120b`).
- **자동 점검이 예전 서버를 보고 "통과"라고 했다.** 포트가 이미 쓰이는 중이라 새 서버가 뜨지 않았는데, 점검 스크립트가 예전 서버의 응답을 그대로 믿었어요. LLM 상태가 없는 응답은 "예전 코드"로 판정하도록 고쳤어요.
- **물음표 하나로 이어지는 질문을 놓쳤다.** "언제까지 해야 돼요?"의 물음표 때문에 글자 수 기준을 넘어 앞 주제(반품)를 잃었어요. 검색 전에 문장부호를 지우게 했어요.
- **보정 스크립트의 추천을 그대로 믿지 않았다.** bge-m3 보정 결과, 의미 비중 0.8이 가장 많이 맞혔지만(뜻으로만 8/8) 범위 밖 질문 1개를 놓쳤어요. 콜봇은 엉뚱한 답보다 되묻는 게 나아서, 범위 밖을 모두 거르면서 맞힌 답이 모두 통과하는 0.5를 골랐어요. 스크립트도 이 기준으로 추천하도록 고쳤어요.
- **Colab 학습이 두 번 멈췄다.** 처음엔 최신 PyTorch에서 gradient checkpointing이 "backward a second time" 오류를 냈고(`use_reentrant=False`로 해결), 다음엔 PC가 절전 모드에 들어가 런타임이 초기화돼 1시간 학습이 날아갔어요. 200스텝마다 구글 드라이브에 저장하고 끊기면 이어서 학습하도록 바꿨어요.
- **자동 테스트는 통과했는데 시연 화면에서 틀린 답이 나왔다.** 이어지는 질문 "그럼 비용은 얼마예요?"에 LLM이 반품 비용(6천 원) 대신 일반 배송비(3천 원)로 답했어요. 참고용으로 같이 넘긴 비슷한 FAQ를 LLM이 고른 거예요. 이어지는 질문에는 지금 주제의 FAQ만 넘기도록 고치고 테스트를 추가했어요. LLM 답은 매번 조금씩 달라서, 통과 여부만 보지 않고 실제 답 내용을 눈으로 확인하는 단계가 필요하다는 걸 배웠어요.
- **무료 배포가 막혔다.** Hugging Face Space에 올렸지만 `Quota exceeded for flavor cpu-basic: limit=0`으로 멈췄어요. 2026년 들어 신규 무료 계정의 CPU Space가 제한된 것으로 보여요. 상시 링크 대신 시연 영상과 Cloudflare 터널(내 PC 서버에 임시 https 주소)로 시연하기로 했어요.
- **Windows에서 설치가 안 됐다.** `requirements.txt`의 한글 주석을 pip(23.2)가 cp949로 읽다가 실패했어요. 설정 파일은 ASCII로만 쓰도록 바꿨어요.
- **개인정보는 LLM에 보내기 전에 가린다.** 카드번호, 주민번호, 전화번호를 먼저 마스킹한 뒤 요약을 맡겨요.
- **"배송 조회 어떻게 해요?"와 "제 택배 어디쯤이에요?"는 다른 질문이다.** 앞은 방법을 묻는 말이라 FAQ가 답하고, 뒤는 내 주문을 묻는 말이라 주문 조회 도구를 써요. "배송"이라는 낱말만 보고 도구로 보내면 일반 질문에도 주문번호를 캐물어서, "주문한·시킨·택배·제 주문"처럼 내 주문을 가리키는 말이 있을 때만 도구로 보내요.
- **LLM이 주문번호를 옮겨 적다 틀리면 남의 주문을 읽어 준다.** 도구 인자는 LLM이 채우지만, 서버가 받아쓰기에서 찾은 번호와 대조해 다르면 고객이 말한 번호로 고쳐서 조회해요. 테스트로 고정했어요.
- **정규식 QA는 말의 뜻을 모른다.** 평가셋 12건을 만들어 재 보니 "본인 확인은 생략할게요"도 통과시키고, "해외 결제 차단을 원하시는 거죠?" 같은 재확인은 놓쳤어요(요청 재확인 5/12). 그래서 같은 평가셋으로 LLM 판정과 비교하는 스크립트를 만들었어요.
- **LLM이 틀린 곳을 보니 기준이 애매했다.** LLM 판정은 90%였지만 본인 확인만 7/12로 떨어졌어요. 틀린 5건 중 4건은 상담사가 성함만 물은 경우로, LLM은 "이름만으로는 본인 확인이 아니다"라고 봤어요. 1건은 확인을 요청했지만 고객이 거부한 경우예요. 모델 문제라기보다 정답을 단 제 기준("요청하면 통과")이 정해지지 않았던 거예요. 기준을 먼저 문서로 정하고 정답을 다시 달 예정이에요.

## 한계와 다음 단계

- **실제 Asterisk로는 아직 시험 전이에요.** 규격대로 만들고 가짜 Asterisk로 검증했어요. 실제 통화에서 나온 문제는 여기에 추가할 예정이에요.
- **끼어들기(barge-in)와 스트리밍 STT가 없어요.** 봇이 말하는 동안 고객 말은 버리고, 말이 끝나야 인식해요.
- **화자 구분이 없어요.** 녹취에서 상담사와 고객을 나누면 QA 정확도가 크게 올라가요.
- **전화 음질 CER과 CPU STT 처리 시간은 아직 측정 전이에요.** 평가 노트북([notebooks/eval_aicc.ipynb](notebooks/eval_aicc.ipynb))은 준비돼 있고, 측정하면 결과 표에 추가할 예정이에요.
- **QA 평가셋이 작고 직접 만든 예시예요.** 12건이라 정확도 숫자의 오차가 크고, 평가셋과 LLM 프롬프트를 함께 만들어서 90%는 낙관적인 숫자예요. 이 12건에 맞춰 프롬프트를 고치지 않고, 새로 만든 사례로 다시 잴 예정이에요.
- **주문 조회는 주문번호만으로 해요.** 실서비스라면 본인 확인(성함, 휴대폰 뒷자리)을 거친 뒤에 조회해야 해요.

## 파일 구조

```
app/
  main.py        FastAPI 서버 (API + 화면, 모델 사전 로딩)
  callbot.py     고객사별 FAQ 검색(키워드/하이브리드), 이어지는 질문, 상담사 연결 판단
  phone.py       Asterisk AudioSocket 전화 서버 (발화 구간 감지, 음성 송수신)
  analysis.py    녹취 분석 (개인정보 가림, QA 정규식/LLM 판정, 위험 신호, 요약)
  tools.py       콜봇이 부르는 업무 도구 (주문 조회) + tool calling 명세
  models.py      STT·TTS·LLM·임베딩 백엔드 (진짜 / 가짜 교체 가능)
  audio.py       오디오 변환, 전화 음질 시뮬레이션
  config.py      설정 (.env 자동 로드)
  static/index.html  웹 화면 (고객사 선택, 마이크 콜봇, 예시 질문, 녹취 업로드)
data/
  tenants.json   고객사 목록
  faq.json       모아카드 FAQ 15개
  faq_shop.json  모아몰 FAQ 20개
  orders.json    가짜 주문 4건 (주문 조회 도구용)
  qa_eval.json   응대 품질 평가셋 12건 (항목별 정답)
notebooks/       Colab: 파인튜닝, 성능 측정
scripts/         검색 보정, 전화 음질 평가, QA 판정 비교(eval_qa.py)
tests/           pytest 138개 (cases.py = 평가 발화 모음)
docs/            배포, Linux, Asterisk 가이드
deploy/          systemd 서비스 파일
```
