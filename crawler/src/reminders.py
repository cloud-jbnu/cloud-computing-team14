"""북마크한 글 마감 리마인더 DM (하루 한 번, 한국 오전 9시).

크롤러 Lambda를 {"mode": "daily"}로 부르는 두 번째 일정(infra/template.yaml의 Daily)이 실행합니다.

  1. 북마크 테이블(BOOKMARKS_TABLE)에서 디스코드 사용자(discordId가 있는 줄)의 북마크를 모읍니다.
     이메일로 로그인한 사용자는 DM을 받을 수 없어 빠집니다.
  2. 북마크한 글을 ItemsTable에서 읽어, 마감이 REMIND_DAYS(3일 뒤, 1일 뒤)인 글만 고릅니다. 숨긴 글은 뺍니다.
  3. 사용자마다 DM 한 통으로 묶어 보냅니다 (notify.py와 같은 방식).

하루에 한 번만 돌기 때문에 같은 마감을 두 번 알리지 않습니다 (D-3에 한 번, D-1에 한 번).

로컬 확인:
  python src/reminders.py     예시 북마크로 보낼 메시지만 출력 (디스코드에 보내지 않음)
"""
import os
from datetime import date, datetime

import notify

REMIND_DAYS = (3, 1)


def load_bookmarks(table):
    """{디스코드 사용자 ID: [글 id, ...]} — 디스코드 사용자의 북마크만."""
    result, kwargs = {}, {"ProjectionExpression": "itemId, discordId"}
    while True:
        res = table.scan(**kwargs)
        for row in res["Items"]:
            if row.get("discordId"):
                result.setdefault(str(row["discordId"]), []).append(row["itemId"])
        if "LastEvaluatedKey" not in res:
            return result
        kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]


def load_items(db, table_name, ids):
    """{글 id: 글} — ItemsTable에서 BatchGetItem으로 100개씩 읽습니다."""
    ids = list(dict.fromkeys(ids))
    names = {"#t": "title", "#u": "url", "#d": "deadline", "#c": "category", "#s": "source", "#h": "hidden"}
    found = {}
    for start in range(0, len(ids), 100):
        request = {table_name: {
            "Keys": [{"id": i} for i in ids[start:start + 100]],
            "ProjectionExpression": "id, " + ", ".join(names),
            "ExpressionAttributeNames": names,
        }}
        while request:
            res = db.meta.client.batch_get_item(RequestItems=request)
            for row in res["Responses"].get(table_name, []):
                found[row["id"]] = row
            request = res.get("UnprocessedKeys") or None
    return found


def days_left(item, today):
    try:
        return (datetime.strptime(item["deadline"], "%Y-%m-%d").date() - today).days
    except (KeyError, TypeError, ValueError):
        return None


def due(bookmarks, items, today):
    """{사용자 ID: [(글, 남은 날), ...]} — 마감이 REMIND_DAYS인 글만, 마감 가까운 순."""
    result = {}
    for user, ids in bookmarks.items():
        picked = []
        for i in dict.fromkeys(ids):
            item = items.get(i)
            if not item or item.get("hidden"):
                continue
            left = days_left(item, today)
            if left in REMIND_DAYS:
                picked.append((item, left))
        if picked:
            result[user] = sorted(picked, key=lambda pair: (pair[1], pair[0].get("title", "")))
    return result


def format_message(entries):
    """entries = [(글, 남은 날), ...] → DM 본문 한 통."""
    text = f"⏰ 북마크한 글 {len(entries)}건의 마감이 다가와요"
    shown = 0
    for item, left in entries[:notify.MAX_ITEMS_PER_DM]:
        label = notify.CATEGORY_LABEL.get(item.get("category"), "")
        when = "내일 마감" if left == 1 else f"마감 D-{left}"
        block = (
            f"\n\n**[{notify._escape(item.get('title', ''))}](<{item['url']}>)**\n"
            f"{label} · {notify._escape(item.get('source', ''))} · **{when}** ({item['deadline']})"
        )
        if len(text) + len(block) > notify.MAX_LENGTH - 40:
            break
        text += block
        shown += 1
    if shown < len(entries):
        text += f"\n\n외 {len(entries) - shown}건은 웹의 북마크에서 확인해 주세요."
    return text


def run(today=None, db=None, token=None, session=None):
    """리마인더를 보내고 {"users", "sent", "failed"} 개수를 돌려줍니다. 실패해도 예외를 밖으로 내지 않습니다."""
    stats = {"users": 0, "sent": 0, "failed": 0}
    token = token if token is not None else os.environ.get("DISCORD_BOT_TOKEN", "")
    if not token:
        print("리마인더 건너뜀: DISCORD_BOT_TOKEN이 없음")
        return stats
    today = today or datetime.now(notify.KST).date()
    try:
        if db is None:
            import boto3
            db = boto3.resource("dynamodb")
        bookmarks = load_bookmarks(db.Table(os.environ["BOOKMARKS_TABLE"]))
        items = load_items(db, os.environ["ITEMS_TABLE"], [i for ids in bookmarks.values() for i in ids])
    except Exception as e:  # 테이블을 못 읽으면 오늘은 건너뜀 (다시 시도하면 DM이 두 번 갈 수 있어서)
        print(f"리마인더 준비 실패: {type(e).__name__}: {e}")
        return stats
    targets = due(bookmarks, items, today)
    stats["users"] = len(targets)
    if targets and session is None:
        import requests
        session = requests.Session()
    for user, entries in targets.items():
        try:
            notify.send_dm(session, token, user, format_message(entries))
            stats["sent"] += 1
        except Exception as e:  # 한 사람 실패해도 나머지는 계속
            stats["failed"] += 1
            print(f"리마인더 DM 실패 (사용자 {user}): {e}")
    print(f"리마인더: 대상 {stats['users']}명 → 보냄 {stats['sent']}, 실패 {stats['failed']}")
    return stats


if __name__ == "__main__":
    sample_today = date(2026, 12, 18)
    sample_items = {
        "a": {"id": "a", "category": "contest", "source": "예시 주최", "title": "겨울 해커톤 참가자 모집",
              "deadline": "2026-12-21", "url": "https://example.com/a"},
        "b": {"id": "b", "category": "jobs", "source": "예시 회사", "title": "백엔드 인턴 채용",
              "deadline": "2026-12-19", "url": "https://example.com/b"},
    }
    for user, entries in due({"111": ["a", "b"]}, sample_items, sample_today).items():
        print(f"── 사용자 {user}\n{format_message(entries)}\n")
