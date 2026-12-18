"""/me/profile — 로그인한 사용자의 "내 설정"(학교 + 관심 분야 + 학년 + 지역 + 학교 공지 DM + DM 빈도). 이메일·디스코드 로그인 모두 씁니다.

  GET /me/profile  → {"school": "전북대" | "other" | null, "requestedSchool": "..." | null, "fields": ["backend", ...],
                      "grade": "1" | ... | "graduate" | null, "region": "전북" | null, "schoolDm": false,
                      "dmMode": "instant" | "daily" | "off"}
  PUT /me/profile  {"school": "전북대", "requestedSchool": null, "fields": ["ai"], "grade": "2", "region": "전북",
                    "schoolDm": true, "dmMode": "daily"}  → 저장한 값

- school은 schools.SCHOOLS 중 하나, 목록에 없는 학교면 "other", 고르지 않으면 null입니다.
- "other"일 때 requestedSchool에 다니는 학교 이름을 적을 수 있습니다 (어느 학교 요청이 많은지 보려고).
- fields는 관심 분야(FIELDS 중 여러 개)로, 웹의 "나를 위한 추천"이 씁니다.
- grade는 학년(GRADES 중 하나, "graduate"는 졸업생·취준생)으로, 추천과 학교 공지 DM이 학년에 맞는 글을 고를 때 씁니다.
- region은 지내는 지역(REGIONS의 시·도 하나)으로, 추천이 가까운 오프라인 행사·채용을 올릴 때 씁니다.
- schoolDm이 true면 크롤러가 내 학교 새 공지를 키워드와 상관없이 DM으로 보냅니다. 목록에 있는 학교를 정했을 때만 저장하고,
  DM은 디스코드로 로그인한 사용자(discordId가 있는 줄)만 받을 수 있습니다.
- dmMode는 키워드·학교 공지 DM을 받는 방식입니다. "instant"(새 글이 올라오면 바로, 기본), "daily"(하루 한 번 오전 9시에 모아서),
  "off"(받지 않음). 북마크 마감 리마인더는 "off"여도 보냅니다. "instant"는 저장하지 않습니다 (없으면 instant).
- PUT에 fields·grade·region·schoolDm·dmMode가 없으면 저장된 값을 그대로 둡니다 (그 항목을 모르는 예전 웹이 학교만 바꿔도 지워지지 않게).
- 웹은 학교로 "대학 소식"을 내 학교 글만 보여 주고, 크롤러(notify.py)는 학교 공지 DM을 내 학교 글로만 보냅니다.
  크롤러가 디스코드 사용자 ID로 찾을 수 있게 디스코드 사용자는 discordId도 같이 저장합니다.

ProfilesTable 한 줄: {userId(Cognito sub), school?, requestedSchool?, fields?, grade?, region?, schoolDm?, dmMode?, discordId?, updatedAt}
학교도 관심 분야도 학년도 지역도 없고 DM 빈도가 기본값이면 줄을 지웁니다.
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
# 학년. "graduate"는 졸업생·취준생. web/js/data.js의 GRADES와 같은 값 (crawler/tests/test_constants.py가 확인)
GRADES = ["1", "2", "3", "4", "graduate"]
# 지역(시·도). crawler/src/common/item.py의 REGIONS, web/js/data.js의 REGIONS와 같은 값 (crawler/tests/test_constants.py가 확인)
REGIONS = ["서울", "경기", "인천", "강원", "대전", "세종", "충북", "충남", "광주", "전북", "전남",
           "대구", "경북", "부산", "울산", "경남", "제주"]
# DM 받는 방식. crawler/src/notify.py의 DM_MODES, web/js/data.js의 DM_MODES와 같은 값 (crawler/tests/test_constants.py가 확인)
DM_MODES = ["instant", "daily", "off"]
DEFAULT_DM_MODE = "instant"
# PUT 본문에 없으면 저장된 값을 그대로 두는 항목
KEPT = ("fields", "grade", "region", "schoolDm", "dmMode")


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
    """PUT 본문을 검사해 저장할 {"school", "requestedSchool", "fields", "grade", "region", "schoolDm", "dmMode"}로.
    쓸 수 없으면 ValueError.

    fields·grade·region·schoolDm·dmMode가 본문에 없으면 None(저장된 값을 그대로 둠)입니다.
    grade·region을 지우려면 null 대신 ""를 보냅니다 (null은 "모름"과 구별이 안 돼서).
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
    grade = data.get("grade")
    if grade is not None and grade != "" and grade not in GRADES:
        raise ValueError(f"grade는 {', '.join(GRADES)} 중 하나여야 해요.")
    region = data.get("region")
    if region is not None and region != "" and region not in REGIONS:
        raise ValueError(f"region은 {', '.join(REGIONS)} 중 하나여야 해요.")
    school_dm = data.get("schoolDm")
    if school_dm is not None and not isinstance(school_dm, bool):
        raise ValueError("schoolDm은 true 또는 false여야 해요.")
    dm_mode = data.get("dmMode")
    if dm_mode is not None and dm_mode not in DM_MODES:
        raise ValueError(f"dmMode는 {', '.join(DM_MODES)} 중 하나여야 해요.")
    return {"school": school, "requestedSchool": requested, "fields": fields, "grade": grade, "region": region,
            "schoolDm": school_dm, "dmMode": dm_mode}


def view(row):
    row = row or {}
    return {
        "school": row.get("school"),
        "requestedSchool": row.get("requestedSchool"),
        "fields": list(row.get("fields") or []),
        "grade": row.get("grade"),
        "region": row.get("region"),
        "schoolDm": bool(row.get("schoolDm")) and row.get("school") in SCHOOLS,
        "dmMode": row.get("dmMode") if row.get("dmMode") in DM_MODES else DEFAULT_DM_MODE,
    }


def get_profile(table, uid):
    return table.get_item(Key={"userId": uid}).get("Item")


def save_profile(table, uid, profile, discord=None, now=None):
    """학교도 관심 분야도 학년도 지역도 없고 DM 빈도가 기본값이면 줄을 지웁니다 (설정 안 함 = 기본 동작).

    profile의 fields·grade·region·schoolDm·dmMode가 None이면 저장된 값을 그대로 씁니다.
    """
    profile = dict(profile)
    if any(profile[k] is None for k in KEPT):
        stored = view(get_profile(table, uid))
        for k in KEPT:
            if profile[k] is None:
                profile[k] = stored[k]
    fields, grade, region = profile["fields"], profile["grade"] or None, profile["region"] or None
    dm_mode = profile["dmMode"] if profile["dmMode"] in DM_MODES else DEFAULT_DM_MODE
    if profile["school"] is None and not fields and not grade and not region and dm_mode == DEFAULT_DM_MODE:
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
    if grade:
        row["grade"] = grade
    if region:
        row["region"] = region
    if profile["schoolDm"] and profile["school"] in SCHOOLS:   # "other"는 받을 공지가 없음
        row["schoolDm"] = True
    if dm_mode != DEFAULT_DM_MODE:
        row["dmMode"] = dm_mode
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
