"""서울대학교 일반공지 (학교 전체 공지).

https://www.snu.ac.kr/snunow/notice/genernal  — robots.txt가 일반 수집기(User-agent: *)를 허용
글이 적어(두 달에 10건 안팎) 첫 쪽만 읽어도 빠지는 글이 없습니다. 목록에 작성 부서 칸이 없어 출처는 학교 이름만 씁니다.
"""
import re

from common import board, http

SCHOOL = "서울대"
LIST_URL = "https://www.snu.ac.kr/snunow/notice/genernal"
VIEW_URL = "https://www.snu.ac.kr/snunow/notice/genernal?md=v&bbsidx={number}"

_NUMBER = re.compile(r"[?&]bbsidx=(\d+)")


def parse(html):
    items = []
    for row in board.soup_of(html).select("table tbody tr"):
        link = row.select_one("td.col-title a[href]")
        number = _NUMBER.search(link["href"]) if link else None
        if not number:
            continue
        it = board.notice(
            "snu", SCHOOL, number[1],
            title=board.text_of(link.select_one(".txt") or link),   # "새글"·"첨부파일 있음" 표시는 뺌
            writer="",
            date_text=board.text_of(row.select_one("td.col-date")),   # "2026. 12. 14."
            url=VIEW_URL.format(number=number[1]),
        )
        if it:
            items.append(it)
    return items


def fetch():
    return parse(http.get_html(LIST_URL))


def fetch_body(it):
    return board.body_text(http.get_html(it["url"]), ".board-view .content")
