""""하루 한 번" DM 모음 (DM 빈도 dmMode가 daily인 사용자, 한국 오전 9시).

매시간 실행에서 notify.py가 보낼 글을 DM 대기함(DM_QUEUE_TABLE)에 넣어 두면, 크롤러 Lambda를 {"mode": "daily"}로
부르는 하루 한 번 일정(infra/template.yaml의 Daily)이 이 모듈로 모아서 보냅니다.

  1. 대기함에서 사용자마다 넣어 둔 글을 넣은 순서대로 모읍니다.
  2. 지금 DM 빈도가 "끄기"인 사용자는 보내지 않고 지웁니다 (모아 두는 사이에 끈 경우).
     "바로"로 바꾼 사용자는 이미 모아 둔 글이라 이번에 보냅니다.
  3. 사용자마다 DM 한 통으로 보내고, 보낸 글은 대기함에서 지웁니다.
     못 보낸 글(DM 차단 등)은 남겨 두어 다음 날 다시 보내고, QUEUE_DAYS가 지나면 DynamoDB TTL이 지웁니다.

로컬 확인:
  python src/digest.py     예시 대기함으로 보낼 메시지만 출력 (디스코드에 보내지 않음)
"""
import os

import notify


def load_queue(table):
    """{사용자 ID: [대기함 줄, ...]} — 넣은 순서대로."""
    result, kwargs = {}, {}
    while True:
        res = table.scan(**kwargs)
        for row in res["Items"]:
            result.setdefault(str(row["discordId"]), []).append(row)
        if "LastEvaluatedKey" not in res:
            break
        kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]
    return {user: sorted(rows, key=lambda r: str(r.get("queuedAt", ""))) for user, rows in result.items()}


def matches_of(rows):
    """대기함 줄 → notify.format_message가 받는 [(글, [키워드...]), ...]"""
    result = []
    for row in rows:
        item = dict(row.get("item") or {})
        if not item.get("title") or not item.get("url"):
            continue
        item["id"] = row["itemId"]
        result.append((item, sorted(row.get("keywords") or [])))
    return result


def remove(table, user, rows):
    with table.batch_writer() as batch:
        for row in rows:
            batch.delete_item(Key={"discordId": user, "itemId": row["itemId"]})


def run(db=None, token=None, session=None):
    """모아 둔 DM을 보내고 {"users", "sent", "failed", "off"} 개수를 돌려줍니다. 실패해도 예외를 밖으로 내지 않습니다."""
    stats = {"users": 0, "sent": 0, "failed": 0, "off": 0}
    token = token if token is not None else os.environ.get("DISCORD_BOT_TOKEN", "")
    if not token:
        print("하루 모음 건너뜀: DISCORD_BOT_TOKEN이 없음")
        return stats
    try:
        if db is None:
            import boto3
            db = boto3.resource("dynamodb")
        table = db.Table(os.environ["DM_QUEUE_TABLE"])
        queued = load_queue(table)
    except Exception as e:
        print(f"하루 모음 준비 실패: {type(e).__name__}: {e}")
        return stats
    if not queued:
        return stats

    profiles = {}
    try:
        if os.environ.get("PROFILES_TABLE"):
            profiles = notify.load_profiles(db.Table(os.environ["PROFILES_TABLE"]))
    except Exception as e:  # 못 읽으면 모아 둘 때의 설정(하루 한 번)대로 보냄
        print(f"내 설정 읽기 실패: {type(e).__name__}: {e}")

    if session is None:
        import requests
        session = requests.Session()
    for user, rows in queued.items():
        try:
            if (profiles.get(user) or {}).get("dmMode") == "off":
                stats["off"] += 1
                remove(table, user, rows)
                continue
            matches = matches_of(rows)
            if matches:
                stats["users"] += 1
                notify.send_dm(session, token, user, notify.format_message(matches, digest=True))
                stats["sent"] += 1
            remove(table, user, rows)
        except Exception as e:  # 한 사람 실패해도 나머지는 계속 (못 보낸 글은 대기함에 남음)
            stats["failed"] += 1
            print(f"하루 모음 DM 실패 (사용자 {user}): {type(e).__name__}: {e}")
    print(f"하루 모음: 대상 {stats['users']}명 → 보냄 {stats['sent']}, 실패 {stats['failed']}, 끔 {stats['off']}")
    return stats


if __name__ == "__main__":
    sample = [
        {"discordId": "111", "itemId": "a", "keywords": ["해커톤"], "queuedAt": "2026-12-18T01:35:00+00:00#000",
         "item": {"title": "겨울 해커톤 참가자 모집", "url": "https://example.com/a", "source": "예시 주최", "category": "contest"}},
        {"discordId": "111", "itemId": "b", "keywords": [], "queuedAt": "2026-12-18T05:35:00+00:00#000",
         "item": {"title": "2027학년도 1학기 수강신청 안내", "url": "https://example.com/b", "source": "전북대", "category": "univ"}},
    ]
    print(notify.format_message(matches_of(sample), digest=True))
