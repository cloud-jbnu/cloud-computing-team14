"""전체 파이프라인 통합 테스트.

  디스코드 명령어 ─▶ bot Lambda ─┐
  웹 키워드 알림 ─▶ me Lambda ──┴▶ 구독 테이블 ─┐
  크롤러 Lambda ─▶ 글 테이블 ─▶ items Lambda(웹)  ├▶ 디스코드 채널 게시 · 구독 DM
                └──────────────────────────────┘

영역마다 따로 있는 테스트는 각자의 코드만 봅니다. 여기서는 Lambda 4개를 infra/template.yaml대로 만든
테이블에 붙여, 한쪽에서 쓴 것을 다른 쪽이 읽을 수 있는지 봅니다.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import harness

KST = timezone(timedelta(hours=9))
TODAY = datetime.now(KST).strftime("%Y-%m-%d")
OLD = (datetime.now(KST) - timedelta(days=10)).strftime("%Y-%m-%d")

MINSU, JIWOO, BLOCKED = "100000000000000001", "100000000000000002", "100000000000000003"


def item(id, category, subtype, title, date=TODAY, **over):
    return {"id": id, "category": category, "subtype": subtype, "source": f"{subtype} 출처", "title": title,
            "fields": [], "date": date, "url": f"https://example.com/{id}", **over}


class Site:
    """수집기 흉내. posts를 바꾸면 사이트에 새 글이 올라온 것입니다."""
    def __init__(self, *posts):
        self.posts = list(posts)
        self.body_requests = []

    def fetch(self):
        return [dict(p) for p in self.posts]

    def fetch_body(self, it):
        self.body_requests.append(it["id"])
        return "본문 내용"


@pytest.fixture
def stack():
    discord = harness.FakeDiscord(
        channels=("전북대", "취업", "공모전", "트렌드"),          # 충북대 채널은 아직 안 만든 서버
        roles=("@everyone", "운영진", "알림-해커톤"),
        dm_blocked={BLOCKED},
    )
    with harness.Stack(discord) as stack:
        stack.lambdas["handler"].BODY_PAUSE = 0
        yield stack


def test_whole_pipeline(stack, monkeypatch):
    handler, discord = stack.lambdas["handler"], stack.discord
    jbnu = Site(item("jbnu-1", "univ", "전북대", "2학기 기말고사 일정 안내"))
    cbnu = Site(item("cbnu-1", "univ", "충북대", "도서관 휴관 안내"))
    devevent = Site(item("devevent-1", "contest", "해커톤", "가을 해커톤 참가자 모집", deadline=TODAY))
    monkeypatch.setattr(handler, "SOURCES", [jbnu, cbnu, devevent])

    # ── 1. 구독: 디스코드와 웹에서 넣은 키워드가 한 목록이 된다 ──────────
    assert "구독을 시작했어요" in stack.bot("구독", MINSU, "해커톤")
    status, res = stack.web("PUT", "/me/subscriptions", discord_user=MINSU, body={"keyword": "장학금"})
    assert (status, res) == (200, {"userId": MINSU, "keywords": ["장학금", "해커톤"]})   # 봇에서 넣은 것도 웹에 보임
    assert "`장학금`, `해커톤`" in stack.bot("목록", MINSU)                                # 웹에서 넣은 것도 봇에 보임
    stack.web("PUT", "/me/subscriptions", discord_user=JIWOO, body={"keyword": "인턴"})
    stack.bot("구독", BLOCKED, "인턴")
    assert sorted((r["userId"], r["keyword"]) for r in stack.scan("SubscriptionsTable")) == [
        (MINSU, "장학금"), (MINSU, "해커톤"), (JIWOO, "인턴"), (BLOCKED, "인턴")]
    # 이메일로 로그인한 사용자는 DM을 받을 수 없으므로 구독 API를 못 쓴다
    assert stack.web("GET", "/me/subscriptions", email_user="someone@example.com")[0] == 403

    # ── 2. 첫 실행(처음 배포): 이미 있던 글은 저장만 하고 알리지 않는다 ──
    stats = stack.crawl()
    assert (stats["collected"], stats["new"], stats["saved"], stats["quiet"]) == (3, 3, 3, 3)
    assert stats["summarized"] == 3
    assert discord.channel_messages == [] and discord.dms == []
    status, res = stack.web("GET", "/items")
    assert status == 200 and {it["id"] for it in res["items"]} == {"jbnu-1", "cbnu-1", "devevent-1"}
    assert all(it["summary"] and it["fields"] == ["ai"] for it in res["items"])   # 요약·분야 태그가 웹까지 감

    # ── 3. 새 글이 올라옴: 저장 → 채널 게시 → 구독자 DM ────────────────
    jbnu.posts += [
        item("jbnu-2", "univ", "전북대", "[학생과] 국가장학금 2차 신청 안내"),
        item("jbnu-3", "univ", "전북대", "지난 학기 장학금 수혜 내역", date=OLD),      # 게시일이 오래됨 → 저장만
    ]
    cbnu.posts.append(item("cbnu-2", "univ", "충북대", "충북대 해커톤 설명회"))         # 채널이 없는 학교
    devevent.posts.append(item("devevent-2", "contest", "해커톤", "겨울 오픈소스 해커톤 @everyone", deadline=TODAY))
    jumpit = Site(item("jumpit-1", "jobs", "인턴", "백엔드 인턴 채용"))                 # 나중에 붙인 사이트 → 밀린 글
    handler.SOURCES.append(jumpit)

    stats = stack.crawl()
    assert (stats["collected"], stats["existing"], stats["new"], stats["saved"], stats["quiet"]) == (8, 3, 5, 5, 1)
    assert stats["channels"] == {"posted": 2, "messages": 2, "noChannel": 1, "failed": 0}
    assert stats["notify"] == {"users": 1, "sent": 1, "failed": 0, "queued": 0, "off": 0}

    posts = {name: message for name, message in discord.channel_messages}
    assert set(posts) == {"전북대", "공모전"}
    assert [e["title"] for e in posts["전북대"]["embeds"]] == ["\\[학생과\\] 국가장학금 2차 신청 안내"]
    assert posts["전북대"]["content"] == ""                               # 맞는 키워드 역할이 없으면 멘션 없음
    contest = posts["공모전"]
    hackathon_role = discord.roles["알림-해커톤"]
    assert contest["content"] == f"<@&{hackathon_role}>"                  # "알림-해커톤" 역할만 멘션
    assert contest["allowed_mentions"] == {"parse": [], "roles": [hackathon_role]}   # 제목의 @everyone은 멘션 안 됨
    assert contest["embeds"][0]["url"] == "https://example.com/devevent-2"
    assert "12월 5일까지 온라인으로 접수함" in contest["embeds"][0]["description"]   # 요약이 카드에 들어감
    assert f"마감 {TODAY}" in contest["embeds"][0]["footer"]["text"]

    assert [user for user, _ in discord.dms] == [MINSU]                   # 한 사람에게 한 통으로 묶어서
    dm = discord.dms[0][1]["content"]
    assert "새 글 3건" in dm
    assert all(url in dm for url in ("<https://example.com/jbnu-2>", "<https://example.com/cbnu-2>", "<https://example.com/devevent-2>"))
    assert "jbnu-3" not in dm and "jumpit-1" not in dm                    # 오래된 글, 밀린 글은 알리지 않음
    assert discord.dms[0][1]["allowed_mentions"] == {"parse": []}

    # 웹에는 알리지 않은 글까지 모두 보인다
    status, res = stack.web("GET", "/items")
    assert len(res["items"]) == 8 and res["items"][-1]["id"] == "jbnu-3"   # 최신순
    status, res = stack.web("GET", "/items", query={"category": "jobs"})
    assert [it["id"] for it in res["items"]] == ["jumpit-1"]
    assert stack.web("GET", "/items", query={"category": "etc"})[0] == 400

    # ── 4. 같은 글로 한 번 더: 다시 저장·게시·알림하지 않는다 ────────────
    sent_before = (len(discord.channel_messages), len(discord.dms), len(discord.gemini_calls))
    stats = stack.crawl()
    assert (stats["existing"], stats["new"], stats["saved"]) == (8, 0, 0)
    assert (len(discord.channel_messages), len(discord.dms), len(discord.gemini_calls)) == sent_before
    assert len(stack.scan("ItemsTable")) == 8

    # ── 5. 해지하면 다음 글부터 DM이 안 온다. 한 사람이 DM을 막아 둬도 나머지는 받는다 ──
    assert "해지했어요" in stack.bot("해지", MINSU, "해커톤")
    assert stack.web("GET", "/me/subscriptions", discord_user=MINSU)[1]["keywords"] == ["장학금"]
    devevent.posts.append(item("devevent-3", "contest", "해커톤", "신년 해커톤 참가팀 모집"))
    jumpit.posts.append(item("jumpit-2", "jobs", "인턴", "데이터 엔지니어 인턴"))

    stats = stack.crawl()
    assert (stats["new"], stats["saved"], stats["quiet"]) == (2, 2, 0)
    assert stats["channels"] == {"posted": 2, "messages": 2, "noChannel": 0, "failed": 0}
    assert stats["notify"] == {"users": 2, "sent": 1, "failed": 1, "queued": 0, "off": 0}        # BLOCKED는 실패, JIWOO는 받음
    assert [user for user, _ in discord.dms] == [MINSU, JIWOO]
    assert "데이터 엔지니어 인턴" in discord.dms[1][1]["content"] and "해커톤" not in discord.dms[1][1]["content"]
    assert [name for name, _ in discord.channel_messages[2:]] == ["공모전", "취업"]

    # ── 끝. 디스코드가 거부했을 메시지가 없고, 본문은 새 글에만 한 번씩 요청했다 ──
    assert discord.violations == []
    assert sorted(jbnu.body_requests) == ["jbnu-1", "jbnu-2", "jbnu-3"]


def test_useless_tech_posts_are_hidden(stack, monkeypatch):
    """AI가 쓸모없다고 판단한 테크 글은 저장만 하고 웹 목록·채널 게시에서 빠진다."""
    handler, discord = stack.lambdas["handler"], stack.discord
    geeknews = Site(item("geeknews-1", "tech", "최신기술", "TensorFlow 2.22 출시"))
    monkeypatch.setattr(handler, "SOURCES", [geeknews])
    stack.crawl()                                                          # 첫 실행: 밀린 글이라 알리지 않음
    geeknews.posts += [item("geeknews-2", "tech", "최신기술", "Postgres 컬럼형 읽기 복제본 공개"),
                       item("geeknews-3", "tech", "최신기술", "Ask GN: 주말에 뭐 하세요? 잡담")]

    stats = stack.crawl()
    assert (stats["new"], stats["saved"], stats["hidden"], stats["quiet"]) == (2, 2, 1, 0)
    assert len(stack.scan("ItemsTable")) == 3                             # 숨긴 글도 저장은 함 (다시 판단하지 않게)
    assert {it["id"] for it in stack.web("GET", "/items")[1]["items"]} == {"geeknews-1", "geeknews-2"}
    assert [it["id"] for it in stack.web("GET", "/items", query={"category": "tech"})[1]["items"]] == ["geeknews-2", "geeknews-1"]
    assert [[e["url"] for e in m["embeds"]] for _, m in discord.channel_messages] == [["https://example.com/geeknews-2"]]

    # 숨긴 글 때문에 한 번 읽은 양이 모자라면 이어서 더 읽어 LIMIT건을 채운다
    monkeypatch.setattr(stack.lambdas["items"], "LIMIT", 1)
    for _ in range(3):
        assert len(stack.web("GET", "/items", query={"category": "tech"})[1]["items"]) == 1
    monkeypatch.setattr(stack.lambdas["items"], "LIMIT", 2)
    assert len(stack.web("GET", "/items", query={"category": "tech"})[1]["items"]) == 2

    calls = len(discord.gemini_calls)
    assert stack.crawl()["new"] == 0 and len(discord.gemini_calls) == calls   # 숨긴 글을 다시 요약·판단하지 않음

    # Gemini가 과부하(503)면 판단을 못 받은 글은 저장하지 않고, 다음 실행에서 다시 판단해 올린다
    monkeypatch.setattr(handler.summarize, "RETRIES", 0)
    geeknews.posts.append(item("geeknews-4", "tech", "최신기술", "Chrome, PWA 설치 태그 지원"))
    discord.gemini_failures = 1
    stats = stack.crawl()
    assert (stats["new"], stats["saved"], stats["retry"]) == (1, 0, 1)
    assert "geeknews-4" not in {it["id"] for it in stack.web("GET", "/items")[1]["items"]}
    stats = stack.crawl()
    assert (stats["new"], stats["saved"], stats["hidden"], stats["retry"]) == (1, 1, 0, 0)
    assert "geeknews-4" in {it["id"] for it in stack.web("GET", "/items")[1]["items"]}
    assert discord.channel_messages[-1][1]["embeds"][0]["url"] == "https://example.com/geeknews-4"


def test_without_tokens_only_saves(monkeypatch):
    """토큰·키 없이 배포하면(파라미터 기본값) 수집·저장·목록 API만 동작하고 나머지는 조용히 꺼진다."""
    off = {"DiscordBotToken": "", "DiscordGuildId": "", "GeminiApiKey": "", "DiscordPublicKey": ""}
    with harness.Stack(parameters=off) as stack:
        handler = stack.lambdas["handler"]
        site = Site(item("jbnu-1", "univ", "전북대", "공지"))
        monkeypatch.setattr(handler, "SOURCES", [site])
        stack.crawl()
        site.posts.append(item("jbnu-2", "univ", "전북대", "새 공지"))
        stats = stack.crawl()
        assert (stats["saved"], stats["summarized"]) == (1, 0)
        assert stats["channels"]["posted"] == 0 and stats["notify"]["sent"] == 0
        assert site.body_requests == []   # 요약이 꺼져 있으면 본문 페이지도 읽지 않음
        assert len(stack.web("GET", "/items")[1]["items"]) == 2
        assert "summary" not in stack.web("GET", "/items")[1]["items"][0]
        # 공개 키가 없으면 봇 명령어 요청은 전부 거부
        res = stack.lambdas["interactions"].lambda_handler(harness.slash("목록", MINSU), None)
        assert res["statusCode"] == 401
        assert stack.discord.channel_messages == [] and stack.discord.dms == []


def test_bot_and_web_share_the_same_rules(stack):
    """봇(bot/src/subscriptions.py)과 웹(api/src/me.py)의 구독 규칙이 같아야 한 목록을 쓸 수 있다."""
    import subscriptions
    me = stack.lambdas["me"]
    assert (subscriptions.MAX_KEYWORDS, subscriptions.MAX_LENGTH) == (me.MAX_KEYWORDS, me.MAX_LENGTH)
    for raw in ("해커톤", "  겨울   해커톤 ", "", "   ", "가" * 30, "가" * 31, None, 5):
        assert subscriptions.clean_keyword(raw) == me.clean_keyword(raw)

    # 웹에서 20개를 채우면 봇에서도 더 못 넣는다
    for i in range(me.MAX_KEYWORDS):
        assert stack.web("PUT", "/me/subscriptions", discord_user=MINSU, body={"keyword": f"키워드{i}"})[0] == 200
    assert "20개까지" in stack.bot("구독", MINSU, "하나 더")
    assert stack.web("PUT", "/me/subscriptions", discord_user=MINSU, body={"keyword": "하나 더"})[0] == 400
    # 봇에서 지우면 웹에서 다시 넣을 수 있다
    stack.bot("해지", MINSU, "키워드0")
    status, res = stack.web("PUT", "/me/subscriptions", discord_user=MINSU, body={"keyword": "하나 더"})
    assert status == 200 and len(res["keywords"]) == 20 and "키워드0" not in res["keywords"]
    # 웹에서 지운 것은 봇 목록에서도 빠진다
    stack.web("DELETE", "/me/subscriptions", discord_user=MINSU, query={"keyword": "하나 더"})
    assert "하나 더" not in stack.bot("목록", MINSU)


def test_subscribe_by_field_and_category(stack, monkeypatch):
    """/구독에서 고른 분야·카테고리 → 구독 테이블 → 글자가 아니라 분야 태그·카테고리로 맞춘 DM."""
    handler, discord = stack.lambdas["handler"], stack.discord
    site = Site(item("devevent-1", "contest", "해커톤", "가을 해커톤"), item("jumpit-1", "jobs", "인턴", "웹 개발자"))
    monkeypatch.setattr(handler, "SOURCES", [site])
    stack.crawl()                                                     # 첫 실행: 저장만

    stack.bot("구독", MINSU, 분야="분야:AI")                            # 가짜 Gemini는 모든 글에 ai 태그를 붙임
    stack.bot("구독", JIWOO, 분야="분야:보안", 카테고리="카테고리:취업·인턴")
    status, res = stack.web("GET", "/me/subscriptions", discord_user=JIWOO)
    assert res["keywords"] == ["분야:보안", "카테고리:취업·인턴"]          # 웹 목록에도 보임

    site.posts += [item("devevent-2", "contest", "공모전", "앱 공모전"), item("jumpit-2", "jobs", "인턴", "서버 개발자")]
    assert stack.crawl()["notify"]["sent"] == 2
    sent = {user: message["content"] for user, message in discord.dms}
    assert "앱 공모전" in sent[MINSU] and "서버 개발자" in sent[MINSU]
    assert "서버 개발자" in sent[JIWOO] and "앱 공모전" not in sent[JIWOO]

    # 웹에서 지우면 다음 글부터 안 옴
    stack.web("DELETE", "/me/subscriptions", discord_user=JIWOO, query={"keyword": "카테고리:취업·인턴"})
    assert stack.bot("목록", JIWOO) == "구독 중인 키워드 1개: `분야:보안`"
    assert discord.violations == []


def test_template_matches_code():
    """template.yaml의 Lambda마다 CodeUri·Handler가 실제 파일·함수를 가리키고, 묶음에 넣을 패키지 목록이 있다."""
    template = harness.load_template()
    functions = {name: r["Properties"] for name, r in template["Resources"].items() if r["Type"] == "AWS::Serverless::Function"}
    assert set(functions) == {"CrawlerFunction", "ItemsApiFunction", "MeApiFunction", "ProfileApiFunction", "ChatApiFunction",
                              "BookmarksApiFunction", "BotFunction"}
    for name, props in functions.items():
        code = (harness.TEMPLATE.parent / props["CodeUri"]).resolve()
        module, function = props["Handler"].split(".")
        assert (code / f"{module}.py").is_file(), f"{name}: {module}.py 없음"
        assert f"def {function}(event, context)" in (code / f"{module}.py").read_text(encoding="utf-8"), name
        requirements = code / "requirements.txt"
        assert requirements.is_file() and requirements.read_text(encoding="utf-8").isascii(), f"{name}: requirements.txt"
        assert props["Role"] == {"Sub": "arn:aws:iam::${AWS::AccountId}:role/LabRole"}, f"{name}: Learner Lab은 LabRole만"

    # 디스코드가 부르는 주소는 로그인 없이 열려 있어야 하고(서명으로 검사), Outputs의 주소와 경로가 같아야 한다
    event = functions["BotFunction"]["Events"]["Interactions"]["Properties"]
    assert (event["Path"], event["Method"]) == ("/discord/interactions", "POST") and "Auth" not in event
    assert template["Outputs"]["DiscordInteractionsUrl"]["Value"]["Sub"].endswith(event["Path"])
    assert "PyNaCl" in (Path(harness.ROOT) / "bot" / "src" / "requirements.txt").read_text(encoding="utf-8")


def test_bookmark_deadline_reminders(stack, monkeypatch):
    """웹에서 북마크 → 하루 한 번 실행에서 마감 D-3·D-1 글만 디스코드 사용자에게 DM."""
    handler, discord = stack.lambdas["handler"], stack.discord
    day = lambda n: (datetime.now(KST) + timedelta(days=n)).strftime("%Y-%m-%d")
    site = Site(
        item("devevent-1", "contest", "해커톤", "겨울 해커톤", deadline=day(3)),
        item("devevent-2", "contest", "공모전", "앱 공모전", deadline=day(1)),
        item("devevent-3", "contest", "CTF", "보안 CTF", deadline=day(2)),
    )
    monkeypatch.setattr(handler, "SOURCES", [site])
    stack.crawl()

    status, res = stack.web("PUT", "/me/bookmarks", discord_user=MINSU,
                            body={"ids": ["devevent-1", "devevent-2", "devevent-3", "없는-글"]})
    assert status == 200 and res["ids"] == ["devevent-1", "devevent-2", "devevent-3"]   # 저장 안 된 글은 건너뜀
    stack.web("PUT", "/me/bookmarks", email_user="me@example.com", body={"ids": ["devevent-2"]})
    stack.web("PUT", "/me/bookmarks", discord_user=BLOCKED, body={"ids": ["devevent-2"]})
    assert stack.web("GET", "/me/bookmarks", email_user="me@example.com")[1]["ids"] == ["devevent-2"]
    assert stack.web("DELETE", "/me/bookmarks", discord_user=BLOCKED, query={"id": "devevent-2"})[1]["ids"] == []

    discord.dms.clear()
    assert stack.daily()["reminders"] == {"users": 1, "sent": 1, "failed": 0}       # 이메일 사용자는 DM을 못 받고, BLOCKED는 지웠음
    (user, message), = discord.dms
    assert user == MINSU
    assert "앱 공모전" in message["content"] and "겨울 해커톤" in message["content"] and "보안 CTF" not in message["content"]
    assert message["content"].index("앱 공모전") < message["content"].index("겨울 해커톤")   # 마감 가까운 순
    assert discord.violations == []


def test_dm_mode_daily_digest_and_off(stack, monkeypatch):
    """내 설정 DM 빈도: 바로 / 하루 한 번(대기함 → 오전 9시 한 통) / 끄기(리마인더는 받음)."""
    handler, discord = stack.lambdas["handler"], stack.discord
    site = Site(item("devevent-1", "contest", "해커톤", "가을 해커톤"))
    monkeypatch.setattr(handler, "SOURCES", [site])
    stack.crawl()                                                     # 첫 실행: 저장만

    for user in (MINSU, JIWOO, BLOCKED):                              # BLOCKED는 설정 없음 = 바로 (DM은 차단돼 실패)
        stack.bot("구독", user, "해커톤")
    assert stack.web("PUT", "/me/profile", discord_user=MINSU, body={"school": None, "dmMode": "daily"})[1]["dmMode"] == "daily"
    assert stack.web("PUT", "/me/profile", discord_user=JIWOO, body={"school": None, "dmMode": "off"})[0] == 200

    discord.dms.clear()
    site.posts.append(item("devevent-2", "contest", "해커톤", "겨울 해커톤"))
    assert stack.crawl()["notify"] == {"users": 3, "sent": 0, "failed": 1, "queued": 1, "off": 1}
    tomorrow = (datetime.now(KST) + timedelta(days=1)).strftime("%Y-%m-%d")
    site.posts.append(item("devevent-3", "contest", "해커톤", "봄 해커톤", deadline=tomorrow))
    stack.crawl()
    assert discord.dms == []                                          # 하루 한 번·끄기는 매시간 실행에서 안 받음
    assert len(stack.scan("DmQueueTable")) == 2

    assert stack.web("PUT", "/me/bookmarks", discord_user=JIWOO, body={"ids": ["devevent-3"]})[1]["ids"] == ["devevent-3"]
    daily = stack.daily()
    assert daily["digest"] == {"users": 1, "sent": 1, "failed": 0, "off": 0}
    assert daily["reminders"] == {"users": 1, "sent": 1, "failed": 0}   # DM을 꺼도 북마크 마감 리마인더는 감
    sent = dict(discord.dms)
    assert set(sent) == {MINSU, JIWOO}
    assert sent[MINSU]["content"].startswith("📬 하루 모음 · 구독 키워드에 맞는 새 글 2건")
    assert sent[MINSU]["content"].index("겨울 해커톤") < sent[MINSU]["content"].index("봄 해커톤")
    assert sent[JIWOO]["content"].startswith("⏰") and "봄 해커톤" in sent[JIWOO]["content"]
    assert stack.scan("DmQueueTable") == []                           # 보낸 글은 지움
    assert discord.violations == []
