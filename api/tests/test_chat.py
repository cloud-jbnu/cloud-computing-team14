import json
import urllib.error

import pytest
from botocore.exceptions import ClientError

import chat

TODAY = "2026-11-22"
ITEMS = [
    {"id": "c1", "category": "contest", "subtype": "해커톤", "source": "GDG", "title": "AI 해커톤", "date": "2026-11-20",
     "deadline": "2026-11-25", "fields": ["ai"], "url": "https://example.com/c1", "summary": ["팀 3~4인", "온라인 접수"]},
    {"id": "c2", "category": "contest", "subtype": "공모전", "source": "예시", "title": "마감 지난 대회", "date": "2026-11-01",
     "deadline": "2026-11-10", "fields": [], "url": "https://example.com/c2"},
    {"id": "u1", "category": "univ", "subtype": "전북대", "source": "전북대 학생과", "title": "장학금 신청 안내", "date": "2026-11-21",
     "fields": [], "url": "https://example.com/u1"},
]

SEARCH_RESPONSE = {
    "candidates": [{
        "content": {"parts": [{"text": "하버드대는 "}, {"text": "12월에 해커톤을 열어요."}]},
        "groundingMetadata": {
            "groundingChunks": [
                {"web": {"uri": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/a", "title": "harvard.edu"}},
                {"web": {"uri": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/a", "title": "중복"}},
                {"web": {"uri": "javascript:alert(1)", "title": "나쁜 주소"}},
                {"retrievedContext": {}},
            ],
            "searchEntryPoint": {"renderedContent": "<div class=\"chip\">harvard hackathon</div>"},
        },
    }],
}


def gemini_text(result):
    """구조화 응답(JSON 문자열)을 담은 Gemini 응답 모양."""
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(result, ensure_ascii=False)}]}}]}


def fake_post(*responses):
    """부를 때마다 responses를 차례로 돌려주고(예외면 던지고), 받은 요청을 calls에 적어 두는 가짜 호출."""
    calls, queue = [], list(responses)

    def post(url, payload, api_key, timeout):
        calls.append({"url": url, "payload": payload, "key": api_key, "timeout": timeout})
        r = queue.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    post.calls = calls
    return post


# ── 입력 정리 ──────────────────────────────────────────────────
def test_clean_message_limits_length():
    assert chat.clean_message("  해커톤 알려줘 ") == "해커톤 알려줘"
    assert chat.clean_message("   ") is None
    assert chat.clean_message("가" * (chat.MAX_MESSAGE + 1)) is None
    assert chat.clean_message(123) is None


def test_clean_history_keeps_recent_valid_turns_starting_with_user():
    raw = [{"role": "model", "text": "인사"}] + [
        {"role": "user" if i % 2 == 0 else "model", "text": f"말 {i}"} for i in range(10)
    ] + [{"role": "system", "text": "무시"}, {"role": "user", "text": ""}, "이상한 값"]
    history = chat.clean_history(raw)
    assert len(history) <= chat.MAX_HISTORY
    assert history[0]["role"] == "user"
    assert all(t["role"] in ("user", "model") and t["text"] for t in history)
    assert history[-1]["text"] == "말 9"
    assert chat.clean_history("문자열") == []


# ── 글 고르기 ──────────────────────────────────────────────────
def test_open_items_drops_past_deadlines_only():
    assert [it["id"] for it in chat.open_items(ITEMS, TODAY)] == ["c1", "u1"]


def test_compact_drops_empty_values_and_joins_summary():
    row = chat.compact(ITEMS[2])
    assert "deadline" not in row and "fields" not in row and "url" not in row
    assert chat.compact(ITEMS[0])["summary"] == "팀 3~4인 온라인 접수"


def test_pick_items_ignores_unknown_and_duplicate_ids():
    picked = chat.pick_items(["u1", "없는 글", "u1", 7, "c1"], ITEMS)
    assert [it["id"] for it in picked] == ["u1", "c1"]
    assert chat.pick_items(None, ITEMS) == []


# ── 1단계: 모아 둔 글로 답하기 ─────────────────────────────────
def test_answer_sends_only_open_items_and_returns_cards():
    post = fake_post(gemini_text({"answer": " 이번 주 마감인 해커톤이 있어요. ", "item_ids": ["c1", "c2"], "need_web_search": False}))
    result = chat.answer("이번 주 마감 해커톤?", [{"role": "user", "text": "안녕"}, {"role": "model", "text": "네"}],
                         ITEMS, "KEY", "gemini-test", today=TODAY, post=post)
    assert result["answer"] == "이번 주 마감인 해커톤이 있어요."
    assert [it["id"] for it in result["items"]] == ["c1"]  # c2는 마감이 지나 목록에 없었으므로 버림
    assert result["need_web_search"] is False

    call = post.calls[0]
    assert "gemini-test" in call["url"] and call["key"] == "KEY"
    contents = call["payload"]["contents"]
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    last = contents[-1]["parts"][0]["text"]
    assert '"c1"' in last and '"c2"' not in last and "질문: 이번 주 마감 해커톤?" in last
    assert TODAY in call["payload"]["systemInstruction"]["parts"][0]["text"]
    assert "tools" not in call["payload"]  # 1단계는 검색하지 않음


def test_prompt_lists_schools_and_users_school():
    payload = chat.build_payload("장학금 공지 있어?", [], ITEMS, TODAY, school="전북대")
    prompt = payload["systemInstruction"]["parts"][0]["text"]
    assert "·".join(chat.SCHOOLS) in prompt
    assert "전북대 학생이다" in prompt
    assert "학교는 모른다" in chat.build_payload("q", [], ITEMS, TODAY)["systemInstruction"]["parts"][0]["text"]
    assert chat.clean_school("전북대") == "전북대"
    assert chat.clean_school("하버드대") is None and chat.clean_school(None) is None


def test_handler_passes_school_to_prompt(handler_env):
    post = handler_env(gemini_text({"answer": "있어요.", "item_ids": ["u1"], "need_web_search": False}))
    call({"message": "장학금 공지 있어?", "school": "전북대"})
    assert "전북대 학생이다" in post.calls[0]["payload"]["systemInstruction"]["parts"][0]["text"]


def test_need_web_search_must_be_true_exactly():
    post = fake_post(gemini_text({"answer": "없어요", "item_ids": [], "need_web_search": "true"}))
    assert chat.answer("하버드", [], ITEMS, "K", "m", today=TODAY, post=post)["need_web_search"] is False


def test_parse_answer_rejects_bad_shape():
    with pytest.raises(chat.ChatError):
        chat.parse_answer(gemini_text({"item_ids": []}))
    with pytest.raises(chat.ChatError):
        chat.parse_answer({"candidates": [{"content": {"parts": [{"text": "JSON 아님"}]}}]})


def test_call_gemini_retries_once_on_429(monkeypatch):
    monkeypatch.setattr(chat.time, "sleep", lambda s: None)
    post = fake_post(urllib.error.HTTPError("u", 429, "too many", None, None), {"ok": 1})
    assert chat.call_gemini({}, "KEY", "m", post=post) == {"ok": 1}
    assert len(post.calls) == 2


def test_call_gemini_does_not_retry_on_400_or_when_retry_off():
    post = fake_post(urllib.error.HTTPError("u", 400, "bad", None, None))
    with pytest.raises(chat.ChatError):
        chat.call_gemini({}, "KEY", "m", post=post)
    post = fake_post(urllib.error.HTTPError("u", 503, "busy", None, None))
    with pytest.raises(chat.ChatError):
        chat.call_gemini({}, "KEY", "m", post=post, retry=False)
    assert len(post.calls) == 1


# ── 2단계: 웹 검색 ─────────────────────────────────────────────
def test_web_search_turns_on_google_search_and_reads_sources():
    post = fake_post(SEARCH_RESPONSE)
    web = chat.web_search("하버드대 해커톤 알려줘", [{"role": "user", "text": "안녕"}], "KEY", "m", today=TODAY, post=post)
    payload = post.calls[0]["payload"]
    assert payload["tools"] == [{"google_search": {}}]
    assert "responseSchema" not in payload["generationConfig"]  # 검색과 JSON 스키마는 같이 쓰지 않음
    assert payload["contents"][-1]["parts"][0]["text"] == "하버드대 해커톤 알려줘"

    assert web["answer"] == "하버드대는 12월에 해커톤을 열어요."
    assert web["sources"] == [{"title": "harvard.edu", "url": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/a"}]
    assert "harvard hackathon" in web["suggestionsHtml"]


def test_parse_search_without_grounding_metadata():
    web = chat.parse_search({"candidates": [{"content": {"parts": [{"text": "답"}]}}]})
    assert web == {"answer": "답", "sources": [], "suggestionsHtml": ""}
    with pytest.raises(chat.ChatError):
        chat.parse_search({"candidates": [{"content": {"parts": [{"text": "  "}]}}]})


# ── 하루 사용량 ────────────────────────────────────────────────
class FakeUsageTable:
    def __init__(self):
        self.counts = {}

    def update_item(self, Key, ExpressionAttributeValues, ConditionExpression=None, **_):
        key = Key["userDay"]
        if ":minus" in ExpressionAttributeValues:
            self.counts[key] = self.counts.get(key, 0) - 1
            return {}
        if self.counts.get(key, 0) >= ExpressionAttributeValues[":limit"]:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")
        self.counts[key] = self.counts.get(key, 0) + 1
        return {"Attributes": {"count": self.counts[key]}}


def test_take_quota_counts_down_per_key():
    table = FakeUsageTable()
    assert chat.take_quota(table, chat.question_key("u", TODAY), 2) == 1
    assert chat.take_quota(table, chat.question_key("u", TODAY), 2) == 0
    assert chat.take_quota(table, chat.question_key("u", TODAY), 2) is None
    assert chat.take_quota(table, chat.question_key("u", "2026-11-23"), 2) == 1   # 다음 날은 새로
    assert chat.take_quota(table, chat.question_key("other", TODAY), 2) == 1      # 다른 사람은 따로


def test_search_quota_per_user_then_global():
    table = FakeUsageTable()
    assert chat.take_search_quota(table, "a", TODAY, per_user=1, per_day=2) is None
    assert "하루 1번" in chat.take_search_quota(table, "a", TODAY, per_user=1, per_day=2)   # a는 다 씀
    assert chat.take_search_quota(table, "b", TODAY, per_user=1, per_day=2) is None
    notice = chat.take_search_quota(table, "c", TODAY, per_user=1, per_day=2)              # 전체 한도 참
    assert "사이트 전체" in notice
    user_c, global_key = chat.search_keys("c", TODAY)
    assert table.counts[user_c] == 0          # 못 쓴 c의 사용자 몫은 되돌림
    assert table.counts[global_key] == 2


# ── 진입점 ─────────────────────────────────────────────────────
def event(body=None, sub="user-sub", discord=None):
    claims = {"sub": sub} if sub else {}
    if discord:
        claims.update({"username": f"Discord_{discord}", "cognito:groups": "[us-east-1_TEST_Discord]"})
    return {"requestContext": {"authorizer": {"jwt": {"claims": claims}}}, "body": json.dumps(body or {})}


class FakeItemsTable:
    def query(self, KeyConditionExpression, **_):
        category = KeyConditionExpression.get_expression()["values"][1]
        return {"Items": [it for it in ITEMS if it["category"] == category]}


@pytest.fixture
def handler_env(monkeypatch):
    """Lambda 환경을 흉내 냅니다: 가짜 DynamoDB와 가짜 Gemini 호출."""
    import boto3

    usage, items = FakeUsageTable(), FakeItemsTable()
    profiles, subs = FakeProfiles(), FakeSubs()

    class FakeDB:
        def Table(self, name):
            return {"usage": usage, "profiles": profiles, "subs": subs}.get(name, items)

    monkeypatch.setattr(boto3, "resource", lambda *_a, **_k: FakeDB())
    monkeypatch.setenv("GEMINI_API_KEY", "KEY")
    monkeypatch.setenv("CHAT_USAGE_TABLE", "usage")
    monkeypatch.setenv("ITEMS_TABLE", "items")
    monkeypatch.setenv("PROFILES_TABLE", "profiles")
    monkeypatch.setenv("SUBSCRIPTIONS_TABLE", "subs")
    monkeypatch.setenv("CHAT_SEARCH_PER_USER", "1")
    monkeypatch.setenv("CHAT_SEARCH_PER_DAY", "10")
    monkeypatch.setattr(chat, "today_kst", lambda: TODAY)
    chat._cache.update(at=0.0, items=[])

    def use(*responses):
        post = fake_post(*responses)
        monkeypatch.setattr(chat, "_post", post)
        return post
    use.usage, use.profiles, use.subs = usage, profiles, subs
    return use


def call(body, **kwargs):
    res = chat.lambda_handler(event(body, **kwargs), None)
    return res["statusCode"], json.loads(res["body"])


class FakeProfiles:
    def __init__(self):
        self.rows, self.broken = {}, False

    def get_item(self, Key):
        if self.broken:
            raise RuntimeError("테이블 없음")
        row = self.rows.get(Key["userId"])
        return {"Item": row} if row else {}


class FakeSubs:
    def __init__(self):
        self.rows = {}

    def query(self, KeyConditionExpression, **_):
        user = KeyConditionExpression.get_expression()["values"][1]
        return {"Items": [{"userId": user, "keyword": k} for k in self.rows.get(user, [])]}


def prompt_of(post):
    return post.calls[0]["payload"]["systemInstruction"]["parts"][0]["text"]


# ── 내 설정 (학생 정보) ────────────────────────────────────────
def test_labels_cover_every_profile_value():
    from user_profile import FIELDS, GRADES
    assert set(chat.FIELD_LABELS) == set(FIELDS) and set(chat.GRADE_LABELS) == set(GRADES)


def test_clean_me_keeps_only_known_values():
    me = chat.clean_me({"school": "하버드대", "grade": "5", "region": "전북", "fields": ["ai", "해킹", "backend"],
                        "keywords": ["해커톤", " ", 3, "x" * 50] + [f"k{i}" for i in range(30)], "requestedSchool": "카이스트"})
    assert me["region"] == "전북" and me["fields"] == ["backend", "ai"]          # 순서는 FIELDS 순
    assert "school" not in me and "grade" not in me and "requestedSchool" not in me
    assert me["keywords"][:2] == ["해커톤", "x" * 30] and len(me["keywords"]) == chat.MAX_KEYWORDS
    assert chat.clean_me(None) == {}


def test_student_info_in_prompt():
    me = {"grade": "2", "region": "전북", "fields": ["ai"], "keywords": ["해커톤"]}
    prompt = chat.build_payload("나한테 맞는 거 추천해 줘", [], ITEMS, TODAY, school="전북대", me=me)["systemInstruction"]["parts"][0]["text"]
    assert "전북대 학생이다" in prompt
    assert "질문한 학생 정보: 학년 2학년 / 사는 지역 전북 / 관심 분야 AI / 알림 받는 키워드 해커톤" in prompt
    assert "학생 정보 쓰는 법" in prompt
    plain = chat.build_payload("q", [], ITEMS, TODAY)["systemInstruction"]["parts"][0]["text"]
    assert "학생 정보 쓰는 법" not in plain and "질문한 학생 정보" not in plain   # 아무것도 모르면 규칙도 빼서 토큰 절약


def test_compact_sends_topic_grades_regions_venue():
    row = chat.compact({"id": "u", "category": "univ", "title": "t", "topic": "scholarship", "grades": ["1"],
                        "regions": ["전북"], "venue": "offline"})
    assert row["topic"] == "scholarship" and row["grades"] == ["1"] and row["regions"] == ["전북"] and row["venue"] == "offline"


def test_handler_uses_saved_profile_and_discord_keywords(handler_env):
    post = handler_env(gemini_text({"answer": "2학년이시라 해커톤을 골랐어요.", "item_ids": ["c1"], "need_web_search": False}))
    handler_env.profiles.rows["user-sub"] = {"userId": "user-sub", "school": "전북대", "grade": "2", "fields": ["ai"]}
    handler_env.subs.rows["123"] = ["해커톤", "AI"]
    status, body = call({"message": "나한테 맞는 거 추천해 줘", "school": "충북대"}, discord="123")
    assert status == 200 and [it["id"] for it in body["items"]] == ["c1"]
    prompt = prompt_of(post)
    assert "전북대 학생이다" in prompt                       # 서버에 저장한 학교가 웹이 보낸 학교보다 먼저
    assert "학년 2학년" in prompt and "관심 분야 AI" in prompt and "알림 받는 키워드 AI, 해커톤" in prompt


def test_handler_email_user_gets_no_keywords(handler_env):
    post = handler_env(gemini_text({"answer": "있어요.", "item_ids": [], "need_web_search": False}))
    handler_env.subs.rows["user-sub"] = ["해커톤"]          # 이메일 사용자는 구독 키가 없음 (sub로 찾지 않음)
    call({"message": "추천해 줘", "school": "전북대"})
    prompt = prompt_of(post)
    assert "전북대 학생이다" in prompt and "키워드" not in prompt.split("학생 정보 쓰는 법")[0].split("글 목록에 있는 학교는")[1]


def test_handler_answers_even_if_profile_unreadable(handler_env):
    post = handler_env(gemini_text({"answer": "있어요.", "item_ids": ["u1"], "need_web_search": False}))
    handler_env.profiles.broken = True
    status, _ = call({"message": "장학금 공지", "school": "전북대"})
    assert status == 200 and "전북대 학생이다" in prompt_of(post)   # 못 읽으면 웹이 보낸 학교로


def test_handler_answers_from_collected_posts_without_search(handler_env):
    post = handler_env(gemini_text({"answer": "해커톤이 있어요.", "item_ids": ["c1"], "need_web_search": False}))
    status, body = call({"message": "해커톤 있어?"})
    assert status == 200
    assert body["answer"] == "해커톤이 있어요." and [it["id"] for it in body["items"]] == ["c1"]
    assert body["web"] is None and body["notice"] is None and body["remaining"] == chat.DAILY_LIMIT - 1
    assert "need_web_search" not in body
    assert len(post.calls) == 1


def test_handler_searches_web_when_needed(handler_env):
    post = handler_env(gemini_text({"answer": "모아 둔 글 중에는 하버드대 글이 없어요.", "item_ids": [], "need_web_search": True}),
                       SEARCH_RESPONSE)
    status, body = call({"message": "하버드대 해커톤 알려줘"})
    assert status == 200
    assert body["web"]["answer"] == "하버드대는 12월에 해커톤을 열어요."
    assert body["web"]["sources"][0]["title"] == "harvard.edu"
    assert body["notice"] is None
    assert post.calls[1]["payload"]["tools"] == [{"google_search": {}}]


def test_handler_skips_search_when_user_limit_used(handler_env):
    handler_env(gemini_text({"answer": "없어요.", "item_ids": [], "need_web_search": True}), SEARCH_RESPONSE,
                gemini_text({"answer": "없어요.", "item_ids": [], "need_web_search": True}))
    assert call({"message": "하버드"})[1]["web"] is not None
    status, body = call({"message": "스탠퍼드"})        # 사용자 한도 1번을 이미 씀 → 검색 안 함
    assert status == 200 and body["web"] is None and "하루 1번" in body["notice"]


def test_handler_keeps_answer_when_search_fails(handler_env):
    handler_env(gemini_text({"answer": "없어요.", "item_ids": [], "need_web_search": True}),
                urllib.error.HTTPError("u", 400, "grounding not allowed", None, None))
    status, body = call({"message": "하버드"})
    assert status == 200 and body["answer"] == "없어요." and body["web"] is None
    assert "웹 검색에 실패" in body["notice"]


def test_handler_search_off_when_limit_zero(handler_env, monkeypatch):
    monkeypatch.setenv("CHAT_SEARCH_PER_DAY", "0")
    post = handler_env(gemini_text({"answer": "없어요.", "item_ids": [], "need_web_search": True}))
    status, body = call({"message": "하버드"})
    assert status == 200 and body["web"] is None and body["notice"] is None and len(post.calls) == 1


def test_handler_requires_login(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "KEY")
    assert chat.lambda_handler({"requestContext": {}}, None)["statusCode"] == 401


def test_handler_without_key_is_503(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert chat.lambda_handler(event({"message": "안녕"}), None)["statusCode"] == 503


def test_handler_rejects_empty_message(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "KEY")
    res = chat.lambda_handler(event({"message": "  "}), None)
    assert res["statusCode"] == 400
    assert "질문" in json.loads(res["body"])["message"]


# ── 글 불러오기: 숨긴 글 빼고 PER_CATEGORY건 채우기 ───────────────
class PagedItemsTable:
    """DynamoDB처럼 Limit건씩 읽고, 숨긴 글은 읽은 뒤에 거르며, 남은 글이 있으면 LastEvaluatedKey를 줍니다."""
    def __init__(self, rows):
        self.rows, self.calls = rows, 0

    def query(self, KeyConditionExpression, Limit, ExclusiveStartKey=None, **_):
        self.calls += 1
        category = KeyConditionExpression.get_expression()["values"][1]
        rows = [r for r in self.rows if r["category"] == category]
        start = ExclusiveStartKey["i"] if ExclusiveStartKey else 0
        page = rows[start:start + Limit]
        res = {"Items": [r for r in page if not r.get("hidden")]}
        if start + Limit < len(rows):
            res["LastEvaluatedKey"] = {"i": start + Limit}
        return res


def test_load_items_skips_hidden_and_fills_up(monkeypatch):
    monkeypatch.setattr(chat, "PER_CATEGORY", 3)
    monkeypatch.setattr(chat, "_cache", {"at": 0.0, "items": []})
    rows = [{"id": f"t{i}", "category": "tech", **({"hidden": True} if i < 2 else {})} for i in range(6)]   # 앞의 2건은 숨김
    table = PagedItemsTable(rows)
    items = chat.load_items(table, now=1000.0)
    assert [it["id"] for it in items] == ["t2", "t3", "t4"]    # 숨긴 글 대신 다음 글로 3건을 채움
