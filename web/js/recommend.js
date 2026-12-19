// 나를 위한 추천 — 관심 분야·구독 키워드·북마크·내 학교로 글마다 점수를 매겨 고릅니다.
//
// AI를 부르지 않고 브라우저에서 계산하므로 비용이 없고 바로 뜹니다. 점수를 준 이유를 카드에 함께 보여 줍니다.
//
//   관심 분야와 글의 분야 태그가 겹침     분야 하나당 +3
//   구독 키워드가 제목·출처·구분·요약에 있음  +4 (키워드가 여러 개 맞아도 한 번)
//   디스코드에서 "분야:보안"처럼 분야를 구독했으면 그 분야를 관심 분야로 고른 것과 같게 봅니다 ("카테고리:…" 구독은 추천에 안 씀)
//   북마크한 글 2개 이상에 나온 분야·종류와 겹침  최대 +2
//   내 학교 공지                          +2
//   학년에 맞는 글 (GRADE_POINTS)           -3 ~ +3  예: 1학년에게 신입 채용 -3, 공모전 +2
//   내 학년이 대상으로 적힌 학교 공지       +2
//   내 지역에서 열리는 행사·내 지역 근무 채용  +2 (온라인 대회는 지역과 상관없음)
//   다른 지역 오프라인 행사·채용             -1 (이유에 안 보임)
//   마감 3일 이내 +3, 7일 이내 +2
//   최근 3일 안에 올라온 글                +1
//
// 관심 분야·키워드·북마크·학년(더하는 점수일 때) 중 하나는 맞아야 하고(맞춤 이유 없이 최신·마감만으로는 추천하지 않음)
// 합계가 MIN_SCORE 이상이어야 합니다. 학년 점수가 빼는 쪽이면 이유에 보이지 않고 합계만 줄입니다.
// 마감이 지난 글, 이미 북마크한 글, 다른 학교 공지, 대상 학년이 적혀 있는데 내 학년이 아닌 학교 공지는 뺍니다.
(function () {
  const POINTS = { field: 3, keyword: 4, like: 1, likeMax: 2, school: 2, soon3: 3, soon7: 2, fresh: 1, myGrade: 2, near: 2, far: -1 };
  // 학년별 점수. 열 순서: [1·2학년, 3학년, 4학년, 졸업생·취준생]
  //   채용·대회는 "카테고리/종류", 학교 공지는 AI가 붙인 주제(topic)로 찾습니다. 없는 종류는 0점.
  const GRADE_POINTS = {
    'jobs/신입':       [-3, 0, 2, 3],
    'jobs/채용연계':   [-3, 0, 2, 2],
    'jobs/인턴':       [-1, 2, 2, 1],
    'contest/해커톤':  [3, 2, 0, 0],
    'contest/공모전':  [3, 2, 0, 0],
    'contest/경진대회': [3, 2, 0, 0],
    'contest/CTF':     [3, 2, 0, 0],
    'univ/career':     [-1, 1, 2, 2],
    'univ/event':      [1, 0, 0, 0],
    'univ/activity':   [2, 1, 0, 0],
  };
  const GRADE_COLUMN = { 1: 0, 2: 0, 3: 1, 4: 2, graduate: 3 };
  const gradeLabel = (g) => ((window.GRADES || []).find((x) => x.id === g) || { label: '' }).label;
  function gradePoints(it, grade) {
    if (!(grade in GRADE_COLUMN)) return 0;
    const key = it.category === 'univ' ? `univ/${it.topic}` : `${it.category}/${it.subtype}`;
    return (GRADE_POINTS[key] || [])[GRADE_COLUMN[grade]] || 0;
  }
  const MIN_SCORE = 3;
  const LIKE_MIN = 2;   // 북마크한 글 중 이만큼 이상에 나온 분야·종류를 "좋아하는 것"으로 봄
  const FIELD_IDS = () => (window.FIELDS || []).map((f) => f.id);
  const fieldLabel = (id) => ((window.FIELDS || []).find((f) => f.id === id) || { label: id }).label;

  // 봇 /구독의 분야·카테고리 구독은 "분야:보안", "카테고리:취업·인턴" 키워드로 저장됩니다 (bot/src/subscriptions.py).
  // { fields: 구독한 분야 id 배열, words: 글자로 찾을 나머지 키워드 배열 }
  function splitSubs(keywords) {
    const list = keywords.map((k) => String(k).trim()).filter(Boolean);
    const has = (tag) => list.some((k) => k.toLowerCase() === tag.toLowerCase());
    const tags = [...(window.FIELDS || []).map((f) => `분야:${f.label}`), ...(window.CATEGORIES || []).map((c) => `카테고리:${c.label}`)]
      .map((t) => t.toLowerCase());
    return {
      fields: (window.FIELDS || []).filter((f) => has(`분야:${f.label}`)).map((f) => f.id),
      words: list.filter((k) => !tags.includes(k.toLowerCase())),
    };
  }

  const DAY = 86400000;
  const toDate = (s) => { const [y, m, d] = String(s).split('-').map(Number); return new Date(y, m - 1, d); };
  const daysFrom = (today, s) => Math.round((toDate(s) - today) / DAY);
  const startOfDay = (d) => { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; };

  // 관심 분야는 브라우저에 저장하고, 로그인하면 app.js가 서버(/me/profile)와 맞춥니다.
  window.Interests = {
    KEY: 'csradar.interests',
    clean(list) { const ok = FIELD_IDS(); return Array.isArray(list) ? ok.filter((id) => list.includes(id)) : []; },
    get() {
      try { return this.clean(JSON.parse(localStorage.getItem(this.KEY) || '[]')); }
      catch { return []; }
    },
    set(list) {
      const clean = this.clean(list);
      try { localStorage.setItem(this.KEY, JSON.stringify(clean)); } catch { /* 저장 불가 환경 */ }
      return clean;
    },
  };

  // 학년도 브라우저에 저장하고, 로그인하면 app.js가 서버(/me/profile)와 맞춥니다. 없으면 ''.
  window.MyGrade = {
    KEY: 'csradar.grade',
    clean(g) { return (window.GRADES || []).some((x) => x.id === g) ? g : ''; },
    get() { try { return this.clean(localStorage.getItem(this.KEY) || ''); } catch { return ''; } },
    set(g) {
      const clean = this.clean(g);
      try { clean ? localStorage.setItem(this.KEY, clean) : localStorage.removeItem(this.KEY); } catch { /* 저장 불가 환경 */ }
      return clean;
    },
  };

  // 지역(시·도)도 같은 방식으로 저장합니다. 없으면 ''.
  window.MyRegion = {
    KEY: 'csradar.region',
    clean(r) { return (window.REGIONS || []).includes(r) ? r : ''; },
    get() { try { return this.clean(localStorage.getItem(this.KEY) || ''); } catch { return ''; } },
    set(r) {
      const clean = this.clean(r);
      try { clean ? localStorage.setItem(this.KEY, clean) : localStorage.removeItem(this.KEY); } catch { /* 저장 불가 환경 */ }
      return clean;
    },
  };

  // 지역 점수: 글에 지역(regions)이 있고 온라인 대회가 아닐 때만. 같은 지역 +2, 다른 지역의 오프라인 행사·채용 -1
  function regionPoints(it, region) {
    const regions = Array.isArray(it.regions) ? it.regions : [];
    if (!region || !regions.length || it.venue === 'online') return 0;
    if (regions.includes(region)) return POINTS.near;
    return it.venue === 'offline' || it.category === 'jobs' ? POINTS.far : 0;
  }

  // 북마크한 글에서 2개 이상에 나온 분야와 종류(해커톤, 인턴 등). 학교 이름은 내 학교 점수가 따로 있어서 뺍니다.
  function likesOf(items, bookmarks) {
    const fields = {}, subtypes = {};
    items.filter((it) => bookmarks.has(it.id)).forEach((it) => {
      (it.fields || []).forEach((f) => { fields[f] = (fields[f] || 0) + 1; });
      if (it.category !== 'univ') { const k = `${it.category}/${it.subtype}`; subtypes[k] = (subtypes[k] || 0) + 1; }
    });
    const often = (m) => new Set(Object.keys(m).filter((k) => m[k] >= LIKE_MIN));
    return { fields: often(fields), subtypes: often(subtypes) };
  }

  // 점수 계산에 쓸 정보를 한 번 모아 둡니다.
  //   items: 모든 글, fields: 관심 분야 id 배열, keywords: 구독 키워드 배열,
  //   bookmarks: 북마크한 글 id Set, school: 학교 이름 | 'other' | '', grade: 학년 id | '', region: 시·도 | '', today: Date
  function context({ items = [], fields = [], keywords = [], bookmarks = new Set(), school = '', grade = '', region = '', today = new Date() }) {
    const subs = splitSubs(keywords);
    return {
      fields: new Set([...fields, ...subs.fields]),
      keywords: subs.words,
      bookmarks,
      likes: likesOf(items, bookmarks),
      school,
      grade,
      region,
      today: startOfDay(today),
    };
  }

  // 사용자가 맞춤 신호(관심 분야·키워드·북마크·학년)를 하나라도 갖고 있는지. 없으면 화면에서 관심 분야부터 고르게 합니다.
  const hasSignals = (ctx) => ctx.fields.size > 0 || ctx.keywords.length > 0 || ctx.likes.fields.size > 0 || ctx.likes.subtypes.size > 0
    || Boolean(ctx.grade);

  // 글 하나의 점수와 이유. 추천하지 않을 글이면 null.
  //   이유: [{ text: '#백엔드 관심', points: 3 }, ...] 점수가 큰 순
  function score(it, ctx) {
    if (ctx.bookmarks.has(it.id)) return null;
    const dl = it.deadline ? daysFrom(ctx.today, it.deadline) : null;
    if (dl !== null && dl < 0) return null;
    if (it.category === 'univ' && ctx.school && it.subtype !== ctx.school) return null; // 다른 학교('other'면 학교 공지 전부)
    const forGrades = Array.isArray(it.grades) ? it.grades : [];
    if (ctx.grade && forGrades.length && !forGrades.includes(ctx.grade)) return null;   // 다른 학년 대상 공지

    const reasons = [];
    let personal = 0;
    const add = (text, points, isPersonal) => { reasons.push({ text, points }); if (isPersonal) personal += points; };

    (it.fields || []).filter((f) => ctx.fields.has(f)).forEach((f) => add(`#${fieldLabel(f)} 관심`, POINTS.field, true));

    const text = `${it.title || ''} ${it.source || ''} ${it.subtype || ''} ${(it.summary || []).join(' ')}`.toLowerCase();
    const hit = ctx.keywords.find((k) => text.includes(k.toLowerCase()));
    if (hit) add(`키워드 '${hit}'`, POINTS.keyword, true);

    let like = 0;
    if ((it.fields || []).some((f) => ctx.likes.fields.has(f))) like += POINTS.like;
    if (ctx.likes.subtypes.has(`${it.category}/${it.subtype}`)) like += POINTS.like;
    if (like) add('북마크한 글과 비슷', Math.min(like, POINTS.likeMax), true);

    if (ctx.grade && forGrades.includes(ctx.grade)) add(`${gradeLabel(ctx.grade)} 대상`, POINTS.myGrade, true);
    const gp = gradePoints(it, ctx.grade);
    if (gp > 0) add(`${gradeLabel(ctx.grade)}에게 추천`, gp, true);

    if (it.category === 'univ' && ctx.school && it.subtype === ctx.school) add('내 학교', POINTS.school, false);
    const rp = regionPoints(it, ctx.region);
    if (rp > 0) add(`내 지역(${ctx.region})`, rp, false);
    if (dl !== null && dl <= 3) add(dl === 0 ? '오늘 마감' : `마감 D-${dl}`, POINTS.soon3, false);
    else if (dl !== null && dl <= 7) add(`마감 D-${dl}`, POINTS.soon7, false);
    if (it.date && -daysFrom(ctx.today, it.date) <= 2) add('새 글', POINTS.fresh, false);

    const total = reasons.reduce((s, r) => s + r.points, 0) + Math.min(gp, 0) + Math.min(rp, 0); // 빼는 점수는 이유에 안 보임
    if (!personal || total < MIN_SCORE) return null;
    reasons.sort((a, b) => b.points - a.points); // 같은 점수면 넣은 순서(분야 → 키워드 → 북마크 → 학년 → 학교 → 지역 → 마감 → 새 글)
    return { score: total, reasons };
  }

  // 추천 글 목록: [{ item, score, reasons }] 점수 높은 순 → 마감 가까운 순 → 최신순
  function recommend(items, ctx, limit = Infinity) {
    const dlKey = (it) => (it.deadline ? daysFrom(ctx.today, it.deadline) : 9999);
    return items
      .map((item) => ({ item, ...(score(item, ctx) || { score: 0 }) }))
      .filter((r) => r.score > 0)
      .sort((a, b) => b.score - a.score || dlKey(a.item) - dlKey(b.item) || String(b.item.date).localeCompare(String(a.item.date)))
      .slice(0, limit);
  }

  window.Recommend = { POINTS, GRADE_POINTS, MIN_SCORE, context, hasSignals, score, recommend };
})();
