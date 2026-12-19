# API · 데이터 형식

crawler, web, bot이 모두 이 형식을 기준으로 맞춥니다. 바꿀 때는 PR에서 세 영역 담당자에게 알려 주세요.

## Item

| 필드 | 타입 | 필수 | 설명 |
|---|---|---|---|
| `id` | string | ✓ | 출처별로 고유한 값 (예: `kaist-cs-20261110-012`) |
| `category` | string | ✓ | `univ` · `contest` · `jobs` · `tech` |
| `subtype` | string | ✓ | 학교명(전북대·충북대·경북대·부산대·서울대·강원대·경상국립대) / 대회 종류(해커톤·공모전·경진대회·CTF) / 채용 형태(인턴·신입·채용연계) / `GitHub`·`최신기술`·`이슈` |
| `source` | string | ✓ | 출처 이름 (학과, 주최, 회사 등) |
| `title` | string | ✓ | 제목 |
| `fields` | string[] | ✓ | `backend` `frontend` `ai` `data` `cloud` `network` `security` `mobile` 중 0개 이상 |
| `date` | string | ✓ | 게시일 `YYYY-MM-DD` |
| `deadline` | string | | 마감일 `YYYY-MM-DD` |
| `url` | string | ✓ | 원문 주소 |
| `repo` | object | | GitHub 항목만. `{ "lang": "Go", "starsToday": 412 }` |
| `regions` | string[] | | 근무지·행사 장소의 시·도 (`서울` `경기` `인천` `강원` `대전` `세종` `충북` `충남` `광주` `전북` `전남` `대구` `경북` `부산` `울산` `경남` `제주` 중). 채용 공고와 오프라인 대회에 붙습니다. 모르면 이 필드가 없고, 웹은 지역을 골라도 이런 글은 숨기지 않습니다 |
| `venue` | string | | 대회 진행 방식 `online` · `offline` · `hybrid`(온·오프라인). 모르면 없음 |
| `topic` | string | | 학교 공지(category가 univ)의 주제. `academic` `scholarship` `career` `event` `activity` 중 하나 (학사 · 장학 · 취업·진로 · 행사·특강 · 대외활동·비교과). AI가 요약할 때 붙이며, 어디에도 맞지 않거나 요약에 실패하면 없음 |
| `grades` | string[] | | 학교 공지(category가 univ)의 대상 학년. `1` `2` `3` `4` `graduate`(졸업생) 중 1개 이상. 공지에 대상 학년이 적혀 있을 때만 AI가 붙이고, 없으면 모든 학년 대상입니다 |
| `summary` | string[] | | AI 요약 1~3줄 (한 줄 120자 이내). 크롤러가 새 글을 저장할 때 한 번 만들어 붙입니다. 요약에 실패했거나 요약 기능이 꺼져 있으면 이 필드가 없으니, 없을 때도 화면이 깨지지 않게 해 주세요 |

`id`는 `<사이트>-<글 번호>` 모양입니다 (`jbnu-219859`, `jumpit-55592439`, `github-owner.repo`). 앞부분(`jbnu`)은 크롤러가 중복 제거에 쓰므로 수집기를 만들 때 사이트마다 다른 값을 써야 합니다.

## GET /items

웹이 호출하는 목록 API.

- `?category=univ|contest|jobs|tech`를 주면 그 카테고리의 최신 200건을 돌려줍니다.
- 주지 않으면 카테고리마다 최신 200건씩(최대 800건)을 합쳐 최신순으로 돌려줍니다. 전체에서 200건만 자르면 글이 많은 테크 트렌드에 밀려 마감이 남은 채용·대회 글이 며칠 만에 빠지기 때문입니다.

```json
{
  "items": [
    {
      "id": "c2",
      "category": "contest",
      "subtype": "CTF",
      "source": "정보보호 동아리 연합",
      "title": "화이트햇 CTF 2026 예선 참가 접수",
      "fields": ["security", "network"],
      "date": "2026-11-09",
      "deadline": "2026-11-18",
      "url": "https://..."
    }
  ]
}
```

웹은 `web/js/api.js`의 `API_BASE`에 이 API 주소를 넣으면 예시 데이터 대신 실제 데이터를 씁니다.

## 로그인

웹은 Cognito로 로그인합니다. 방법은 두 가지입니다.

- **디스코드**: Cognito를 거쳐 디스코드로 로그인 (Cognito 사용자 이름 `Discord_<디스코드 ID>`)
- **이메일**: 웹 화면에서 이메일·비밀번호로 가입하고, 메일로 온 인증 코드를 넣은 뒤 로그인 (Cognito 사용자 이름 = 이메일 주소 소문자)

로그인하면 받는 액세스 토큰을 `Authorization: Bearer <토큰>` 헤더로 보내야 하는 API가 아래 `/me/...` 입니다. 토큰이 없거나 틀리면 `401`.

## Subscription (구독)

DynamoDB `SUBSCRIPTIONS_TABLE`에 한 줄이 "사용자 한 명 + 키워드 한 개"입니다. 웹과 봇이 같은 테이블을 씁니다.

| 필드 | 타입 | 설명 |
|---|---|---|
| `userId` | string | 디스코드 사용자 ID를 **문자열로** |
| `keyword` | string | 1~30자. 앞뒤 공백 없이, 사이 공백은 한 칸. `분야:보안`, `카테고리:취업·인턴`처럼 정해진 값이면 글자 대신 글의 `fields`·`category`로 맞춤 |

한 사용자당 최대 20개. 이 규칙은 웹(`api/src/me.py`)과 봇(`bot/src/subscriptions.py`)에 따로 적혀 있으니 바꿀 때는 둘 다 고칩니다 (다르면 `tests/integration`이 실패).

분야·카테고리 구독은 봇 `/구독`의 고르는 칸에서 넣습니다. 이름은 웹 화면의 분야·카테고리 이름과 같고, 봇(`bot/src/subscriptions.py`)과 크롤러(`crawler/src/notify.py`의 `FIELD_LABEL`·`CATEGORY_LABEL`)에도 있어 함께 고쳐야 합니다 (다르면 `crawler/tests/test_constants.py`가 실패).

## /me/subscriptions (로그인 필요)

| 요청 | 설명 |
|---|---|
| `GET /me/subscriptions` | 내 구독 목록 |
| `PUT /me/subscriptions` 본문 `{ "keyword": "해커톤" }` | 추가 (이미 있으면 그대로) |
| `DELETE /me/subscriptions?keyword=해커톤` | 삭제 |

셋 다 바뀐 뒤의 전체 목록을 돌려줍니다.

```json
{ "userId": "123456789012345678", "keywords": ["CTF", "해커톤"] }
```

잘못된 요청은 `400`과 `{ "message": "..." }`.

## POST /discord/interactions (디스코드 전용)

디스코드가 봇 명령어(`/구독`(키워드·분야·카테고리), `/해지`, `/목록`)를 전달하는 주소입니다 (`bot/src/interactions.py`). 웹은 부르지 않습니다.

- 로그인 토큰 대신 요청 헤더의 서명(`X-Signature-Ed25519`, `X-Signature-Timestamp`)을 앱의 Public Key로 검사합니다. 틀리면 `401`.
- 명령어를 쓴 사람의 디스코드 ID로 위 Subscription 테이블을 읽고 씁니다. `/me/subscriptions`와 같은 목록입니다.
- 답은 디스코드 형식(`{"type": 4, "data": {"content": "...", "flags": 64}}`)이고 쓴 사람에게만 보입니다.

## /me/profile (로그인 필요)

"내 설정"(학교 + 관심 분야 + 학년 + 지역 + 내 학교 공지 DM + DM 받는 방식)입니다 (`api/src/user_profile.py`). 이메일·디스코드 로그인 모두 쓸 수 있습니다.

| 요청 | 설명 |
|---|---|
| `GET /me/profile` | 내 설정 |
| `PUT /me/profile` 본문 `{ "school": "전북대", "requestedSchool": null, "fields": ["backend", "ai"], "grade": "2", "region": "전북", "schoolDm": true, "dmMode": "daily" }` | 저장. 학교가 `null`이고 관심 분야·학년·지역도 비어 있고 `dmMode`가 `"instant"`면 설정을 지움 |

둘 다 `{ "school": "전북대" | "other" | null, "requestedSchool": "카이스트" | null, "fields": ["backend", ...], "grade": "2" | null, "region": "전북" | null, "schoolDm": true | false, "dmMode": "instant" | "daily" | "off" }`를 돌려줍니다.

- `school`: `api/src/schools.py`의 학교 중 하나, 목록에 없으면 `"other"`, 정하지 않았으면 `null`. 그 밖의 값은 `400`.
- `requestedSchool`: `school`이 `"other"`일 때만 저장하는 학교 이름 (30자까지). 어느 학교 요청이 많은지 보려고 받습니다.
- `fields`: 관심 분야. 위 Item의 `fields` 값 중 여러 개 (그 밖의 값은 `400`). 웹의 "나를 위한 추천"이 씁니다.
- `grade`: 학년. `"1"` `"2"` `"3"` `"4"` `"graduate"`(졸업생·취준생) 중 하나 (그 밖의 값은 `400`). 지우려면 `""`.
  추천과 내 학교 공지 DM이 학년에 맞는 글을 고를 때 씁니다.
- `region`: 지역. 위 Item의 `regions`와 같은 시·도 중 하나 (그 밖의 값은 `400`). 지우려면 `""`.
  웹 추천이 가까운 오프라인 행사·채용을 올리고 먼 곳은 내릴 때 씁니다.
- `schoolDm`: `true`면 크롤러가 내 학교 새 공지를 키워드와 상관없이 DM으로 보냅니다. 목록에 있는 학교를 정했을 때만 저장되고,
  디스코드로 로그인한 사용자만 받을 수 있습니다. 학년을 정했으면 대상 학년(Item의 `grades`)이 다른 공지는 빼고 보냅니다.
- `dmMode`: 키워드·내 학교 공지 DM을 받는 방식 (그 밖의 값은 `400`). 디스코드 사용자에게만 의미가 있습니다.
  - `"instant"` (기본): 새 글이 올라오면 바로 (매시간 실행)
  - `"daily"`: 크롤러가 DM 대기함에 모아 두었다가 매일 한국 오전 9시에 한 통으로
  - `"off"`: 보내지 않음. **북마크 마감 리마인더는 `"off"`여도 보냅니다.**
- **PUT 본문에 `fields`·`grade`·`region`·`schoolDm`·`dmMode`가 없으면 저장된 값을 그대로 둡니다.**
- 디스코드 사용자는 디스코드 ID도 같이 저장해, 크롤러가 학교 공지 DM을 내 학교 글로만 보낼 때 씁니다.

웹은 로그인하지 않아도 이 설정을 브라우저에 저장해 쓰고, 로그인하면 서버 값과 맞춥니다 (서버 값이 있으면 서버 값, 없으면 브라우저 값을 올림).

## /me/bookmarks (로그인 필요)

북마크입니다 (`api/src/bookmarks.py`). 이메일·디스코드 로그인 모두 쓸 수 있습니다.

| 요청 | 설명 |
|---|---|
| `GET /me/bookmarks` | 내 북마크 |
| `PUT /me/bookmarks` 본문 `{ "ids": ["jbnu-219859", ...] }` | 추가 (여러 개를 한 번에, 200개까지) |
| `DELETE /me/bookmarks?id=jbnu-219859` | 삭제 (없는 북마크를 지워도 `200`) |

모두 `{ "ids": ["jbnu-219859", ...], "owner": "<Cognito sub>" }`를 돌려줍니다.

- 저장된 글(Item 테이블)에 있는 `id`만 넣고, 없는 글이나 형식이 틀린 `id`는 건너뜁니다. 사용자당 200개까지입니다.
- `ids`가 배열이 아니거나 본문이 JSON이 아니면 `400`, 지울 `id`가 없거나 형식이 틀리면 `400`.
- 디스코드 사용자는 북마크 줄에 디스코드 ID도 저장해, 크롤러가 마감 3일 전·1일 전 오전 9시에 리마인더 DM을 보냅니다 (`crawler/src/reminders.py`).
- 웹은 `owner`로 이 브라우저의 북마크를 어느 계정과 맞췄는지 기억합니다. 처음 맞출 때는 브라우저에만 있던 북마크를 올리고, 그다음부터는 서버 목록을 씁니다.

## POST /chat (로그인 필요)

수집한 글에서 골라 답하는 챗봇입니다 (`api/src/chat.py`, Gemini). 이메일·디스코드 로그인 모두 쓸 수 있습니다.

요청

```json
{ "message": "이번 주 마감인 AI 해커톤 있어?", "history": [{ "role": "user", "text": "..." }, { "role": "model", "text": "..." }] }
```

- `message`: 1~500자
- `history`: 앞선 대화 (선택). 최근 6개까지만 쓰고, 각 1000자로 자릅니다. `role`은 `user` 또는 `model`
- `school`: 내 학교 (선택). 학교를 말하지 않은 학교 공지 질문에서 이 학교 글을 고릅니다. 목록에 없는 값은 무시하고, 서버에 저장한 내 설정에 학교가 있으면 그쪽을 씁니다.

서버는 로그인한 사용자의 **내 설정**(`/me/profile`의 학교·학년·지역·관심 분야)과, 디스코드 사용자라면 **구독 키워드**도 읽어 모델에 "질문한 학생 정보"로 알려 줍니다.
"내 설정에 맞는 글 추천해줘"처럼 맞춰 달라는 질문이나 조건 없는 질문에서 이 정보로 글을 고르고, 답에 이유("2학년이시고 AI에 관심 있으셔서")를 짧게 붙입니다.
질문에 조건이 있으면 질문이 먼저입니다. 설정을 못 읽으면 학생 정보 없이 답합니다. 모델에는 글의 `topic`·`grades`·`regions`·`venue`도 함께 보냅니다.

응답 `200`

```json
{
  "answer": "이번 주에 마감하는 해커톤이 2개 있어요. ...",
  "items": [Item, ...],
  "web": null,
  "notice": null,
  "remaining": 27
}
```

- `answer`, `items`: 모아 둔 글에서 찾은 답과 글 (최대 5개, Item 형식 그대로). 마감이 지난 글은 고르지 않습니다.
- `web`: 모아 둔 글로는 답할 수 없는 질문(예: "하버드대 해커톤 알려줘")이면 Gemini의 Google 검색으로 찾은 답. 검색하지 않았으면 `null`.
  ```json
  { "answer": "...", "sources": [{ "title": "harvard.edu", "url": "https://..." }], "suggestionsHtml": "<style>...</style><div>...</div>" }
  ```
  `suggestionsHtml`은 Google이 준 "검색 추천" HTML입니다. Gemini API 약관상 웹 검색 답은 이 검색 추천과 함께 보여야 하고, 다른 내용과 섞으면 안 됩니다. 웹은 샌드박스 iframe에 넣어 보여 줍니다.
- `notice`: 웹 검색을 하려다 못 했을 때 그 이유 (사용자·사이트 전체 하루 한도를 다 씀, 검색 실패 등). 없으면 `null`.
- `remaining`: 오늘 남은 질문 수 (사용자당 하루 30번, 한국 시간 기준)

웹 검색은 돈이 드는 기능이라 따로 제한합니다. 사용자당 하루 `ChatSearchPerUser`번(기본 5), 사이트 전체 하루 `ChatSearchPerDay`번(기본 100). 질문 30번 안에서 세고, 한도를 넘으면 오류 없이 모아 둔 글로만 답합니다.

오류: `400` 질문이 비었거나 너무 김 · `401` 로그인 필요 · `429` 오늘 질문 수를 다 씀 · `502` Gemini 응답 실패 · `503` Gemini 키가 없음. 모두 `{ "message": "..." }`.

## /me/subscriptions 권한

키워드 알림은 디스코드 DM으로 보내므로 **디스코드로 로그인한 사용자만** 쓸 수 있습니다. 이메일로 로그인한 토큰으로 부르면 `403`.
(디스코드 사용자인지는 사용자 이름과 함께, Cognito가 자동으로 넣어 주는 `<User Pool ID>_Discord` 그룹으로 확인합니다.)
