from datetime import datetime, timezone

import digest
import notify
from test_notify import FakeQueue, FakeSession, FakeTable, ITEMS


def queued(user, items, kws=("해커톤",), at="2026-12-18T01:35:00+00:00"):
    return notify.queue_rows(user, [(it, list(kws)) for it in items], now=datetime.fromisoformat(at))


class FakeDB:
    def __init__(self, queue, profiles):
        self.tables = {"queue": queue, "profiles": profiles}

    def Table(self, name):
        return self.tables[name]


def setup(monkeypatch, rows, profiles=()):
    monkeypatch.setenv("DM_QUEUE_TABLE", "queue")
    monkeypatch.setenv("PROFILES_TABLE", "profiles")
    queue = FakeQueue()
    for row in rows:
        queue.rows[(row["discordId"], row["itemId"])] = row
    return queue, FakeDB(queue, FakeTable(list(profiles)))


def test_load_queue_keeps_order_per_user():
    queue = FakeQueue()
    late = queued("1", [ITEMS[0]], at="2026-12-18T05:35:00+00:00")
    early = queued("1", [ITEMS[1], ITEMS[2]], at="2026-12-18T01:35:00+00:00")
    for row in late + early:
        queue.rows[(row["discordId"], row["itemId"])] = row
    assert [r["itemId"] for r in digest.load_queue(queue)["1"]] == ["knu-1", "devevent-1", "jbnu-1"]


def test_run_sends_one_dm_and_clears_queue(monkeypatch):
    rows = queued("1", ITEMS[:2]) + queued("2", [ITEMS[2]], kws=())
    queue, db = setup(monkeypatch, rows, [{"discordId": "1", "dmMode": "daily"}])
    session = FakeSession()
    stats = digest.run(db=db, token="토큰", session=session)
    assert stats == {"users": 2, "sent": 2, "failed": 0, "off": 0}
    assert session.sent["1"].startswith("📬 하루 모음 · 구독 키워드에 맞는 새 글 2건")
    assert session.sent["1"].index("전북대 해커톤") < session.sent["1"].index("경북대 해커톤")
    assert "내 학교 공지" in session.sent["2"]        # 설정이 "바로"로 바뀌었어도 모아 둔 글은 보냄
    assert queue.rows == {}


def test_run_drops_queue_of_users_who_turned_dm_off(monkeypatch):
    queue, db = setup(monkeypatch, queued("1", ITEMS[:1]), [{"discordId": "1", "dmMode": "off"}])
    session = FakeSession()
    assert digest.run(db=db, token="토큰", session=session)["off"] == 1
    assert session.sent == {} and queue.rows == {}


def test_run_keeps_rows_when_dm_fails(monkeypatch):
    queue, db = setup(monkeypatch, queued("1", ITEMS[:1]))

    class Blocked(FakeSession):
        def request(self, *a, **k):
            raise notify.DiscordError("HTTP 403")
    stats = digest.run(db=db, token="토큰", session=Blocked())
    assert stats["failed"] == 1 and len(queue.rows) == 1   # 다음 날 다시, 사흘 뒤엔 TTL이 지움


def test_run_without_token_or_table_does_nothing(monkeypatch):
    assert digest.run(token="") == {"users": 0, "sent": 0, "failed": 0, "off": 0}

    class Broken:
        def Table(self, name):
            raise RuntimeError("테이블 없음")
    monkeypatch.setenv("DM_QUEUE_TABLE", "queue")
    assert digest.run(db=Broken(), token="토큰")["sent"] == 0


def test_queue_rows_expire_after_queue_days():
    now = datetime(2026, 12, 18, tzinfo=timezone.utc)
    row, = notify.queue_rows("1", [(ITEMS[0], [])], now=now)
    assert row["expiresAt"] == int(now.timestamp()) + notify.QUEUE_DAYS * 86400
    assert row["keywords"] == [] and row["item"]["url"] == ITEMS[0]["url"]
