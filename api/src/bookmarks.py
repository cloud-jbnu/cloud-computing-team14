"""/me/bookmarks — 로그인한 사용자의 북마크. 이메일·디스코드 로그인 모두 씁니다.

  GET    /me/bookmarks                 → {"ids": ["jbnu-1", ...], "owner": "<Cognito sub>"}
  PUT    /me/bookmarks  {"ids": [...]} → 추가 후 전체 목록 (여러 개를 한 번에: 브라우저에 있던 북마크를 처음 올릴 때)
  DELETE /me/bookmarks?id=jbnu-1       → 삭제 후 전체 목록

- 웹은 로그인하지 않아도 북마크를 브라우저에 저장하고, 로그인하면 이 목록과 맞춥니다 (owner로 어느 계정과 맞췄는지 기억).
- 저장된 글(ItemsTable)에 있는 id만 받습니다. 없는 글이나 형식이 틀린 id는 건너뛰고, 사용자당 MAX_BOOKMARKS개까지입니다.
- 디스코드 사용자는 줄마다 discordId도 저장해, 크롤러의 마감 리마인더(reminders.py)가 DM을 보낼 수 있게 합니다.

BookmarksTable 한 줄: {userId(Cognito sub), itemId, savedAt, discordId?}
"""
import base64
import json
import os
import re
from datetime import datetime, timezone

from claims import discord_id, user_sub

MAX_BOOKMARKS = 200
MAX_PER_REQUEST = 200
ID_RE = re.compile(r"^[0-9A-Za-z._-]{1,200}$")   # crawler/src/common/item.py의 make_id가 만드는 모양


def _response(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json; charset=utf-8"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def _body(event):
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def clean_ids(raw):
    """형식이 맞는 id만, 중복 없이 받은 순서대로. 목록이 아니면 ValueError."""
    if not isinstance(raw, list):
        raise ValueError("ids는 글 id 배열이어야 해요.")
    return [i for i in dict.fromkeys(raw) if isinstance(i, str) and ID_RE.match(i)][:MAX_PER_REQUEST]


def list_ids(table, uid):
    from boto3.dynamodb.conditions import Key

    ids, kwargs = [], {"KeyConditionExpression": Key("userId").eq(uid), "ProjectionExpression": "itemId"}
    while True:
        res = table.query(**kwargs)
        ids.extend(row["itemId"] for row in res["Items"])
        if "LastEvaluatedKey" not in res:
            return ids
        kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]


def existing(db, items_table_name, ids):
    """ids 중 ItemsTable에 있는 것만 (BatchGetItem은 100개씩)."""
    found = set()
    for start in range(0, len(ids), 100):
        request = {items_table_name: {"Keys": [{"id": i} for i in ids[start:start + 100]], "ProjectionExpression": "id"}}
        while request:
            res = db.meta.client.batch_get_item(RequestItems=request)
            found.update(row["id"] for row in res["Responses"].get(items_table_name, []))
            request = res.get("UnprocessedKeys") or None
    return found


def add(table, db, items_table_name, uid, ids, discord=None, now=None):
    """새 id 중 있는 글만 넣습니다. 한도를 넘는 것은 건너뜁니다. 넣은 개수를 돌려줍니다."""
    saved = set(list_ids(table, uid))
    new = [i for i in ids if i not in saved]
    if not new:
        return 0
    known = existing(db, items_table_name, new)
    room = MAX_BOOKMARKS - len(saved)
    new = [i for i in new if i in known][:max(room, 0)]
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    with table.batch_writer() as batch:
        for i in new:
            row = {"userId": uid, "itemId": i, "savedAt": stamp}
            if discord:
                row["discordId"] = discord
            batch.put_item(Item=row)
    return len(new)


def lambda_handler(event, context):
    uid = user_sub(event)
    if not uid:
        return _response(401, {"message": "로그인이 필요해요."})

    import boto3
    db = boto3.resource("dynamodb")
    table = db.Table(os.environ["BOOKMARKS_TABLE"])
    method = event.get("requestContext", {}).get("http", {}).get("method")
    try:
        if method == "PUT":
            try:
                data = _body(event)
            except ValueError:
                return _response(400, {"message": "요청 형식이 맞지 않아요."})
            try:
                ids = clean_ids(data.get("ids"))
            except ValueError as e:
                return _response(400, {"message": str(e)})
            add(table, db, os.environ["ITEMS_TABLE"], uid, ids, discord_id(event))
        elif method == "DELETE":
            item_id = (event.get("queryStringParameters") or {}).get("id")
            if not isinstance(item_id, str) or not ID_RE.match(item_id):
                return _response(400, {"message": "지울 글 id를 id로 넘겨 주세요."})
            table.delete_item(Key={"userId": uid, "itemId": item_id})
        elif method != "GET":
            return _response(405, {"message": "지원하지 않는 요청이에요."})
        return _response(200, {"ids": list_ids(table, uid), "owner": uid})
    except Exception as e:
        print(f"북마크 처리 실패: {type(e).__name__}: {e}")
        return _response(500, {"message": "북마크를 처리하지 못했어요."})
