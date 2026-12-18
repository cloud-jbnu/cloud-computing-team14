from datetime import date

import handler
import reminders

TODAY = date(2026, 12, 18)


def item(id, deadline=None, **extra):
    it = {"id": id, "category": "contest", "source": "주최", "title": f"{id} 대회", "url": f"https://example.com/{id}"}
    if deadline:
        it["deadline"] = deadline
    return {**it, **extra}


ITEMS = {
    "d3": item("d3", "2026-12-21"),
    "d1": item("d1", "2026-12-19"),
    "d2": item("d2", "2026-12-20"),        # 2일 남음: 알리지 않음
    "d0": item("d0", "2026-12-18"),        # 오늘 마감: 알리지 않음
    "past": item("past", "2026-12-10"),
    "none": item("none"),                  # 마감 없음
    "hid": item("hid", "2026-12-19", hidden=True),
}


class FakeBookmarks:
    def __init__(self, rows):
        self.rows = rows

    def scan(self, **_):
        return {"Items": self.rows}


class FakeDB:
    def __init__(self, bookmark_rows, items):
        self.items, self.bookmarks = items, FakeBookmarks(bookmark_rows)
        self.batch_sizes = []

        class Client:
            def batch_get_item(inner, RequestItems):
                (name, req), = RequestItems.items()
                assert len(req["Keys"]) <= 100
                self.batch_sizes.append(len(req["Keys"]))
                return {"Responses": {name: [self.items[k["id"]] for k in req["Keys"] if k["id"] in self.items]}}

        class Meta:
            client = Client()

        self.meta = Meta()

    def Table(self, name):
        assert name == "bookmarks"
        return self.bookmarks


class FakeSession:
    def __init__(self, fail_for=()):
        self.sent, self._channel, self.fail_for = {}, {}, set(fail_for)

    def request(self, method, url, json=None, **_):
        class Res:
            def __init__(self, body, status=200):
                self._body, self.status_code, self.text = body, status, "오류"

            def json(self):
                return self._body
        if url.endswith("/users/@me/channels"):
            if json["recipient_id"] in self.fail_for:
                return Res({}, 403)
            self._channel[f"ch-{json['recipient_id']}"] = json["recipient_id"]
            return Res({"id": f"ch-{json['recipient_id']}"})
        channel = url.split("/channels/")[1].split("/")[0]
        assert json["allowed_mentions"] == {"parse": []}
        self.sent[self._channel[channel]] = json["content"]
        return Res({})


def test_load_bookmarks_keeps_discord_users_only():
    rows = [{"itemId": "d1", "discordId": "1"}, {"itemId": "d3", "discordId": "1"}, {"itemId": "d1"}]   # 마지막은 이메일 사용자
    assert reminders.load_bookmarks(FakeBookmarks(rows)) == {"1": ["d1", "d3"]}


def test_due_picks_d3_and_d1_only():
    result = reminders.due({"1": list(ITEMS), "2": ["d2", "none"]}, ITEMS, TODAY)
    assert list(result) == ["1"]
    assert [(it["id"], left) for it, left in result["1"]] == [("d1", 1), ("d3", 3)]   # 마감 가까운 순, 숨긴 글 빠짐


def test_format_message():
    text = reminders.format_message([(ITEMS["d1"], 1), (ITEMS["d3"], 3)])
    assert text.startswith("⏰ 북마크한 글 2건의 마감이 다가와요")
    assert "**내일 마감** (2026-12-19)" in text and "**마감 D-3** (2026-12-21)" in text
    assert "(<https://example.com/d1>)" in text


def test_run_sends_one_dm_per_user(monkeypatch):
    monkeypatch.setenv("BOOKMARKS_TABLE", "bookmarks")
    monkeypatch.setenv("ITEMS_TABLE", "items")
    rows = [{"itemId": i, "discordId": "1"} for i in ("d1", "d3", "d2")] + [
        {"itemId": "d3", "discordId": "2"}, {"itemId": "past", "discordId": "3"}]
    db, session = FakeDB(rows, ITEMS), FakeSession(fail_for={"2"})
    stats = reminders.run(today=TODAY, db=db, token="토큰", session=session)
    assert stats == {"users": 2, "sent": 1, "failed": 1}           # 2번 사용자는 DM 차단, 3번은 알릴 글 없음
    assert "d1 대회" in session.sent["1"] and "d3 대회" in session.sent["1"] and "d2 대회" not in session.sent["1"]
    assert db.batch_sizes == [4]                                     # 겹치는 글은 한 번만 읽음


def test_run_without_token_or_tables_does_not_raise(monkeypatch):
    assert reminders.run(today=TODAY, token="") == {"users": 0, "sent": 0, "failed": 0}

    class Broken:
        def Table(self, name):
            raise RuntimeError("테이블 없음")

    monkeypatch.setenv("BOOKMARKS_TABLE", "bookmarks")
    assert reminders.run(today=TODAY, db=Broken(), token="토큰") == {"users": 0, "sent": 0, "failed": 0}


def test_daily_mode_runs_digest_and_reminders_only(monkeypatch):
    called = []
    monkeypatch.setattr(handler.digest, "run", lambda: called.append("digest") or {"users": 0})
    monkeypatch.setattr(reminders, "run", lambda: called.append("reminders") or {"users": 0, "sent": 0, "failed": 0})
    monkeypatch.setattr(handler, "collect", lambda: called.append("collect") or [])
    res = handler.lambda_handler({"mode": "daily"}, None)
    assert called == ["digest", "reminders"] and res["statusCode"] == 200
