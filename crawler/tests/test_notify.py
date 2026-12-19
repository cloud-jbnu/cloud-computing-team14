from datetime import datetime

import notify

TODAY = datetime.now(notify.KST).strftime("%Y-%m-%d")


def item(id, category, subtype, title):
    return {"id": id, "category": category, "subtype": subtype, "source": subtype, "title": title,
            "date": TODAY, "url": f"https://example.com/{id}"}


ITEMS = [
    item("jbnu-1", "univ", "전북대", "전북대 해커톤 참가 안내"),
    item("knu-1", "univ", "경북대", "경북대 해커톤 설명회"),
    item("devevent-1", "contest", "해커톤", "겨울 해커톤 참가자 모집"),
]


class FakeTable:
    def __init__(self, rows):
        self.rows = rows

    def scan(self, **_):
        return {"Items": self.rows}


class FakeSession:
    """디스코드 REST API 대신: 보낸 DM을 사용자별로 적어 둡니다."""
    def __init__(self):
        self.sent, self._channel = {}, {}

    def request(self, method, url, json=None, **_):
        class Res:
            status_code = 200

            def __init__(self, body):
                self._body = body

            def json(self):
                return self._body
        if url.endswith("/users/@me/channels"):
            self._channel[f"ch-{json['recipient_id']}"] = json["recipient_id"]
            return Res({"id": f"ch-{json['recipient_id']}"})
        channel = url.split("/channels/")[1].split("/")[0]
        self.sent[self._channel[channel]] = json["content"]
        return Res({})


def test_only_my_school_drops_other_schools_notices():
    targets = notify.match(ITEMS, {"해커톤": {"a", "b", "c"}})
    result = notify.only_my_school(targets, {"a": "전북대", "b": "other"})
    assert [it["id"] for it, _ in result["a"]] == ["jbnu-1", "devevent-1"]      # 내 학교 + 학교 밖 글
    assert [it["id"] for it, _ in result["b"]] == ["devevent-1"]                 # 목록에 없는 학교: 학교 공지 없음
    assert [it["id"] for it, _ in result["c"]] == ["jbnu-1", "knu-1", "devevent-1"]   # 학교 안 정함: 예전처럼 모두


def test_user_left_with_nothing_is_dropped():
    targets = notify.match(ITEMS[:2], {"해커톤": {"a"}})
    assert notify.only_my_school(targets, {"a": "부산대"}) == {}


def test_field_and_category_subscriptions():
    ctf = {**item("devevent-9", "contest", "CTF", "화이트햇 예선 접수"), "fields": ["security"]}
    job = {**item("jumpit-9", "jobs", "신입", "보안 분야:보안 담당자"), "fields": ["backend"]}   # 글자만 있고 분야 태그는 다름
    notice = item("jbnu-9", "univ", "전북대", "수강신청 안내")                                  # fields가 없는 글
    items = [ctf, job, notice]
    subs = {"분야:보안": {"a"}, "분야:ai": {"b"}, "카테고리:취업·인턴": {"c"}, "카테고리:대학 소식": {"a", "d"}, "보안": {"c"}}
    got = {user: [(it["id"], kws) for it, kws in matches] for user, matches in notify.match(items, subs).items()}
    assert got == {
        "a": [("devevent-9", ["분야:보안"]), ("jbnu-9", ["카테고리:대학 소식"])],
        "c": [("jumpit-9", ["보안", "카테고리:취업·인턴"])],
        "d": [("jbnu-9", ["카테고리:대학 소식"])],
    }
    # 대학 소식을 구독해도 내 학교를 정했으면 내 학교 글만
    assert notify.only_my_school(notify.match([notice], subs), {"a": "경북대", "d": "전북대"}).keys() == {"d"}

    text = notify.format_message([(ctf, ["분야:보안"]), (job, ["보안"])])
    assert text.startswith("🔔 구독에 맞는 새 글 2건")
    assert "구독 `분야:보안`" in text and "키워드 `보안`" in text


def test_load_profiles_reads_discord_users_only():
    table = FakeTable([
        {"discordId": "1", "school": "전북대", "schoolDm": True, "grade": "1"},
        {"school": "경북대", "schoolDm": True},          # 이메일 사용자 (디스코드 ID 없음)
        {"discordId": "2", "school": "other"},
        {"discordId": "3", "grade": "4", "dmMode": "daily"},   # 학교 없이 학년만
        {"discordId": "4", "dmMode": "이상한 값"},
    ])
    profiles = notify.load_profiles(table)
    assert profiles == {
        "1": {"school": "전북대", "schoolDm": True, "grade": "1", "dmMode": "instant"},
        "2": {"school": "other", "schoolDm": False, "grade": None, "dmMode": "instant"},
        "3": {"school": None, "schoolDm": False, "grade": "4", "dmMode": "daily"},
        "4": {"school": None, "schoolDm": False, "grade": None, "dmMode": "instant"},
    }
    assert notify.schools_of(profiles) == {"1": "전북대", "2": "other"}


def test_notify_sends_only_my_school(monkeypatch):
    subs = FakeTable([{"userId": "1", "keyword": "해커톤"}, {"userId": "2", "keyword": "해커톤"}])
    profiles = FakeTable([{"discordId": "1", "school": "경북대"}])
    session = FakeSession()
    stats = notify.notify(ITEMS, table=subs, token="토큰", session=session, profiles_table=profiles)
    assert stats == {"users": 2, "sent": 2, "failed": 0, "queued": 0, "off": 0}
    assert "경북대 해커톤" in session.sent["1"] and "전북대 해커톤" not in session.sent["1"]
    assert "전북대 해커톤" in session.sent["2"] and "경북대 해커톤" in session.sent["2"]


def test_notify_keeps_working_when_profiles_unreadable():
    class Broken:
        def scan(self, **_):
            raise RuntimeError("테이블 없음")

    subs = FakeTable([{"userId": "1", "keyword": "해커톤"}])
    session = FakeSession()
    stats = notify.notify(ITEMS, table=subs, token="토큰", session=session, profiles_table=Broken())
    assert stats["sent"] == 1 and "전북대 해커톤" in session.sent["1"]


# ── 내 학교 공지 DM ────────────────────────────────────────────
def univ(id, school, title, grades=None):
    it = item(id, "univ", school, title)
    if grades is not None:
        it["grades"] = grades
    return it


SCHOOL_ITEMS = [
    univ("jbnu-10", "전북대", "2027학년도 1학기 수강신청 안내"),
    univ("jbnu-11", "전북대", "졸업예정자 학위청구논문 제출 안내", grades=["4", "graduate"]),
    univ("jbnu-12", "전북대", "신입생 멘토링 참가자 모집", grades=["1"]),
    univ("knu-10", "경북대", "경북대 장학금 신청 안내"),
    item("devevent-10", "contest", "해커톤", "겨울 해커톤 참가자 모집"),
]


def test_school_targets_only_for_users_who_turned_it_on():
    profiles = {
        "a": {"school": "전북대", "schoolDm": True, "grade": None},
        "b": {"school": "전북대", "schoolDm": False, "grade": None},    # 꺼 둠
        "c": {"school": None, "schoolDm": True, "grade": None},          # 학교 없음
        "d": {"school": "경북대", "schoolDm": True, "grade": None},
    }
    result = notify.school_targets(SCHOOL_ITEMS, profiles)
    assert set(result) == {"a", "d"}
    assert [it["id"] for it, _ in result["a"]] == ["jbnu-10", "jbnu-11", "jbnu-12"]
    assert [it["id"] for it, _ in result["d"]] == ["knu-10"]
    assert all(kws == [] for _, kws in result["a"])


def test_school_targets_skip_notices_for_other_grades():
    profiles = {
        "fresh": {"school": "전북대", "schoolDm": True, "grade": "1"},
        "senior": {"school": "전북대", "schoolDm": True, "grade": "4"},
        "grad": {"school": "전북대", "schoolDm": True, "grade": "graduate"},
    }
    result = notify.school_targets(SCHOOL_ITEMS, profiles)
    assert [it["id"] for it, _ in result["fresh"]] == ["jbnu-10", "jbnu-12"]     # 졸업 공지 빠짐
    assert [it["id"] for it, _ in result["senior"]] == ["jbnu-10", "jbnu-11"]    # 신입생 공지 빠짐
    assert [it["id"] for it, _ in result["grad"]] == ["jbnu-10", "jbnu-11"]


def test_merge_keeps_one_copy_and_item_order():
    kw = {"a": [(SCHOOL_ITEMS[4], ["해커톤"]), (SCHOOL_ITEMS[0], ["수강신청"])]}
    school = {"a": [(SCHOOL_ITEMS[0], []), (SCHOOL_ITEMS[1], [])], "b": [(SCHOOL_ITEMS[1], [])]}
    result = notify.merge(SCHOOL_ITEMS, kw, school)
    assert [(it["id"], kws) for it, kws in result["a"]] == [
        ("jbnu-10", ["수강신청"]), ("jbnu-11", []), ("devevent-10", ["해커톤"])]
    assert [it["id"] for it, _ in result["b"]] == ["jbnu-11"]


def test_format_message_says_why():
    only_school = notify.format_message([(SCHOOL_ITEMS[0], [])])
    assert only_school.startswith("🏫 내 학교 새 공지 1건") and "내 학교 공지" in only_school
    mixed = notify.format_message([(SCHOOL_ITEMS[0], []), (SCHOOL_ITEMS[4], ["해커톤"])])
    assert mixed.startswith("🔔 구독 키워드·내 학교 새 글 2건") and "키워드 `해커톤`" in mixed
    assert notify.format_message([(SCHOOL_ITEMS[4], ["해커톤"])]).startswith("🔔 구독 키워드에 맞는 새 글 1건")


def test_notify_sends_school_notices_without_keywords():
    subs = FakeTable([{"userId": "1", "keyword": "해커톤"}])
    profiles = FakeTable([
        {"discordId": "1", "school": "전북대", "schoolDm": True, "grade": "1"},
        {"discordId": "2", "school": "경북대", "schoolDm": True},
        {"discordId": "3", "school": "전북대"},                      # DM 안 켬, 키워드도 없음
    ])
    session = FakeSession()
    stats = notify.notify(SCHOOL_ITEMS, table=subs, token="토큰", session=session, profiles_table=profiles)
    assert stats == {"users": 2, "sent": 2, "failed": 0, "queued": 0, "off": 0}
    one = session.sent["1"]
    assert "수강신청" in one and "신입생 멘토링" in one and "겨울 해커톤" in one
    assert "학위청구논문" not in one                                   # 1학년에게 졸업 공지는 안 감
    assert one.startswith("🔔 구독 키워드·내 학교 새 글 3건")
    assert session.sent["2"].startswith("🏫 내 학교 새 공지 1건") and "경북대 장학금" in session.sent["2"]
    assert "3" not in session.sent


def test_notify_without_keyword_subscribers_still_sends_school_dm():
    profiles = FakeTable([{"discordId": "9", "school": "경북대", "schoolDm": True}])
    session = FakeSession()
    stats = notify.notify(SCHOOL_ITEMS, table=FakeTable([]), token="토큰", session=session, profiles_table=profiles)
    assert stats["sent"] == 1 and "경북대 장학금" in session.sent["9"]


# ── DM 빈도 (dmMode) ──────────────────────────────────────────
class FakeQueue:
    """DM 대기함 대신: batch_writer로 넣은 줄을 (사용자, 글 id) 키로 적어 둡니다."""
    def __init__(self, broken=False):
        self.rows, self.broken = {}, broken

    def batch_writer(self, **_):
        table = self

        class Batch:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def put_item(self, Item):
                if table.broken:
                    raise RuntimeError("테이블 없음")
                table.rows[(Item["discordId"], Item["itemId"])] = Item

            def delete_item(self, Key):
                table.rows.pop((Key["discordId"], Key["itemId"]), None)
        return Batch()

    def scan(self, **_):
        return {"Items": list(self.rows.values())}


def test_split_by_mode_defaults_to_instant():
    targets = {"1": ["a"], "2": ["b"], "3": ["c"], "4": ["d"]}
    profiles = {"2": {"dmMode": "daily"}, "3": {"dmMode": "off"}, "4": {"dmMode": "instant"}}
    now, later, off = notify.split_by_mode(targets, profiles)
    assert set(now) == {"1", "4"} and set(later) == {"2"} and off == 1


def test_notify_follows_dm_mode():
    subs = FakeTable([{"userId": u, "keyword": "해커톤"} for u in ("1", "2", "3")])
    profiles = FakeTable([{"discordId": "2", "dmMode": "daily"}, {"discordId": "3", "dmMode": "off"}])
    session, queue = FakeSession(), FakeQueue()
    stats = notify.notify(ITEMS, table=subs, token="토큰", session=session, profiles_table=profiles, queue_table=queue)
    assert stats == {"users": 3, "sent": 1, "failed": 0, "queued": 1, "off": 1}
    assert set(session.sent) == {"1"}                                  # 2는 대기함, 3은 끔
    rows = [queue.rows[("2", i)] for i in ("jbnu-1", "knu-1", "devevent-1")]
    assert rows[0]["keywords"] == ["해커톤"] and rows[0]["item"]["title"] == "전북대 해커톤 참가 안내"
    assert set(rows[0]["item"]) <= set(notify.QUEUED_FIELDS)
    assert [r["queuedAt"] for r in rows] == sorted(r["queuedAt"] for r in rows)   # 글 순서 유지
    assert rows[0]["expiresAt"] > 0


def test_notify_reads_profiles_even_without_school_notices():
    """학교 공지가 없어도 DM 빈도 때문에 내 설정을 읽어야 함."""
    subs = FakeTable([{"userId": "3", "keyword": "해커톤"}])
    profiles = FakeTable([{"discordId": "3", "dmMode": "off"}])
    session = FakeSession()
    stats = notify.notify([ITEMS[2]], table=subs, token="토큰", session=session, profiles_table=profiles)
    assert stats["off"] == 1 and session.sent == {}


def test_notify_sends_now_when_queue_unwritable():
    subs = FakeTable([{"userId": "2", "keyword": "해커톤"}])
    profiles = FakeTable([{"discordId": "2", "dmMode": "daily"}])
    session = FakeSession()
    stats = notify.notify(ITEMS, table=subs, token="토큰", session=session, profiles_table=profiles,
                          queue_table=FakeQueue(broken=True))
    assert stats["queued"] == 0 and stats["sent"] == 1 and "해커톤" in session.sent["2"]


def test_digest_header():
    text = notify.format_message([(ITEMS[2], ["해커톤"])], digest=True)
    assert text.startswith("📬 하루 모음 · 구독 키워드에 맞는 새 글 1건")
