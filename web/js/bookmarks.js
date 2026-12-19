// 북마크 서버 저장 (/me/bookmarks).
//
// 북마크는 로그인하지 않아도 브라우저에 저장합니다 (api.js의 Bookmarks). 로그인하면 서버 목록과 맞춰
// 다른 기기에서도 같게 보이고, 디스코드로 로그인했으면 마감 리마인더 DM도 받습니다.
//
//   - 이 브라우저에서 이 계정으로 처음 맞출 때: 브라우저에만 있던 북마크를 서버에 올린 뒤 합친 목록을 씀
//   - 그다음부터: 서버 목록이 기준 (다른 기기에서 지운 북마크가 되살아나지 않게)
//     다만 아직 서버에 못 올린 변경(맞추는 중에 눌렀거나, 저장에 실패했거나)은 PENDING_KEY에 적어 두었다가
//     먼저 올리고 나서 서버 목록을 씀 (방금 누른 북마크가 사라지지 않게)
//   - 로그아웃하면 이 브라우저의 북마크를 지움 (서버에 있으니 다음 로그인 때 다시 받음. 같은 브라우저를 쓰는 다른 사람에게 안 보이게)
(function () {
  const OWNER_KEY = 'csradar.bookmarks.owner';     // 이 브라우저의 북마크를 어느 계정과 맞췄는지
  const PENDING_KEY = 'csradar.bookmarks.pending'; // 아직 서버에 못 올린 변경 { 글 id: 'add' | 'remove' }

  const save = (ids) => {
    try { localStorage.setItem(Bookmarks.KEY, JSON.stringify(ids)); } catch { /* 저장 불가 환경 */ }
    return new Set(ids);
  };
  const owner = () => { try { return localStorage.getItem(OWNER_KEY); } catch { return null; } };
  const pending = () => { try { return JSON.parse(localStorage.getItem(PENDING_KEY)) || {}; } catch { return {}; } };
  const setPending = (p) => {
    try {
      Object.keys(p).length ? localStorage.setItem(PENDING_KEY, JSON.stringify(p)) : localStorage.removeItem(PENDING_KEY);
    } catch { /* 저장 불가 환경 */ }
  };

  let syncing = false;
  let session = 0;                // 로그아웃할 때마다 늘림. 로그아웃 전에 시작한 요청이 뒤늦게 북마크를 되돌려 놓지 않게
  let queue = Promise.resolve();  // 서버 요청은 한 번에 하나씩 (빨리 여러 번 눌러도 순서가 뒤바뀌지 않게)
  const enqueue = (task) => {
    const started = session;
    const check = () => { if (session !== started) throw new Error('로그아웃했어요.'); };
    const run = queue.then(() => { check(); return task(check); });
    queue = run.catch(() => {});
    return run;
  };

  // 밀린 변경을 모두 서버에 올리고 마지막 서버 목록을 돌려줍니다. 올리는 동안 새로 누른 것도 이어서 올립니다.
  // ids는 지금 서버 목록 (모르면 null). 이미 서버에 반영된 변경은 요청하지 않습니다.
  async function flush(ids, check) {
    for (let p = pending(); Object.keys(p).length; p = pending()) {
      const adds = Object.keys(p).filter((id) => p[id] === 'add' && !(ids && ids.includes(id)));
      const removes = Object.keys(p).filter((id) => p[id] === 'remove' && (!ids || ids.includes(id)));
      if (adds.length) { ids = (await BookmarkSync.add(adds)).ids; check(); }
      for (const id of removes) { ids = (await BookmarkSync.remove(id)).ids; check(); }
      const now = pending(); // 그 사이 반대로 다시 누른 것은 남겨 둠
      for (const id of Object.keys(p)) if (now[id] === p[id]) delete now[id];
      setPending(now);
    }
    return ids;
  }

  window.BookmarkSync = {
    list() { return authedFetch('/me/bookmarks'); },
    add(ids) {
      return authedFetch('/me/bookmarks', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids }),
      });
    },
    remove(id) { return authedFetch(`/me/bookmarks?${new URLSearchParams({ id })}`, { method: 'DELETE' }); },

    // 북마크를 누를 때마다 부릅니다. 서버와 맞춘 적이 없으면 적지 않음 (처음 맞출 때 브라우저 북마크를 통째로 올리므로).
    note(id, adding) {
      if (!owner() && !syncing) return;
      setPending({ ...pending(), [id]: adding ? 'add' : 'remove' });
    },

    // 적어 둔 변경을 서버에 올립니다. 실패하면 적어 둔 채로 남아 다음에 다시 올립니다.
    push() {
      return enqueue((check) => flush(null, check));
    },

    // 로그인한 뒤 서버와 맞추고, 맞춘 북마크 Set을 돌려줍니다.
    sync() {
      return enqueue(async (check) => {
        syncing = true;
        try {
          const res = await this.list();
          check();
          if (owner() !== res.owner) {
            const p = owner() ? {} : pending(); // 다른 계정에서 못 올린 변경은 버림
            for (const id of Bookmarks.all()) p[id] = 'add';
            setPending(p);
            try { localStorage.setItem(OWNER_KEY, res.owner); } catch { /* 저장 불가 환경 */ }
          }
          return save(await flush(res.ids, check));
        } finally { syncing = false; }
      });
    },

    // 로그아웃할 때: 서버와 맞춘 적이 있으면 이 브라우저의 북마크를 지웁니다.
    forget() {
      session += 1;
      setPending({});
      if (!owner()) return null;
      try { localStorage.removeItem(OWNER_KEY); } catch { /* 저장 불가 환경 */ }
      return save([]);
    },
  };
})();
