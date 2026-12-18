import json

import pytest

import bookmarks


class FakeBookmarks:
    """userId + itemId 키 테이블. query·put·delete·batch_writer만 흉내 냅니다."""
    def __init__(self):
        self.rows = {}

    def query(self, KeyConditionExpression, **_):
        uid = KeyConditionExpression.get_expression()["values"][1]
        return {"Items": [dict(r) for (u, _i), r in sorted(self.rows.items()) if u == uid]}

    def delete_item(self, Key):
        self.rows.pop((Key["userId"], Key["itemId"]), None)

    def batch_writer(self):
        table = self

        class Writer:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def put_item(self, Item):
                table.rows[(Item["userId"], Item["itemId"])] = dict(Item)
        return Writer()


class FakeDB:
    """ItemsTable에는 KNOWN의 글만 있다고 칩니다."""
    KNOWN = {f"jbnu-{i}" for i in range(300)} | {"devevent-1"}

    def __init__(self, table):
        self.table = table
        self.batch_calls = []

        class Client:
            def batch_get_item(inner, RequestItems):
                (name, req), = RequestItems.items()
                assert len(req["Keys"]) <= 100
                self.batch_calls.append(len(req["Keys"]))
                return {"Responses": {name: [{"id": k["id"]} for k in req["Keys"] if k["id"] in self.KNOWN]}}

        class Meta:
            client = Client()

        self.meta = Meta()

    def Table(self, name):
        assert name == "bookmarks"
        return self.table


@pytest.fixture
def db(monkeypatch):
    import boto3

    fake = FakeDB(FakeBookmarks())
    monkeypatch.setattr(boto3, "resource", lambda *_a, **_k: fake)
    monkeypatch.setenv("BOOKMARKS_TABLE", "bookmarks")
    monkeypatch.setenv("ITEMS_TABLE", "items")
    return fake


def event(claims, method="GET", body=None, query=None):
    return {
        "requestContext": {"authorizer": {"jwt": {"claims": claims}}, "http": {"method": method}},
        "body": json.dumps(body) if body is not None else None,
        "queryStringParameters": query,
    }


def call(e):
    res = bookmarks.lambda_handler(e, None)
    return res["statusCode"], json.loads(res["body"])


DISCORD = {"sub": "sub-d", "username": "Discord_42", "cognito:groups": "[us-east-1_X_Discord]"}
EMAIL = {"sub": "sub-e", "username": "me@example.com"}


def test_clean_ids():
    assert bookmarks.clean_ids(["a-1", "a-1", "b-2", 3, "공백 있음", "x" * 201, "c.d_e-1"]) == ["a-1", "b-2", "c.d_e-1"]
    with pytest.raises(ValueError):
        bookmarks.clean_ids("a-1")


def test_add_list_remove(db):
    assert call(event(EMAIL)) == (200, {"ids": [], "owner": "sub-e"})
    status, body = call(event(EMAIL, "PUT", {"ids": ["jbnu-2", "jbnu-1", "없는글-9", "jbnu-1"]}))
    assert status == 200 and body["ids"] == ["jbnu-1", "jbnu-2"]          # 없는 글은 건너뜀
    assert call(event(EMAIL, "DELETE", query={"id": "jbnu-1"}))[1]["ids"] == ["jbnu-2"]
    assert call(event(EMAIL, "DELETE", query={"id": "jbnu-1"}))[0] == 200  # 이미 없는 북마크를 지워도 괜찮음


def test_users_only_see_their_own(db):
    call(event(EMAIL, "PUT", {"ids": ["jbnu-1"]}))
    call(event(DISCORD, "PUT", {"ids": ["devevent-1"]}))
    assert call(event(EMAIL))[1]["ids"] == ["jbnu-1"]
    assert call(event(DISCORD))[1]["ids"] == ["devevent-1"]


def test_discord_id_saved_for_reminders(db):
    call(event(DISCORD, "PUT", {"ids": ["jbnu-3"]}))
    call(event(EMAIL, "PUT", {"ids": ["jbnu-3"]}))
    assert db.table.rows[("sub-d", "jbnu-3")]["discordId"] == "42"
    assert "discordId" not in db.table.rows[("sub-e", "jbnu-3")]


def test_limit_and_batches(db):
    ids = [f"jbnu-{i}" for i in range(250)]
    body = call(event(EMAIL, "PUT", {"ids": ids}))[1]
    assert len(body["ids"]) == bookmarks.MAX_PER_REQUEST                 # 한 번에 200개까지 받음
    assert db.batch_calls == [100, 100]
    call(event(EMAIL, "PUT", {"ids": ["jbnu-299"]}))
    assert len(call(event(EMAIL))[1]["ids"]) == bookmarks.MAX_BOOKMARKS  # 한도가 차면 더 넣지 않음


def test_bad_requests(db):
    assert call(event({}, "GET"))[0] == 401
    assert call(event(EMAIL, "PUT", {"ids": "jbnu-1"}))[0] == 400
    bad = event(EMAIL, "PUT")
    bad["body"] = "{JSON 아님"
    assert call(bad)[0] == 400
    assert call(event(EMAIL, "DELETE", query={"id": "../etc"}))[0] == 400
    assert call(event(EMAIL, "DELETE"))[0] == 400
    assert call(event(EMAIL, "POST"))[0] == 405
