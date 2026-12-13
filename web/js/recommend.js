// 나를 위한 추천 — 관심 분야·구독 키워드·북마크·내 학교로 글마다 점수를 매겨 고릅니다.
//
// AI를 부르지 않고 브라우저에서 계산하므로 비용이 없고 바로 뜹니다. 점수를 준 이유를 카드에 함께 보여 줍니다.
//
//   관심 분야와 글의 분야 태그가 겹침     분야 하나당 +3
//   구독 키워드가 제목·출처·구분·요약에 있음  +4 (키워드가 여러 개 맞아도 한 번)
//   북마크한 글 2개 이상에 나온 분야·종류와 겹침  최대 +2
//   내 학교 공지                          +2
//   마감 3일 이내 +3, 7일 이내 +2
//   최근 3일 안에 올라온 글                +1
//
// 관심 분야·키워드·북마크 중 하나는 맞아야 하고(맞춤 이유 없이 최신·마감만으로는 추천하지 않음) 합계가 MIN_SCORE 이상이어야 합니다.
// 마감이 지난 글, 이미 북마크한 글, 다른 학교 공지는 뺍니다.
(function () {
  const POINTS = { field: 3, keyword: 4, like: 1, likeMax: 2, school: 2, soon3: 3, soon7: 2, fresh: 1 };
  const MIN_SCORE = 3;
  const LIKE_MIN = 2;   // 북마크한 글 중 이만큼 이상에 나온 분야·종류를 "좋아하는 것"으로 봄
  const FIELD_IDS = () => (window.FIELDS || []).map((f) => f.id);
  const fieldLabel = (id) => ((window.FIELDS || []).find((f) => f.id === id) || { label: id }).label;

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
  //   bookmarks: 북마크한 글 id Set, school: 학교 이름 | 'other' | '', today: Date
  function context({ items = [], fields = [], keywords = [], bookmarks = new Set(), school = '', today = new Date() }) {
    return {
      fields: new Set(fields),
      keywords: keywords.map((k) => String(k).trim()).filter(Boolean),
      bookmarks,
      likes: likesOf(items, bookmarks),
      school,
      today: startOfDay(today),
    };
  }

  // 사용자가 맞춤 신호(관심 분야·키워드·북마크)를 하나라도 갖고 있는지. 없으면 화면에서 관심 분야부터 고르게 합니다.
  const hasSignals = (ctx) => ctx.fields.size > 0 || ctx.keywords.length > 0 || ctx.likes.fields.size > 0 || ctx.likes.subtypes.size > 0;

  // 글 하나의 점수와 이유. 추천하지 않을 글이면 null.
  //   이유: [{ text: '#백엔드 관심', points: 3 }, ...] 점수가 큰 순
  function score(it, ctx) {
    if (ctx.bookmarks.has(it.id)) return null;
    const dl = it.deadline ? daysFrom(ctx.today, it.deadline) : null;
    if (dl !== null && dl < 0) return null;
    if (it.category === 'univ' && ctx.school && it.subtype !== ctx.school) return null; // 다른 학교('other'면 학교 공지 전부)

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

    if (it.category === 'univ' && ctx.school && it.subtype === ctx.school) add('내 학교', POINTS.school, false);
    if (dl !== null && dl <= 3) add(dl === 0 ? '오늘 마감' : `마감 D-${dl}`, POINTS.soon3, false);
    else if (dl !== null && dl <= 7) add(`마감 D-${dl}`, POINTS.soon7, false);
    if (it.date && -daysFrom(ctx.today, it.date) <= 2) add('새 글', POINTS.fresh, false);

    const total = reasons.reduce((s, r) => s + r.points, 0);
    if (!personal || total < MIN_SCORE) return null;
    reasons.sort((a, b) => b.points - a.points); // 같은 점수면 넣은 순서(분야 → 키워드 → 북마크 → 학교 → 마감 → 새 글)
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

  window.Recommend = { POINTS, MIN_SCORE, context, hasSignals, score, recommend };
})();
