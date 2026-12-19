"""새 글 디스코드 DM 알림.

crawler가 새로 저장한 글을 받아, 키워드를 구독한 사용자와 내 학교 공지 DM을 켠 사용자에게 DM을 보냅니다.
봇이 디스코드에 계속 접속해 있을 필요 없이 REST API만 씁니다.

  1. 구독 테이블(SUBSCRIPTIONS_TABLE)을 읽어 키워드 → 사용자 목록을 만듭니다.
  2. 새 글의 제목·출처·구분(subtype)에 키워드가 들어 있으면 (대소문자 무시) 그 사용자에게 보낼 글로 모읍니다.
     키워드가 "분야:보안", "카테고리:취업·인턴" 모양이면 글자 대신 글의 fields·category로 맞춥니다 (봇 /구독의 분야·카테고리).
  3. 웹에서 "내 학교"를 정한 사용자(PROFILES_TABLE에 discordId가 있는 줄)는 학교 공지 중 내 학교 글만 받습니다.
     학교를 정하지 않은 사용자는 예전처럼 모든 학교 공지를 받습니다.
  4. "내 학교 새 공지 DM 받기"(schoolDm)를 켠 사용자에게는 키워드와 상관없이 내 학교 새 공지를 더합니다.
     학년(grade)을 정했으면 대상 학년(Item의 grades)이 분명히 다른 공지는 뺍니다. grades가 비어 있으면 모든 학년 대상입니다.
  5. 사용자마다 DM 한 통으로 묶어 보냅니다. 같은 글이 키워드와 내 학교로 두 번 걸려도 한 번만 넣습니다.
  6. 웹 "내 설정"의 DM 빈도(dmMode)를 따릅니다.
     - instant(기본, 설정 안 한 사용자 포함): 바로 보냄
     - daily: 보내지 않고 DM 대기함(DM_QUEUE_TABLE)에 넣어 둠 → 오전 9시 하루 한 번 실행에서 digest.py가 모아서 보냄
       대기함에 못 넣으면 잃어버리지 않게 바로 보냅니다.
     - off: 보내지 않음 (북마크 마감 리마인더는 reminders.py가 따로 보냄)

주의
  - 봇과 같은 서버에 있는 사용자에게만 DM을 보낼 수 있습니다. 못 보내면 로그만 남기고 넘어갑니다.
  - 게시일이 MAX_AGE_DAYS보다 오래된 글은 알리지 않습니다. 처음 배포했을 때나 새 사이트를 추가했을 때
    예전 글이 한꺼번에 "새 글"로 들어와도 알림이 쏟아지지 않게 하기 위해서입니다.

로컬 확인:
  python src/notify.py                 예시 데이터로 보낼 메시지만 출력 (디스코드에 보내지 않음)
  python src/notify.py --send <내 ID>  .env의 DISCORD_BOT_TOKEN으로 나에게 실제 DM 보내기
"""
import os
import time
from datetime import datetime, timedelta, timezone

API = "https://discord.com/api/v10"
KST = timezone(timedelta(hours=9))
MAX_AGE_DAYS = 3
MAX_ITEMS_PER_DM = 10
MAX_LENGTH = 2000  # 디스코드 메시지 글자 수 한도
# DM 받는 방식. api/src/user_profile.py, web/js/data.js의 DM_MODES와 같은 값 (tests/test_constants.py가 확인)
DM_MODES = ["instant", "daily", "off"]
QUEUE_DAYS = 3     # DM 대기함에서 못 보낸 글을 지우는 기간 (DynamoDB TTL)
QUEUED_FIELDS = ("title", "url", "source", "category", "deadline")  # 대기함에 같이 적어 둘 글 내용 (DM 본문에 쓰는 것만)
CATEGORY_LABEL = {"univ": "대학 소식", "contest": "공모전·대회", "jobs": "취업·인턴", "tech": "테크 트렌드"}
FIELD_LABEL = {"backend": "백엔드", "frontend": "프론트엔드", "ai": "AI", "data": "데이터",
               "cloud": "클라우드", "network": "네트워크", "security": "보안", "mobile": "모바일"}
# 분야·카테고리 구독: {구독 테이블의 keyword(소문자): (맞출 Item 항목, 값)}. bot/src/subscriptions.py의 TAGS와 같은 모양
TAGS = {f"분야:{label}".lower(): ("fields", id) for id, label in FIELD_LABEL.items()}
TAGS.update({f"카테고리:{label}".lower(): ("category", id) for id, label in CATEGORY_LABEL.items()})


# ── 구독 읽기 · 매칭 ───────────────────────────────────────────
def load_subscriptions(table):
    """{키워드: {사용자 ID, ...}}"""
    subs, kwargs = {}, {"ProjectionExpression": "userId, keyword"}
    while True:
        res = table.scan(**kwargs)
        for row in res["Items"]:
            subs.setdefault(row["keyword"], set()).add(str(row["userId"]))
        if "LastEvaluatedKey" not in res:
            return subs
        kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]


def load_profiles(table):
    """{디스코드 사용자 ID: {"school", "schoolDm", "grade", "dmMode"}} — 웹에서 내 설정을 저장한 디스코드 사용자만."""
    profiles, kwargs = {}, {"ProjectionExpression": "discordId, school, schoolDm, grade, dmMode"}
    while True:
        res = table.scan(**kwargs)
        for row in res["Items"]:
            if row.get("discordId"):
                profiles[str(row["discordId"])] = {
                    "school": row.get("school"), "schoolDm": bool(row.get("schoolDm")), "grade": row.get("grade"),
                    "dmMode": row.get("dmMode") if row.get("dmMode") in DM_MODES else "instant",
                }
        if "LastEvaluatedKey" not in res:
            return profiles
        kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]


def schools_of(profiles):
    """{디스코드 사용자 ID: 내 학교} — 학교를 정한 사용자만. "other"(목록에 없는 학교)도 그대로 둡니다."""
    return {user: p["school"] for user, p in profiles.items() if p.get("school")}


def only_my_school(targets, schools):
    """학교를 정한 사용자에게서 다른 학교 공지를 뺍니다. 남는 글이 없는 사용자는 목록에서 빠집니다."""
    result = {}
    for user, matches in targets.items():
        school = schools.get(user)
        if school:
            matches = [(it, kws) for it, kws in matches if it.get("category") != "univ" or it.get("subtype") == school]
        if matches:
            result[user] = matches
    return result


def for_my_grade(item, grade):
    """대상 학년이 적힌 공지는 내 학년이 들어 있을 때만. 학년을 안 정했거나 대상이 없으면(모든 학년) 통과."""
    grades = item.get("grades") or []
    return not grade or not grades or grade in grades


def school_targets(items, profiles):
    """{사용자 ID: [(글, []), ...]} — schoolDm을 켠 사용자에게 보낼 내 학교 새 공지. 키워드 목록은 비워 둡니다."""
    result = {}
    for user, p in profiles.items():
        if not p.get("schoolDm") or not p.get("school"):
            continue
        mine = [(it, []) for it in items
                if it.get("category") == "univ" and it.get("subtype") == p["school"] and for_my_grade(it, p.get("grade"))]
        if mine:
            result[user] = mine
    return result


def merge(items, *target_maps):
    """여러 {사용자: [(글, 키워드)]}를 합칩니다. 같은 글은 한 번만, 키워드는 모아서, 글 순서는 items 순서대로."""
    order = {it["id"]: i for i, it in enumerate(items)}
    merged = {}
    for targets in target_maps:
        for user, matches in targets.items():
            mine = merged.setdefault(user, {})
            for it, kws in matches:
                if it["id"] in mine:
                    mine[it["id"]] = (it, sorted(set(mine[it["id"]][1]) | set(kws)))
                else:
                    mine[it["id"]] = (it, list(kws))
    return {user: sorted(m.values(), key=lambda pair: order.get(pair[0]["id"], len(order))) for user, m in merged.items()}


def is_recent(item, today=None):
    today = today or datetime.now(KST).date()
    try:
        posted = datetime.strptime(item["date"], "%Y-%m-%d").date()
    except (KeyError, ValueError):
        return False
    return (today - posted).days <= MAX_AGE_DAYS


def hit(keyword, item, text):
    """이 글이 구독(소문자 키워드)에 맞는지. text는 글자를 찾을 소문자 문장."""
    if keyword not in TAGS:
        return keyword in text
    key, value = TAGS[keyword]
    return value in (item.get("fields") or []) if key == "fields" else item.get(key) == value


def match(items, subs):
    """{사용자 ID: [(글, [맞은 키워드...]), ...]} — 글 순서는 들어온 순서 그대로."""
    lowered = [(kw, kw.lower(), users) for kw, users in subs.items()]
    result = {}
    for item in items:
        text = f"{item.get('title', '')} {item.get('source', '')} {item.get('subtype', '')}".lower()
        hits = {}  # 사용자 ID → 이 글에서 맞은 키워드
        for kw, kw_lower, users in lowered:
            if hit(kw_lower, item, text):
                for user in users:
                    hits.setdefault(user, []).append(kw)
        for user, kws in hits.items():
            result.setdefault(user, []).append((item, sorted(kws)))
    return result


# ── 메시지 만들기 ──────────────────────────────────────────────
def _escape(text):
    """제목에 든 마크다운 기호가 서식으로 바뀌거나 링크가 깨지지 않게 막습니다."""
    for ch in "\\*_~`|[]>#":
        text = text.replace(ch, "\\" + ch)
    return text


def format_message(matches, digest=False):
    """matches = [(글, [키워드...]), ...] → DM 본문 한 통. 키워드가 빈 글은 내 학교 공지 DM으로 온 글입니다.

    digest면 "하루 한 번" 모음 DM 제목을 씁니다.
    """
    by_keyword = sum(1 for _, kws in matches if kws)
    has_tag = any(kw.lower() in TAGS for _, kws in matches for kw in kws)
    subs = "구독" if has_tag else "구독 키워드"   # 분야·카테고리 구독이 섞이면 "키워드"라고 하지 않음
    if by_keyword == len(matches):
        icon, what = "🔔", f"{subs}에 맞는 새 글"
    elif by_keyword == 0:
        icon, what = "🏫", "내 학교 새 공지"
    else:
        icon, what = "🔔", f"{subs}·내 학교 새 글"
    text = f"📬 하루 모음 · {what} {len(matches)}건" if digest else f"{icon} {what} {len(matches)}건"
    shown = 0
    for item, kws in matches[:MAX_ITEMS_PER_DM]:
        label = CATEGORY_LABEL.get(item.get("category"), "")
        deadline = f" · 마감 {item['deadline']}" if item.get("deadline") else ""
        kind = "구독" if any(kw.lower() in TAGS for kw in kws) else "키워드"
        why = f"{kind} `{', '.join(kws)}`" if kws else "내 학교 공지"
        block = (
            f"\n\n**[{_escape(item['title'])}](<{item['url']}>)**\n"  # <주소>: 미리보기 카드 끄기
            f"{label} · {_escape(item['source'])}{deadline} · {why}"
        )
        if len(text) + len(block) > MAX_LENGTH - 40:  # 끝에 붙일 "외 N건" 자리 남기기
            break
        text += block
        shown += 1
    if shown < len(matches):
        text += f"\n\n외 {len(matches) - shown}건은 웹에서 확인해 주세요."
    return text


# ── 디스코드 REST API ──────────────────────────────────────────
class DiscordError(Exception):
    pass


def _request(session, method, path, token, payload, retries=3):
    for _ in range(retries):
        res = session.request(
            method, f"{API}{path}", json=payload, timeout=10,
            headers={"Authorization": f"Bot {token}", "User-Agent": "csradar-bot (https://github.com, 1.0)"},
        )
        if res.status_code == 429:  # 요청 한도 초과: 디스코드가 알려준 시간만큼 기다렸다 다시
            wait = float(res.json().get("retry_after", 1))
            time.sleep(min(wait, 10))
            continue
        if res.status_code >= 400:
            raise DiscordError(f"HTTP {res.status_code} {res.text[:200]}")
        return res.json()
    raise DiscordError("요청 한도 초과로 재시도 실패")


def send_dm(session, token, user_id, content):
    channel = _request(session, "POST", "/users/@me/channels", token, {"recipient_id": user_id})
    _request(session, "POST", f"/channels/{channel['id']}/messages", token, {
        "content": content,
        "allowed_mentions": {"parse": []},  # 제목에 @everyone 같은 게 있어도 멘션되지 않게
    })


# ── DM 대기함 ("하루 한 번") ───────────────────────────────────
def split_by_mode(targets, profiles):
    """({바로 보낼 사용자: 글}, {대기함에 넣을 사용자: 글}, 끈 사용자 수). 설정이 없는 사용자는 바로."""
    now, later, off = {}, {}, 0
    for user, matches in targets.items():
        mode = (profiles.get(user) or {}).get("dmMode", "instant")
        if mode == "off":
            off += 1
        elif mode == "daily":
            later[user] = matches
        else:
            now[user] = matches
    return now, later, off


def queue_rows(user, matches, now=None):
    """대기함 줄. 글 내용도 적어 두어 보낼 때 ItemsTable을 다시 읽지 않습니다."""
    now = now or datetime.now(timezone.utc)
    expires = int(now.timestamp()) + QUEUE_DAYS * 86400
    rows = []
    for i, (item, kws) in enumerate(matches):
        rows.append({
            "discordId": user, "itemId": item["id"], "keywords": list(kws),
            "item": {k: item[k] for k in QUEUED_FIELDS if item.get(k)},
            "queuedAt": f"{now.isoformat(timespec='seconds')}#{i:03d}",   # 같은 실행 안에서도 글 순서를 지키게
            "expiresAt": expires,
        })
    return rows


def queue(table, later):
    """{사용자: 글}을 대기함에 넣습니다. 넣은 사용자 수를 돌려줍니다."""
    with table.batch_writer(overwrite_by_pkeys=["discordId", "itemId"]) as batch:
        for user, matches in later.items():
            for row in queue_rows(user, matches):
                batch.put_item(Item=row)
    return len(later)


# ── 진입점 ─────────────────────────────────────────────────────
def notify(new_items, table=None, token=None, session=None, profiles_table=None, queue_table=None):
    """새로 저장된 글로 DM을 보내거나 대기함에 넣고 {"users", "sent", "failed", "queued", "off"} 개수를 돌려줍니다.

    users는 받을 글이 있는 사용자 수, queued는 "하루 한 번"이라 대기함에 넣은 사용자 수, off는 DM을 끈 사용자 수입니다.
    """
    stats = {"users": 0, "sent": 0, "failed": 0, "queued": 0, "off": 0}
    token = token if token is not None else os.environ.get("DISCORD_BOT_TOKEN", "")
    if not token:
        print("알림 건너뜀: DISCORD_BOT_TOKEN이 없음")
        return stats

    recent = [it for it in new_items if is_recent(it)]
    if not recent:
        return stats

    if table is None:
        import boto3
        table = boto3.resource("dynamodb").Table(os.environ["SUBSCRIPTIONS_TABLE"])
    targets = match(recent, load_subscriptions(table))
    profiles = {}
    try:
        if profiles_table is None and os.environ.get("PROFILES_TABLE"):
            import boto3
            profiles_table = boto3.resource("dynamodb").Table(os.environ["PROFILES_TABLE"])
        if profiles_table is not None:
            profiles = load_profiles(profiles_table)
            targets = merge(recent, only_my_school(targets, schools_of(profiles)), school_targets(recent, profiles))
    except Exception as e:  # 내 설정을 못 읽으면 예전처럼 키워드 DM만 바로, 학교 공지는 모두에게
        print(f"내 설정 읽기 실패: {e}")
    stats["users"] = len(targets)
    if not targets:
        return stats

    send_now, later, stats["off"] = split_by_mode(targets, profiles)
    if later:
        try:
            if queue_table is None:
                import boto3
                queue_table = boto3.resource("dynamodb").Table(os.environ["DM_QUEUE_TABLE"])
            stats["queued"] = queue(queue_table, later)
        except Exception as e:  # 대기함에 못 넣으면 잃어버리지 않게 바로 보냄
            print(f"DM 대기함 넣기 실패, 바로 보냄: {type(e).__name__}: {e}")
            send_now.update(later)

    if send_now and session is None:
        import requests
        session = requests.Session()
    for user_id, matches in send_now.items():
        try:
            send_dm(session, token, user_id, format_message(matches))
            stats["sent"] += 1
        except Exception as e:  # 한 사람 실패(DM 차단, 서버에 없음 등)해도 나머지는 계속
            stats["failed"] += 1
            print(f"DM 실패 (사용자 {user_id}): {e}")
    print(f"알림: 대상 {stats['users']}명 → 보냄 {stats['sent']}, 실패 {stats['failed']}, "
          f"하루 모음 {stats['queued']}, 끔 {stats['off']}")
    return stats


if __name__ == "__main__":
    import sys

    today = datetime.now(KST).strftime("%Y-%m-%d")
    sample_items = [
        {"id": "t1", "category": "contest", "subtype": "해커톤", "source": "예시 주최", "title": "겨울 해커톤 참가자 모집",
         "fields": [], "date": today, "deadline": today, "url": "https://example.com/1"},
        {"id": "t2", "category": "contest", "subtype": "CTF", "source": "정보보호 동아리", "title": "화이트햇 CTF 예선 접수",
         "fields": ["security"], "date": today, "url": "https://example.com/2"},
    ]

    if len(sys.argv) == 3 and sys.argv[1] == "--send":
        from dotenv import load_dotenv
        load_dotenv()

        class FakeTable:  # 구독 테이블 대신: 나 혼자 "해커톤", "ctf"를 구독한 것으로
            def scan(self, **_):
                return {"Items": [{"userId": sys.argv[2], "keyword": "해커톤"}, {"userId": sys.argv[2], "keyword": "ctf"}]}

        notify(sample_items, table=FakeTable())
    else:
        subs = {"해커톤": {"111"}, "ctf": {"111", "222"}}
        for user, matches in match(sample_items, subs).items():
            print(f"── 사용자 {user}\n{format_message(matches)}\n")
