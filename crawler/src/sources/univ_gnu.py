"""경상국립대학교 공지사항 (학교 전체 공지).

https://www.gnu.ac.kr/main/na/ntt/selectNttList.do?mi=1126&bbsId=1028  — robots.txt가 이 게시판을 막지 않음
표의 칸 순서: 번호 · 제목 · 부서 · 등록일. 제목 링크는 javascript라서 data-id(글 번호)로 본문 주소를 만듭니다.
부서는 "경상국립대학교 앵커사업단"처럼 학교 이름이 붙어 나와 앞의 학교 이름은 뺍니다.
"""
import re

from common import board, http

SCHOOL = "경상국립대"
LIST_URL = "https://www.gnu.ac.kr/main/na/ntt/selectNttList.do?mi=1126&bbsId=1028"
VIEW_URL = "https://www.gnu.ac.kr/main/na/ntt/selectNttInfo.do?mi=1126&bbsId=1028&nttSn={number}"

_NUMBER = re.compile(r"^\d+$")
_SCHOOL_PREFIX = re.compile(r"^경상국립대(학교)?\s*")


def parse(html):
    items = []
    for row in board.soup_of(html).select("table tbody tr"):
        link = row.select_one("a.nttInfoBtn[data-id]")
        number = link["data-id"].strip() if link else ""
        cells = row.find_all("td")
        if not _NUMBER.match(number) or len(cells) < 4:
            continue
        for mark in link.select(".sr-only"):   # 화면에 안 보이는 "새로운 글" 표시는 제목에서 뺌
            mark.decompose()
        it = board.notice(
            "gnu", SCHOOL, number,
            title=board.text_of(link),
            writer=_SCHOOL_PREFIX.sub("", board.text_of(cells[-2])),
            date_text=board.text_of(cells[-1]),   # "2026.12.16"
            url=VIEW_URL.format(number=number),
        )
        if it:
            items.append(it)
    return items


def fetch():
    return parse(http.get_html(LIST_URL))


def fetch_body(it):
    return board.body_text(http.get_html(it["url"]), ".BD_table tr.cont td")
