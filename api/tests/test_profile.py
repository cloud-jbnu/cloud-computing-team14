import json

import pytest

import user_profile
from claims import discord_id, user_sub


# ── 토큰 클레임 ────────────────────────────────────────────────
def event(claims=None, method="GET", body=None):
    return {
        "requestContext": {"authorizer": {"jwt": {"claims": claims or {}}}, "http": {"method": method}},
        "body": json.dumps(body) if body is not None else None,
    }


@pytest.mark.parametrize("claims, want", [
    ({"username": "Discord_123456789", "cognito:groups": "[us-east-1_AbC123_Discord]"}, "123456789"),
    ({"username": "discord_123456789", "cognito:groups": "[us-east-1_AbC123_Discord admins]"}, "123456789"),
    ({"username": "discord_123456789"}, None),                       # 이메일 가입자가 이름만 흉내
    ({"username": "test@example.com"}, None),
    ({"username": "discord_abc", "cognito:groups": "[us-east-1_AbC123_Discord]"}, None),
    ({}, None),
])
def test_discord_id(claims, want):
    assert discord_id(event(claims)) == want


def test_user_sub():
    assert user_sub(event({"sub": "abc"})) == "abc"
    assert user_sub({}) is None


# ── 입력 검사 ──────────────────────────────────────────────────
def test_clean_accepts_known_school_other_and_null():
    assert user_profile.clean({"school": "전북대"}) == {"school": "전북대", "requestedSchool": None, "fields": None}
    assert user_profile.clean({"school": "other", "requestedSchool": "  서울   대학교 "})["requestedSchool"] == "서울 대학교"
    assert user_profile.clean({"school": "other", "requestedSchool": "가" * 50})["requestedSchool"] == "가" * user_profile.MAX_REQUEST
    assert user_profile.clean({"school": None}) == {"school": None, "requestedSchool": None, "fields": None}
    # requestedSchool은 other일 때만 저장
    assert user_profile.clean({"school": "부산대", "requestedSchool": "카이스트"})["requestedSchool"] is None


def test_clean_rejects_unknown_school():
    with pytest.raises(ValueError):
        user_profile.clean({"school": "하버드대"})


def test_clean_fields():
    assert user_profile.clean({"fields": ["security", "ai", "ai"]})["fields"] == ["ai", "security"]   # 중복 빼고 정해진 순서
    assert user_profile.clean({"fields": []})["fields"] == []
    for bad in (["없는분야"], "ai", [1]):
        with pytest.raises(ValueError):
            user_profile.clean({"fields": bad})


# ── 저장 ───────────────────────────────────────────────────────
class FakeTable:
    def __init__(self):
        self.rows = {}

    def get_item(self, Key):
        row = self.rows.get(Key["userId"])
        return {"Item": row} if row else {}

    def put_item(self, Item):
        self.rows[Item["userId"]] = dict(Item)

    def delete_item(self, Key):
        self.rows.pop(Key["userId"], None)


@pytest.fixture
def table(monkeypatch):
    import boto3

    t = FakeTable()

    class FakeDB:
        def Table(self, name):
            assert name == "profiles"
            return t

    monkeypatch.setattr(boto3, "resource", lambda *_a, **_k: FakeDB())
    monkeypatch.setenv("PROFILES_TABLE", "profiles")
    return t


def call(e):
    res = user_profile.lambda_handler(e, None)
    return res["statusCode"], json.loads(res["body"])


DISCORD = {"sub": "sub-d", "username": "Discord_42", "cognito:groups": "[us-east-1_X_Discord]"}
EMAIL = {"sub": "sub-e", "username": "me@example.com"}


def test_get_without_profile_is_empty(table):
    assert call(event(EMAIL)) == (200, {"school": None, "requestedSchool": None, "fields": []})


def test_put_then_get_and_discord_id_saved(table):
    assert call(event(DISCORD, "PUT", {"school": "경북대"})) == (200, {"school": "경북대", "requestedSchool": None, "fields": []})
    assert table.rows["sub-d"]["discordId"] == "42"     # 크롤러가 DM 보낼 때 찾을 수 있게
    assert call(event(DISCORD)) == (200, {"school": "경북대", "requestedSchool": None, "fields": []})

    call(event(EMAIL, "PUT", {"school": "other", "requestedSchool": "카이스트"}))
    assert "discordId" not in table.rows["sub-e"]
    assert table.rows["sub-e"]["requestedSchool"] == "카이스트"


def test_put_null_removes_row(table):
    call(event(EMAIL, "PUT", {"school": "전북대"}))
    assert call(event(EMAIL, "PUT", {"school": None})) == (200, {"school": None, "requestedSchool": None, "fields": []})
    assert "sub-e" not in table.rows


def test_fields_are_saved_and_kept_when_missing(table):
    assert call(event(EMAIL, "PUT", {"school": "전북대", "fields": ["cloud", "ai"]}))[1]["fields"] == ["ai", "cloud"]
    # 관심 분야를 모르는 예전 웹이 학교만 바꿔도 관심 분야는 그대로
    assert call(event(EMAIL, "PUT", {"school": "부산대"}))[1] == {"school": "부산대", "requestedSchool": None, "fields": ["ai", "cloud"]}
    # 학교 없이 관심 분야만 있어도 저장 (크롤러는 school이 없는 줄을 건너뜀)
    assert call(event(EMAIL, "PUT", {"school": None}))[1] == {"school": None, "requestedSchool": None, "fields": ["ai", "cloud"]}
    assert "school" not in table.rows["sub-e"]
    # 둘 다 비우면 줄을 지움
    call(event(EMAIL, "PUT", {"school": None, "fields": []}))
    assert "sub-e" not in table.rows


def test_bad_requests(table):
    assert call(event(EMAIL, "PUT", {"school": "하버드대"}))[0] == 400
    assert call(event(EMAIL, "PUT", {"school": "전북대", "fields": ["blockchain"]}))[0] == 400
    bad = event(EMAIL, "PUT")
    bad["body"] = "{JSON 아님"
    assert call(bad)[0] == 400
    assert call(event(EMAIL, "DELETE"))[0] == 405
    assert call(event({}, "GET"))[0] == 401
