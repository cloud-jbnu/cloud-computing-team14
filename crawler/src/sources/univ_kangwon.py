"""강원대학교 일반공지 (학교 전체 공지, 춘천·강릉·삼척·원주 캠퍼스).

https://www.kangwon.ac.kr/ko/bbs/504/list.do  — robots.txt가 /ko/ 아래만 허용 (이 게시판은 /ko/ 아래)
표의 칸 순서: 번호 · 캠퍼스 · 제목 · 날짜 · 조회수. 작성 부서 칸이 없어 캠퍼스를 출처에 씁니다.
상단 고정 공지는 일반 목록에도 같은 글로 한 번 더 나와서 글 번호(pstSn)로 한 번만 남깁니다.
id 앞부분은 경북대(knu)와 겹치지 않게 kangwon을 씁니다.
"""
import re

from common import board, http

SCHOOL = "강원대"
LIST_URL = "https://www.kangwon.ac.kr/ko/bbs/504/list.do"
VIEW_URL = "https://www.kangwon.ac.kr/ko/bbs/504/detail.do?pstSn={number}"

_NUMBER = re.compile(r"[?&]pstSn=(\d+)")


def campus_of(text):
    """캠퍼스 칸 → 출처에 붙일 말. "강릉 원주" → "강릉·원주캠퍼스", 모든 캠퍼스("ALL")나 빈칸이면 ""."""
    names = [name for name in text.split() if name.upper() != "ALL"]
    return f"{'·'.join(names)}캠퍼스" if names else ""


def parse(html):
    items = []
    seen = set()
    for row in board.soup_of(html).select("table tbody tr"):
        link = row.select_one("a.detail-button[href]")
        number = _NUMBER.search(link["href"]) if link else None
        if not number or number[1] in seen:
            continue
        cells = row.find_all("td")
        if len(cells) < 4:
            continue
        seen.add(number[1])
        it = board.notice(
            "kangwon", SCHOOL, number[1],
            title=board.text_of(link),
            writer=campus_of(board.text_of(cells[1])),
            date_text=board.text_of(cells[3]),   # "2026.12.11"
            url=VIEW_URL.format(number=number[1]),
        )
        if it:
            items.append(it)
    return items


def fetch():
    return parse(http.get_html(LIST_URL))


def fetch_body(it):
    return board.body_text(http.get_html(it["url"]), ".info-editor-area .editor-wrap")
