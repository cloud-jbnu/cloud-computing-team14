// 북마크 서버 맞추기(web/js/bookmarks.js) 테스트. 브라우저 없이 web/js의 코드를 그대로 불러와 가짜 서버로 돌립니다.
//   node --test tests/web/*.test.js
const { test } = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const js = (name) => fs.readFileSync(path.join(__dirname, '../../web/js', name), 'utf8');

// 브라우저 하나. server는 계정별 북마크 { 계정: Set }이라 여러 브라우저가 같이 쓸 수 있습니다.
function browser(server, account = 'u1') {
  const store = {};
  const b = { account, calls: [], fail: false, hold: null };
  const ctx = {
    URLSearchParams, structuredClone,
    localStorage: {
      getItem: (k) => (k in store ? store[k] : null),
      setItem: (k, v) => { store[k] = String(v); },
      removeItem: (k) => { delete store[k]; },
    },
    Auth: { token: async () => 'token', clear() {} },
    // 서버는 요청이 도착했을 때 처리하고, 응답은 hold가 풀린 뒤에 돌려줌
    fetch: async (url, { method = 'GET', body } = {}) => {
      b.calls.push(method);
      const { account: who, fail, hold } = b;
      const saved = (server[who] ||= new Set());
      if (!fail && method === 'PUT') JSON.parse(body).ids.forEach((id) => saved.add(id));
      if (!fail && method === 'DELETE') saved.delete(new URL(url, 'http://x').searchParams.get('id'));
      const data = { ids: [...saved], owner: who };
      if (hold) await hold;
      return { ok: !fail, status: fail ? 500 : 200, json: async () => data };
    },
  };
  ctx.window = ctx;
  vm.createContext(ctx);
  vm.runInContext(js('api.js'), ctx);
  vm.runInContext(js('bookmarks.js'), ctx);
  b.sync = () => ctx.BookmarkSync.sync();
  b.push = () => ctx.BookmarkSync.push();
  b.forget = () => ctx.BookmarkSync.forget();
  b.local = () => [...ctx.Bookmarks.all()].sort();
  b.click = (id) => { // app.js의 toggleBookmark와 같은 순서
    const adding = !ctx.Bookmarks.all().has(id);
    ctx.Bookmarks.toggle(id);
    ctx.BookmarkSync.note(id, adding);
  };
  b.pause = () => { let go; b.hold = new Promise((r) => { go = r; }); return () => { b.hold = null; go(); }; };
  return b;
}
const tick = () => new Promise((r) => setTimeout(r, 5));

test('처음 로그인하면 브라우저 북마크와 서버 북마크를 합친다', async () => {
  const server = { u1: new Set(['a']) };
  const b = browser(server);
  b.click('b');
  await b.sync();
  assert.deepEqual(b.local(), ['a', 'b']);
  assert.deepEqual([...server.u1].sort(), ['a', 'b']);
});

test('다른 기기에서 지운 북마크는 되살아나지 않는다', async () => {
  const server = { u1: new Set(['a', 'b']) };
  const b = browser(server);
  await b.sync();
  server.u1.delete('b');
  await b.sync();
  assert.deepEqual(b.local(), ['a']);
  assert.deepEqual([...server.u1], ['a']);
});

for (const first of [true, false]) {
  test(`맞추는 중에 누른 북마크가 사라지지 않는다 (${first ? '처음' : '두 번째부터'})`, async () => {
    const server = { u1: new Set(['a', 'c']) };
    const b = browser(server);
    if (first) ['a', 'c'].forEach(b.click); else await b.sync();
    const go = b.pause();
    const done = b.sync();
    await tick();
    b.click('b'); // 추가
    b.click('a'); // 삭제
    go();
    const shown = await done;
    assert.deepEqual([...shown].sort(), ['b', 'c']);
    assert.deepEqual(b.local(), ['b', 'c']);
    assert.deepEqual([...server.u1].sort(), ['b', 'c']);
  });
}

test('서버 저장에 실패한 변경은 다음에 맞출 때 올린다', async () => {
  const server = { u1: new Set(['a']) };
  const b = browser(server);
  await b.sync();
  b.fail = true;
  b.click('a');
  b.click('b');
  await assert.rejects(b.push());
  assert.deepEqual(b.local(), ['b']);
  b.fail = false;
  await b.sync();
  assert.deepEqual(b.local(), ['b']);
  assert.deepEqual([...server.u1], ['b']);
});

test('빨리 여러 번 눌러도 마지막 상태가 서버에 남는다', async () => {
  const server = { u1: new Set() };
  const b = browser(server);
  await b.sync();
  const pushes = [];
  for (let i = 0; i < 5; i += 1) { b.click('a'); pushes.push(b.push()); await tick(); }
  await Promise.all(pushes);
  assert.deepEqual(b.local(), ['a']);
  assert.deepEqual([...server.u1], ['a']);
});

test('올린 뒤에는 같은 변경을 다시 보내지 않는다', async () => {
  const b = browser({ u1: new Set() });
  await b.sync();
  b.click('a');
  b.calls.length = 0;
  await b.push();
  assert.deepEqual(b.calls, ['PUT']);
  await b.sync();
  assert.deepEqual(b.calls, ['PUT', 'GET']);
});

test('맞추는 중에 로그아웃하면 북마크가 이 브라우저에 다시 남지 않는다', async () => {
  const b = browser({ u1: new Set(['a']), u2: new Set(['z']) });
  await b.sync();
  const go = b.pause();
  const done = b.sync();
  await tick();
  b.forget();
  go();
  await assert.rejects(done);
  assert.deepEqual(b.local(), []);
  b.account = 'u2';
  await b.sync();
  assert.deepEqual(b.local(), ['z']);
});
