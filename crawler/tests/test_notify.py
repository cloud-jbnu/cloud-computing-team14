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


def test_load_profiles_reads_discord_users_only():
    table = FakeTable([
        {"discordId": "1", "school": "전북대", "schoolDm": True, "grade": "1"},
        {"school": "경북대", "schoolDm": True},          # 이메일 사용자 (디스코드 ID 없음)
        {"discordId": "2", "school": "other"},
        {"discordId": "3", "grade": "4"},               # 학교 없이 학년만
    ])
    profiles = notify.load_profiles(table)
    assert profiles == {
        "1": {"school": "전북대", "schoolDm": True, "grade": "1"},
        "2": {"school": "other", "schoolDm": False, "grade": None},
        "3": {"school": None, "schoolDm": False, "grade": "4"},
    }
    assert notify.schools_of(profiles) == {"1": "전북대", "2": "other"}


def test_notify_sends_only_my_school(monkeypatch):
    subs = FakeTable([{"userId": "1", "keyword": "해커톤"}, {"userId": "2", "keyword": "해커톤"}])
    profiles = FakeTable([{"discordId": "1", "school": "경북대"}])
    session = FakeSession()
    stats = notify.notify(ITEMS, table=subs, token="토큰", session=session, profiles_table=profiles)
    assert stats == {"users": 2, "sent": 2, "failed": 0}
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
    assert stats == {"users": 2, "sent": 2, "failed": 0}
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
