// 북마크 서버 저장 (/me/bookmarks).
//
// 북마크는 로그인하지 않아도 브라우저에 저장합니다 (api.js의 Bookmarks). 로그인하면 서버 목록과 맞춰
// 다른 기기에서도 같게 보이고, 디스코드로 로그인했으면 마감 리마인더 DM도 받습니다.
//
//   - 이 브라우저에서 이 계정으로 처음 맞출 때: 브라우저에만 있던 북마크를 서버에 올린 뒤 합친 목록을 씀
//   - 그다음부터: 서버 목록이 기준 (다른 기기에서 지운 북마크가 되살아나지 않게)
//   - 로그아웃하면 이 브라우저의 북마크를 지움 (서버에 있으니 다음 로그인 때 다시 받음. 같은 브라우저를 쓰는 다른 사람에게 안 보이게)
(function () {
  const OWNER_KEY = 'csradar.bookmarks.owner'; // 이 브라우저의 북마크를 어느 계정과 맞췄는지

  const save = (ids) => {
    try { localStorage.setItem(Bookmarks.KEY, JSON.stringify(ids)); } catch { /* 저장 불가 환경 */ }
    return new Set(ids);
  };
  const owner = () => { try { return localStorage.getItem(OWNER_KEY); } catch { return null; } };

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

    // 로그인한 뒤 서버와 맞추고, 맞춘 북마크 Set을 돌려줍니다.
    async sync() {
      const res = await this.list();
      if (owner() !== res.owner) {
        const missing = [...Bookmarks.all()].filter((id) => !res.ids.includes(id));
        const merged = missing.length ? (await this.add(missing)).ids : res.ids;
        try { localStorage.setItem(OWNER_KEY, res.owner); } catch { /* 저장 불가 환경 */ }
        return save(merged);
      }
      return save(res.ids);
    },

    // 로그아웃할 때: 서버와 맞춘 적이 있으면 이 브라우저의 북마크를 지웁니다.
    forget() {
      if (!owner()) return null;
      try { localStorage.removeItem(OWNER_KEY); } catch { /* 저장 불가 환경 */ }
      return save([]);
    },
  };
})();
