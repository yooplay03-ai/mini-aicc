"""콜봇 두뇌: FAQ 검색 + (있으면) LLM으로 전화 말투 다듬기 + 상담사 연결 판단."""
import json
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from . import config, tools

log = logging.getLogger("aicc.bot")


def describe_error(e: Exception) -> str:
    """LLM 오류를 사람이 읽을 수 있게. 키 같은 비밀은 넣지 않아요."""
    resp = getattr(e, "response", None)
    if resp is not None:
        hint = {401: "API 키가 틀렸어요", 403: "접근이 막혔어요", 404: "모델 이름이 없어요",
                429: "요청이 너무 많아요(무료 한도)"}.get(resp.status_code, "")
        try:
            detail = resp.json().get("error", {}).get("message", "")[:120]
        except Exception:
            detail = resp.text[:120]
        return f"HTTP {resp.status_code} {hint} {detail}".strip()
    return f"{type(e).__name__}: {str(e)[:120]}"

HANDOFF_WORDS = ("상담사", "상담원", "사람이랑", "사람 바꿔", "직원", "연결해")
END_WORDS = ("끊을게", "됐어요", "됐습니다", "없어요", "없습니다", "고마워", "감사합니다")


# 어떤 문의에나 붙는 말끝·추임새. 이게 점수를 부풀리면 엉뚱한 FAQ로 답하게 돼요.
FILLER = re.compile(
    r"(받고\s*싶어요|하고\s*싶어요|싶어요|싶은데요?|주세요|해\s*줘요?|할\s*수\s*있나요|수\s*있나요|있나요|"
    r"하려고요|인데요|는데요|거든요|어떻게|돼요|되나요|좀|그|저기|어|음|네|요)(?=\s|$|[.?!,])"
)


def normalize(text: str) -> str:
    text = re.sub(r"[?.!,~…]+", " ", text)  # 문장부호 먼저 지우기 (받아쓰기는 물음표를 붙이기도 해요)
    return re.sub(r"\s+", " ", FILLER.sub(" ", text)).strip()


class FaqIndex:
    """FAQ 검색.

    - tfidf: 글자 2~3개 단위 키워드 검색. 받아쓰기 오타나 띄어쓰기 차이에 강해요.
    - hybrid: 여기에 bge-m3 의미 검색을 섞어요. "돈 돌려받고 싶어요"처럼 키워드가 안 겹쳐도 뜻으로 찾아요.
    """

    def __init__(self, items):
        self.items = items
        docs = [normalize(f"{it['question']} {it['keywords']}") for it in items]
        self.vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 3))
        self.matrix = self.vec.fit_transform(docs)
        self.embedder = None
        self.dense = None
        self.dense_weight = 0.0
        self.min_score = config.FAQ_MIN_SCORE

    def enable_dense(self, embedder, weight=None, min_score=None):
        """의미 검색 켜기. FAQ 문장 임베딩은 한 번만 계산해 둬요."""
        self.embedder = embedder
        self.dense = embedder.encode([f"{it['question']} {it['keywords']}" for it in self.items])
        self.dense_weight = config.DENSE_WEIGHT if weight is None else weight
        self.min_score = config.HYBRID_MIN_SCORE if min_score is None else min_score

    @classmethod
    def load(cls, path=config.FAQ_PATH):
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    def scores(self, text: str):
        """FAQ마다 (최종 점수, 키워드 점수, 의미 점수)."""
        lex = cosine_similarity(self.vec.transform([normalize(text)]), self.matrix)[0]
        if self.dense is None:
            return lex, lex, None
        sem = self.dense @ self.embedder.encode([text])[0]
        w = self.dense_weight
        return w * sem + (1 - w) * lex, lex, sem

    def search(self, text: str, k: int = 2):
        final, _, _ = self.scores(text)
        order = final.argsort()[::-1][:k]
        return [(self.items[i], float(final[i])) for i in order]

    def score_of(self, text: str, item_id: str) -> float:
        final, _, _ = self.scores(text)
        return float(final[next(i for i, it in enumerate(self.items) if it["id"] == item_id)])


@dataclass
class Tenant:
    """고객사 하나. AICC는 고객사마다 회사명, FAQ, 안내 문구가 달라요."""
    key: str
    company: str
    faq: FaqIndex
    examples: str = "궁금하신 내용을"
    tools: tuple = ()  # 이 고객사에서 콜봇이 부를 수 있는 업무 도구 (예: 주문 조회)


def load_tenants(path=config.TENANTS_PATH) -> dict[str, Tenant]:
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)
    return {k: Tenant(k, v["company"], FaqIndex.load(path.parent / v["faq"]), v.get("examples", "궁금하신 내용을"),
                      tuple(v.get("tools", [])))
            for k, v in spec.items()}


@dataclass
class Session:
    id: str
    tenant: Tenant = None
    misses: int = 0
    ended: bool = False
    topic: dict | None = None  # 직전에 답한 FAQ (이어지는 질문용)
    topic_text: str = ""
    turns: list = field(default_factory=list)
    order_pending: bool = False  # 주문번호를 물어보고 기다리는 중
    order_misses: int = 0
    created: float = field(default_factory=time.time)


PHONE_STYLE = (
    "너는 {company} 전화 상담 콜봇이야. 고객이 귀로 듣는 답변이니 두 문장 이내로, 존댓말로, "
    "목록이나 기호 없이 말해. FAQ 답변 전체를 읽지 말고 고객이 물은 것에만 답해 "
    "(예: 금액을 물으면 금액만, 기간을 물으면 기간만). 앞선 대화를 이어서 묻는 말이면 그 주제로 이해해. "
    "아래 FAQ 내용 안에서만 답하고, FAQ에 없는 내용이면 모른다고 말한 뒤 상담사 연결을 권해. 지어내지 마. "
    "'더 궁금한 점 있으신가요' 같은 마무리 인사는 붙이지 마. 시스템이 따로 붙여."
)

ORDER_STYLE = (
    "너는 {company} 전화 상담 콜봇이야. 고객이 주문이나 배송 상태를 물으면 lookup_order 도구로 조회해. "
    "도구 결과에 있는 내용만 두 문장 이내로, 존댓말로, 목록이나 기호 없이 말해. 결과에 없는 날짜나 위치는 지어내지 마. "
    "'더 궁금한 점 있으신가요' 같은 마무리 인사는 붙이지 마. 시스템이 따로 붙여."
)

# LLM이 그래도 붙인 마무리 문장 (시스템이 붙이는 것과 겹치지 않게 지워요)
CLOSING = re.compile(r"\s*[^.!?。]*(궁금하신|궁금한|문의 사항|문의사항|추가 문의|필요하신 점|필요하신 경우|필요하시면|언제든)[^.!?。]*(알려|말씀|있으|주세요|바랍니다|연락)[^.!?。]*[.!?。]?\s*$")


def strip_closing(text: str) -> str:
    out = CLOSING.sub("", text).strip()
    return out or text.strip()

FOLLOWUP_WORDS = ("그럼", "그러면", "그거", "그건", "그것", "그게", "이거", "이건", "아까", "거기", "그때")


# 이어지는 질문이 묻는 것: 금액, 기간, 방법 등
ASK_WORDS = ("얼마", "비용", "금액", "가격", "언제", "며칠", "기간", "까지", "어떻게", "방법", "어디", "수수료", "몇", "왜")


def looks_like_followup(text: str) -> bool:
    """'그럼 비용은요?', '언제까지요?'처럼 앞 대화에 기대는 질문.

    짧거나 '그거·그럼'으로 시작하는 것만으로는 부족해요. '대출이요'처럼 새 주제일 수도 있어서,
    금액·기간·방법처럼 무언가를 묻는 말이 있어야 앞 주제와 이어 붙여요.
    """
    anaphora = any(text.startswith(w) or f" {w}" in text for w in FOLLOWUP_WORDS) or len(normalize(text)) <= 8
    return anaphora and any(w in text for w in ASK_WORDS)


class CallBot:
    def __init__(self, tenants, llm=None):
        if isinstance(tenants, FaqIndex):  # FAQ 하나만 줘도 동작 (기본 고객사)
            tenants = {"card": Tenant("card", config.COMPANY, tenants, "분실 신고, 결제일 변경처럼")}
        self.tenants: dict[str, Tenant] = tenants
        self.default = next(iter(tenants))
        self.llm = llm
        self.sessions: dict[str, Session] = {}
        self.lock = threading.Lock()

    # ---------------------------------------------------------- 세션
    def start(self, tenant: str | None = None) -> tuple[Session, str]:
        t = self.tenants.get(tenant or self.default)
        if t is None:
            raise KeyError(tenant)
        s = Session(id=uuid.uuid4().hex[:12], tenant=t)
        with self.lock:
            if len(self.sessions) > 1000:  # 오래된 세션 정리
                for sid in sorted(self.sessions, key=lambda k: self.sessions[k].created)[:500]:
                    del self.sessions[sid]
            self.sessions[s.id] = s
        greeting = f"안녕하세요, {t.company} AI 상담봇입니다. 무엇을 도와드릴까요?"
        s.turns.append({"role": "bot", "text": greeting})
        return s, greeting

    def get(self, sid: str) -> Session | None:
        return self.sessions.get(sid)

    # ---------------------------------------------------------- 한 턴
    def reply(self, s: Session, user_text: str) -> dict:
        text = re.sub(r"\s+", " ", user_text).strip()
        s.turns.append({"role": "user", "text": text})
        result = self._decide(s, text)
        s.turns.append({"role": "bot", "text": result["reply"], "intent": result["intent"]})
        if result["intent"] in ("handoff", "end"):
            s.ended = True
        return result

    def _decide(self, s: Session, text: str) -> dict:
        base = {"faq_id": None, "score": 0.0, "suggest_handoff": False, "followup": False, "llm": None}
        if not text:
            return self._miss(s, base)
        if any(w in text for w in HANDOFF_WORDS):
            return {**base, "intent": "handoff", "reply": "네, 상담사에게 연결해 드리겠습니다. 잠시만 기다려 주세요."}
        if any(w in text for w in END_WORDS) and len(text) < 15:
            return {**base, "intent": "end", "reply": f"이용해 주셔서 감사합니다. {s.tenant.company}였습니다."}

        if "lookup_order" in s.tenant.tools:
            order = self._order_turn(s, text, base)
            if order:
                return order

        faq = s.tenant.faq
        hits = faq.search(text)
        followup = False
        # 앞 주제에 기대는 짧은 질문이면, 앞 질문과 합쳐서 다시 찾아봐요
        if s.topic and hits[0][1] < faq.min_score + config.FOLLOWUP_MARGIN and looks_like_followup(text):
            joined_text = f"{s.topic_text} {text}"
            topic_score = faq.score_of(joined_text, s.topic["id"])
            if topic_score >= faq.min_score:
                # 이어지는 질문은 '지금 주제'에 대한 질문이에요. "언제까지요?"가 '환불 기간'과 더 비슷해 보여도
                # 앞 주제(반품)가 기준점을 넘으면 앞 주제로 답해요.
                # LLM에도 앞 주제 FAQ만 넘겨요. 비슷한 FAQ(일반 배송비)를 같이 주면 "반품 비용"을 물었는데
                # "배송비 3천 원"으로 답하는 일이 실제로 있었어요.
                hits, followup = [(s.topic, topic_score)], True
        top, score = hits[0]
        if score < faq.min_score:
            return self._miss(s, {**base, "score": round(score, 3)})
        # "그거 배송비는요?"처럼 앞 주제를 가리키지만 새 FAQ가 더 확실할 때는, 앞 주제 FAQ도 LLM이 같이 보게 해요
        if not followup and s.topic and looks_like_followup(text) and all(h["id"] != s.topic["id"] for h, _ in hits):
            hits = hits + [(s.topic, faq.min_score)]

        s.misses = 0
        if not followup:
            s.topic, s.topic_text = top, text
        phrased, llm_status = self._phrase(s, text, hits)
        answer = phrased + " 더 궁금하신 점 있으신가요?"
        return {"intent": "faq", "reply": answer, "faq_id": top["id"], "score": round(score, 3),
                "suggest_handoff": bool(top.get("needs_human")), "followup": followup, "llm": llm_status}

    # ---------------------------------------------------------- 주문 조회 (tool calling)
    def _order_turn(self, s: Session, text: str, base: dict) -> dict | None:
        """내 주문 상태를 묻는 말이면 주문 조회 도구로 답해요. 아니면 None (FAQ로 넘어가요).

        "배송 조회는 어떻게 해요?"처럼 방법을 묻는 말은 FAQ가 답하고,
        "주문한 거 어디쯤이에요?"처럼 내 주문을 묻는 말만 도구를 써요.
        """
        order_no = tools.extract_order_no(text)
        asked = tools.wants_order_status(text) or bool(order_no and "주문" in text)
        if not asked and not (s.order_pending and order_no):
            s.order_pending = False  # 번호 대신 다른 질문을 하면 FAQ로
            return None
        if not order_no:
            s.order_pending = True
            return {**base, "intent": "tool_ask",
                    "reply": "주문번호 여섯 자리를 말씀해 주시겠어요? 주문 완료 문자나 마이페이지에서 확인하실 수 있습니다."}

        s.order_pending, s.misses = False, 0
        result, phrased, llm_status = self._lookup_with_tools(s, text, order_no)
        info = {"name": "lookup_order", "order_no": order_no, "found": result["found"]}
        if not result["found"]:
            s.order_misses += 1
            if s.order_misses >= config.MAX_MISSES:
                return {**base, "intent": "handoff", "tool": info, "llm": llm_status,
                        "reply": f"{phrased} 정확한 확인을 위해 상담사에게 연결해 드리겠습니다. 잠시만 기다려 주세요."}
            s.order_pending = True
            return {**base, "intent": "tool_retry", "tool": info, "llm": llm_status,
                    "reply": f"{phrased} 번호를 한 번 더 말씀해 주시겠어요?"}
        s.order_misses = 0
        return {**base, "intent": "tool", "tool": info, "llm": llm_status,
                "reply": phrased + " 더 궁금하신 점 있으신가요?"}

    def _lookup_with_tools(self, s: Session, text: str, order_no: str) -> tuple[dict, str, str | None]:
        """(조회 결과, 답변, LLM 상태). LLM이 있으면 LLM이 도구를 골라 부르고 결과로 답을 써요.

        LLM이 없거나 실패하면 같은 도구를 직접 불러 정해진 문장으로 답해요. 콜은 끊기지 않아요.
        """
        if not (self.llm and hasattr(self.llm, "chat_tools")):
            r = tools.lookup_order(order_no)
            return r, tools.describe_order(r), None
        try:
            msgs = [{"role": "system", "content": ORDER_STYLE.format(company=s.tenant.company)},
                    {"role": "user", "content": f"고객 말: {text}\n(받아쓰기에서 찾은 주문번호: {order_no})"}]
            first = self.llm.chat_tools(msgs, tools.TOOL_SPECS)
            if not first["tool_calls"]:
                raise ValueError("LLM이 도구를 부르지 않았어요")
            msgs.append(first)
            result = None
            for call in first["tool_calls"]:
                name = call["function"]["name"]
                args = json.loads(call["function"].get("arguments") or "{}")
                if name == "lookup_order" and str(args.get("order_no")) != order_no:
                    # LLM이 번호를 잘못 옮겨 적으면 남의 주문을 읽어 줄 수 있어요. 고객이 말한 번호로만 조회해요.
                    log.warning("LLM이 다른 주문번호(%s)로 부르려 해서 %s로 고쳤어요", args.get("order_no"), order_no)
                    args = {"order_no": order_no}
                out = tools.run_tool(name, args)
                if name == "lookup_order":
                    result = out
                msgs.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(out, ensure_ascii=False)})
            if result is None:
                raise ValueError("LLM이 주문 조회 도구를 부르지 않았어요")
            if not result["found"]:
                return result, tools.describe_order(result), "ok"
            final = self.llm.chat_tools(msgs, tools.TOOL_SPECS)
            if not final["content"].strip():
                raise ValueError("LLM이 빈 답을 보냈어요")
            return result, strip_closing(final["content"]), "ok"
        except Exception as e:
            err = describe_error(e)
            log.warning("도구 호출 LLM 실패, 정해진 문장으로 대체: %s", err)
            r = tools.lookup_order(order_no)
            return r, tools.describe_order(r), f"오류 {err}"

    def _miss(self, s: Session, base: dict) -> dict:
        s.misses += 1
        if s.misses >= config.MAX_MISSES:
            return {**base, "intent": "handoff",
                    "reply": "정확히 도와드리기 어려워 상담사에게 연결해 드리겠습니다. 잠시만 기다려 주세요."}
        return {**base, "intent": "retry",
                "reply": f"죄송합니다, 잘 이해하지 못했어요. {s.tenant.examples} 짧게 다시 말씀해 주시겠어요?"}

    def _phrase(self, s: Session, text: str, hits) -> tuple[str, str | None]:
        """(답변, LLM 상태). 상태: None=LLM 없음, 'ok'=LLM이 답함, '오류 ...'=FAQ 원문으로 대체."""
        top = hits[0][0]
        if not self.llm:
            return top["answer"], None
        context = "\n".join(f"- Q: {h['question']} / A: {h['answer']}"
                            for h, sc in hits if sc >= s.tenant.faq.min_score)
        # 방금 들어온 고객 말은 빼고, 그 앞의 최근 대화만 넘겨요
        past = s.turns[:-1][-config.HISTORY_TURNS:]
        history = [{"role": "user" if t["role"] == "user" else "assistant", "content": t["text"]} for t in past]
        try:
            out = self.llm.chat(PHONE_STYLE.format(company=s.tenant.company),
                                f"FAQ:\n{context}\n\n고객 말: {text}", max_tokens=200, history=history)
            return strip_closing(out), "ok"
        except Exception as e:  # LLM 장애 시에도 콜은 끊기지 않게 FAQ 원문으로
            err = describe_error(e)
            log.warning("LLM 실패, FAQ 원문으로 대체: %s", err)
            return top["answer"], f"오류 {err}"
