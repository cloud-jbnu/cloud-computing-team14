"""/me/profile — 로그인한 사용자의 "내 설정"(학교 + 관심 분야). 이메일·디스코드 로그인 모두 씁니다.

  GET /me/profile  → {"school": "전북대" | "other" | null, "requestedSchool": "..." | null, "fields": ["backend", ...]}
  PUT /me/profile  {"school": "전북대" | "other" | null, "requestedSchool": "카이스트", "fields": ["ai"]}  → 저장한 값

- school은 schools.SCHOOLS 중 하나, 목록에 없는 학교면 "other", 고르지 않으면 null입니다.
- "other"일 때 requestedSchool에 다니는 학교 이름을 적을 수 있습니다 (어느 학교 요청이 많은지 보려고).
- fields는 관심 분야(FIELDS 중 여러 개)로, 웹의 "나를 위한 추천"이 씁니다. PUT에 fields가 없으면 저장된 값을 그대로 둡니다
  (관심 분야를 모르는 예전 웹이 학교만 바꿔도 지워지지 않게).
- 웹은 학교로 "대학 소식"을 내 학교 글만 보여 주고, 크롤러(notify.py)는 학교 공지 DM을 내 학교 글로만 보냅니다.
  크롤러가 디스코드 사용자 ID로 찾을 수 있게 디스코드 사용자는 discordId도 같이 저장합니다.

ProfilesTable 한 줄: {userId(Cognito sub), school?, requestedSchool?, fields?, discordId?, updatedAt}
학교도 관심 분야도 없으면 줄을 지웁니다.
"""
import base64
import json
import os
from datetime import datetime, timezone

from claims import discord_id, user_sub
from schools import OTHER, SCHOOLS

MAX_REQUEST = 30
# 관심 분야. crawler/src/common/item.py의 FIELDS, web/js/data.js의 FIELDS와 같은 값 (crawler/tests/test_constants.py가 확인)
FIELDS = ["backend", "frontend", "ai", "data", "cloud", "network", "security", "mobile"]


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


def clean(data):
    """PUT 본문을 검사해 저장할 {"school", "requestedSchool", "fields"}로. 쓸 수 없으면 ValueError.

    fields가 본문에 없으면 None(저장된 값을 그대로 둠)입니다.
    """
    school = data.get("school")
    if school is not None and school not in SCHOOLS and school != OTHER:
        raise ValueError(f"school은 {', '.join(SCHOOLS)}, {OTHER}, null 중 하나여야 해요.")
    requested = data.get("requestedSchool")
    if school != OTHER or not isinstance(requested, str):
        requested = None
    else:
        requested = " ".join(requested.split())[:MAX_REQUEST] or None
    fields = data.get("fields")
    if fields is not None:
        if not isinstance(fields, list) or any(f not in FIELDS for f in fields):
            raise ValueError(f"fields는 {', '.join(FIELDS)} 중에서 고른 배열이어야 해요.")
        fields = [f for f in FIELDS if f in fields]   # 중복을 빼고 정해진 순서로
    return {"school": school, "requestedSchool": requested, "fields": fields}


def view(row):
    row = row or {}
    return {"school": row.get("school"), "requestedSchool": row.get("requestedSchool"), "fields": list(row.get("fields") or [])}


def get_profile(table, uid):
    return table.get_item(Key={"userId": uid}).get("Item")


def save_profile(table, uid, profile, discord=None, now=None):
    """학교도 관심 분야도 없으면 줄을 지웁니다 (설정 안 함 = 기본 동작).

    profile["fields"]가 None이면 저장된 관심 분야를 그대로 씁니다.
    """
    fields = profile["fields"]
    if fields is None:
        fields = view(get_profile(table, uid))["fields"]
    if profile["school"] is None and not fields:
        table.delete_item(Key={"userId": uid})
        return view(None)
    row = {
        "userId": uid,
        "updatedAt": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
    }
    if profile["school"]:
        row["school"] = profile["school"]
    if profile["requestedSchool"]:
        row["requestedSchool"] = profile["requestedSchool"]
    if fields:
        row["fields"] = fields
    if discord:
        row["discordId"] = discord
    table.put_item(Item=row)
    return view(row)


def lambda_handler(event, context):
    uid = user_sub(event)
    if not uid:
        return _response(401, {"message": "로그인이 필요해요."})

    import boto3
    table = boto3.resource("dynamodb").Table(os.environ["PROFILES_TABLE"])
    method = event.get("requestContext", {}).get("http", {}).get("method")
    try:
        if method == "GET":
            return _response(200, view(get_profile(table, uid)))
        if method == "PUT":
            try:
                data = _body(event)
            except ValueError:
                return _response(400, {"message": "요청 형식이 맞지 않아요."})
            try:
                profile = clean(data)
            except ValueError as e:
                return _response(400, {"message": str(e)})
            return _response(200, save_profile(table, uid, profile, discord_id(event)))
        return _response(405, {"message": "지원하지 않는 요청이에요."})
    except Exception as e:
        print(f"프로필 처리 실패: {type(e).__name__}: {e}")
        return _response(500, {"message": "내 설정을 처리하지 못했어요."})
