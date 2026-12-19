"""category·fields 목록이 여러 곳에서 어긋나지 않았는지 확인합니다.

크롤러 안에서는 common/item.py의 목록 하나만 씁니다. 웹·API·문서는 따로 배포되거나 다른 언어라
같은 목록을 복사해 두었으므로, 한쪽만 고치면 여기서 실패합니다.
"""
import re
from pathlib import Path

import channels
import notify
import summarize
from common.item import CATEGORIES, FIELDS, SCHOOLS
from sources import dev_event, jumpit, univ_cbnu, univ_gnu, univ_jbnu, univ_kangwon, univ_knu, univ_pnu, univ_snu

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def web_ids(name):
    """web/js/data.js의 window.<name> = [{ id: '...' }, ...] 에서 id만 순서대로."""
    block = re.search(rf"window\.{name}\s*=\s*\[(.*?)\];", read("web/js/data.js"), re.S)
    return re.findall(r"id:\s*'(\w+)'", block[1])


def doc_values(column):
    """docs/api.md Item 표에서 | `column` | ... | 줄의 값 목록."""
    line = next(l for l in read("docs/api.md").splitlines() if l.startswith(f"| `{column}` |"))
    return re.findall(r"`(\w+)`", line)[1:]


def test_web_uses_same_lists():
    assert web_ids("CATEGORIES") == CATEGORIES
    assert web_ids("FIELDS") == FIELDS


def test_docs_use_same_lists():
    assert doc_values("category") == CATEGORIES
    assert doc_values("fields") == FIELDS


def test_api_accepts_same_categories():
    # CATEGORIES = ("univ", ...) 상수(fix/api-items-latest 이후) 또는 예전의 category not in {...} 줄
    source = read("api/src/items.py")
    allowed = re.search(r"^CATEGORIES\s*=\s*\(([^)]*)\)", source, re.M) or re.search(r"category not in \{([^}]*)\}", source)
    assert sorted(re.findall(r'"(\w+)"', allowed[1])) == sorted(CATEGORIES)


def test_category_settings_cover_every_category():
    assert set(notify.CATEGORY_LABEL) == set(CATEGORIES)
    assert set(channels.CATEGORY_COLOR) == set(CATEGORIES)
    assert set(channels.CATEGORY_CHANNEL) | {"univ"} == set(CATEGORIES)   # 학교 글은 학교 이름 채널로 감


def test_subscription_tags_match_bot_and_web():
    """분야·카테고리 구독("분야:보안"): 봇이 저장하는 값을 크롤러가 알아보고, 이름이 웹 화면과 같은지."""
    def web_labels(name):
        block = re.search(rf"window\.{name}\s*=\s*\[(.*?)\];", read("web/js/data.js"), re.S)
        return re.findall(r"label:\s*'([^']+)'", block[1])

    def bot_list(name):
        block = re.search(rf"^{name}\s*=\s*\[([^\]]*)\]", read("bot/src/subscriptions.py"), re.M)
        return re.findall(r'"([^"]+)"', block[1])

    assert list(notify.FIELD_LABEL) == FIELDS
    assert list(notify.FIELD_LABEL.values()) == web_labels("FIELDS") == bot_list("FIELDS")
    assert [notify.CATEGORY_LABEL[c] for c in CATEGORIES] == web_labels("CATEGORIES") == bot_list("CATEGORIES")


def test_source_tags_map_to_known_fields():
    assert set(dev_event.FIELD_TAGS.values()) <= set(FIELDS)
    assert {field for _, field in jumpit.FIELD_KEYWORDS} <= set(FIELDS)


def test_schools_match_everywhere():
    """학교를 추가할 때 수집기·웹·API(내 학교 설정, 챗봇)가 같은 목록을 쓰는지."""
    assert sorted(m.SCHOOL for m in (univ_jbnu, univ_cbnu, univ_knu, univ_pnu, univ_snu, univ_kangwon, univ_gnu)) == sorted(SCHOOLS)
    web = re.search(r"univ:\s*\[([^\]]*)\]", read("web/js/data.js"))
    assert re.findall(r"'([^']+)'", web[1]) == SCHOOLS
    api = re.search(r"^SCHOOLS\s*=\s*\[([^\]]*)\]", read("api/src/schools.py"), re.M)
    assert re.findall(r'"([^"]+)"', api[1]) == SCHOOLS


def test_profile_api_accepts_same_fields():
    """웹의 관심 분야를 서버(/me/profile)에 저장할 때 같은 목록으로 검사하는지."""
    api = re.search(r"^FIELDS\s*=\s*\[([^\]]*)\]", read("api/src/user_profile.py"), re.M)
    assert re.findall(r'"(\w+)"', api[1]) == FIELDS


def test_prompt_defines_every_field():
    for field in FIELDS:
        assert f"{field}:" in summarize.SYSTEM_PROMPT, f"프롬프트에 {field} 기준이 없음"


def test_grades_match_web_and_profile_api():
    """학년 목록: 웹의 내 설정 창과 서버(/me/profile) 검사가 같은지."""
    api = re.search(r"^GRADES\s*=\s*\[([^\]]*)\]", read("api/src/user_profile.py"), re.M)
    assert web_ids("GRADES") == re.findall(r'"(\w+)"', api[1])


def test_topics_and_grades_documented_and_prompted():
    from common.item import GRADES, TOPICS
    assert doc_values("topic") == TOPICS
    assert doc_values("grades") == GRADES
    for topic in TOPICS:
        assert f"{topic}:" in summarize.SYSTEM_PROMPT, f"프롬프트에 {topic} 기준이 없음"
    api = re.search(r"^GRADES\s*=\s*\[([^\]]*)\]", read("api/src/user_profile.py"), re.M)
    assert re.findall(r'"(\w+)"', api[1]) == GRADES


def test_dm_modes_match_everywhere():
    """DM 빈도: 크롤러(notify), 웹, 서버(/me/profile 검사)가 같은지."""
    import notify
    assert web_ids("DM_MODES") == notify.DM_MODES
    api = re.search(r"^DM_MODES\s*=\s*\[([^\]]*)\]", read("api/src/user_profile.py"), re.M)
    assert re.findall(r'"(\w+)"', api[1]) == notify.DM_MODES


def test_regions_match_web_and_profile_api():
    """지역 목록: 크롤러(Item의 regions), 웹, 서버(/me/profile 검사)가 같은지."""
    from common.item import REGIONS
    web = re.search(r"window\.REGIONS\s*=\s*\[([^\]]*)\]", read("web/js/data.js"))
    assert re.findall(r"'([^']+)'", web[1]) == REGIONS
    api = re.search(r"^REGIONS\s*=\s*\[([^\]]*)\]", read("api/src/user_profile.py"), re.M | re.S)
    assert re.findall(r'"([^"]+)"', api[1]) == REGIONS
