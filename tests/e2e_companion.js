// 모두로 2단계 브라우저 E2E: 서로 다른 두 브라우저(요구자/동행자)로 매칭 전 과정을 직접 눌러 본다.
// 사용: node tests/e2e_companion.js <playwright-core가 있는 node_modules> <스크린샷 폴더>
// 서버를 빈 DB로 먼저 띄울 것 (MODURO_E2E_BASE, 기본 http://127.0.0.1:8124). MODURO_REQUEST_TTL 은 기본값.
const path = require('path');
const { chromium } = require(path.join(process.argv[2], 'playwright-core'));
const shotDir = process.argv[3];
const BASE = process.env.MODURO_E2E_BASE || 'http://127.0.0.1:8124';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
function check(name, ok, detail = '') {
  results.push(ok);
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`);
}

// 동국대 본관 근처(요구자)와 약 150m 떨어진 곳(동행자)
const REQ_POS = { latitude: 37.5585, longitude: 126.9995 };
const COMP_POS = { latitude: 37.5598, longitude: 126.9995 };

async function makeUser(browser, label, role, n, pos) {
  const ctx = await browser.newContext({
    viewport: { width: 1280, height: 900 }, locale: 'ko-KR',
    geolocation: pos, permissions: ['geolocation'],
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(`${label} ${e.message}`));
  page.on('console', (m) => { if (m.type() === 'error' && !m.text().startsWith('Failed to load resource')) errors.push(`${label} ${m.text()}`); });
  page.on('response', (r) => { if (r.status() >= 400) errors.push(`${label} ${r.status()} ${new URL(r.url()).pathname}`); });
  const api = ctx.request;
  const post = async (url, data, method = 'post') => {
    const res = await api[method](BASE + url, { data });
    return res.json();
  };
  const s = await post('/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': true,  name: `실명${n}`, email: `e2e${n}@dgu.ac.kr` });
  await post('/api/signup/complete', { signup_token: s.signup_token, username: `e2e_${n}`, password: 'abcd1234', password_confirm: 'abcd1234' });
  await post('/api/login', { username: `e2e_${n}`, password: 'abcd1234' });
  await post('/api/me/role', { role });
  await post('/api/me/profile', { nickname: label, department: '컴퓨터공학과', student_id: `2021${n}0000`.slice(0, 10), birth_year: 2001 + n, mbti: 'INFP', avatar: n + 2 }, 'put');
  await page.goto(BASE);
  await page.waitForSelector('#view-main:not([hidden])');
  return { ctx, page, errors, label };
}

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const req = await makeUser(browser, '요구자민', 'requester', 1, REQ_POS);
  const comp = await makeUser(browser, '동행자별', 'companion', 2, COMP_POS);
  const comp2 = await makeUser(browser, '동행자해', 'companion', 3, COMP_POS);
  const rp = req.page, cp = comp.page, c2 = comp2.page;

  // 위치 동의
  for (const p of [rp, cp, c2]) await p.check('#chk-location');

  // 지도·레이어
  await rp.waitForSelector('#map .leaflet-tile-loaded', { timeout: 15000 }).catch(() => {});
  check('지도(Leaflet)가 그려짐', await rp.isVisible('#map .leaflet-container, #map.leaflet-container'));
  const lines0 = await rp.locator('#map path.leaflet-interactive').count();
  check('경사로/주의 구간 선과 승강기 표시가 올라옴', lines0 > 0 && (await rp.locator('#map .fac-icon').count()) > 0, `선 ${lines0}개`);
  await rp.click('.layer-toggle[data-layer=elevator]');
  check('승강기 버튼으로 끄면 아이콘이 사라짐', (await rp.locator('#map .fac-icon').count()) === 0);
  await rp.click('.layer-toggle[data-layer=elevator]');
  check('다시 켜면 돌아옴', (await rp.locator('#map .fac-icon').count()) > 0);
  await rp.click('.layer-toggle[data-layer=caution]');
  const lines1 = await rp.locator('#map path.leaflet-interactive').count();
  check('주의 구간 버튼으로 선이 줄어듦', lines1 < lines0, `${lines0} → ${lines1}`);
  await rp.click('.layer-toggle[data-layer=caution]');
  check('3D 지도 버튼은 비활성(자리만)', await rp.isDisabled('#btn-3d'));
  await rp.click('#btn-locate');
  await rp.waitForSelector('#map .leaflet-interactive[stroke="#fff"], #map path[stroke="#fff"]', { timeout: 8000 }).catch(() => {});
  check('내 위치 마커', (await rp.locator('#map path[stroke="#fff"]').count()) > 0);
  await rp.screenshot({ path: `${shotDir}/20-map-requester.png` });

  // 요구자: 요청
  const fabBox = await rp.locator('#companion-fab').boundingBox();
  const mapBox = await rp.locator('#map').boundingBox();
  check('지도 오른쪽 아래에 [동행 요청하기] 버튼', (await rp.textContent('#companion-fab')).includes('동행 요청하기')
    && fabBox.x + fabBox.width > mapBox.x + mapBox.width - 40 && fabBox.y + fabBox.height > mapBox.y + mapBox.height - 80
    && fabBox.y + fabBox.height <= mapBox.y + mapBox.height);
  check('동행자 화면은 대기 안내', (await cp.textContent('#companion-body')).includes('기다리고') && (await cp.textContent('#companion-fab')).includes('대기'));
  await rp.screenshot({ path: `${shotDir}/19-fab.png` });
  await rp.click('#companion-fab');
  await rp.fill('#req-note', '본관에서 중앙도서관까지 휠체어 밀어주세요');
  await rp.click('#form-request button[type=submit]');
  await rp.waitForSelector('#companion-body [data-act=cancel]');
  check('요청 저장 후 "찾는 중" 상태', (await rp.textContent('#companion-body')).includes('찾고 있어요'));

  // 두 동행자 모두에게 알림창
  await cp.waitForSelector('#dlg-incoming[open]', { timeout: 10000 });
  await c2.waitForSelector('#dlg-incoming[open]', { timeout: 10000 });
  check('다른 기기(동행자 2명)에 80% 알림창이 뜸', true);
  const box = await cp.locator('#dlg-incoming').boundingBox();
  const vp = cp.viewportSize();
  check('알림창 크기 약 80%', Math.abs(box.width / vp.width - 0.8) < 0.05 && Math.abs(box.height / vp.height - 0.8) < 0.05,
    `${(box.width / vp.width * 100).toFixed(0)}% x ${(box.height / vp.height * 100).toFixed(0)}%`);
  const incText = await cp.textContent('#dlg-incoming');
  check('닉네임·학과·MBTI·도움 내용 표시', ['요구자민', '컴퓨터공학과', 'INFP', '휠체어 밀어주세요'].every((t) => incText.includes(t)));
  const distTxt = await cp.textContent('#incoming-distance');
  check('거리가 m 단위로 표시 (약 140m 안팎)', /약 1[0-9]0m/.test(distTxt), distTxt);
  check('좌표·실명·학번 노출 없음', !/37\.55|126\.99|실명1|20210/.test(incText));
  await cp.screenshot({ path: `${shotDir}/21-incoming-modal.png` });

  // 동행자2 거절 → 자기만 사라짐
  await c2.click('#btn-incoming-decline');
  await sleep(3800);
  check('거절한 동행자에게만 사라짐(다시 안 뜸)', !(await c2.locator('#dlg-incoming[open]').count()));
  check('다른 동행자 알림창은 유지', (await cp.locator('#dlg-incoming[open]').count()) === 1);

  // 동행자1 수락 → 요구자 최종 확인창
  await cp.click('#btn-incoming-accept');
  await rp.waitForSelector('#dlg-confirm[open]', { timeout: 10000 });
  const cfText = await rp.textContent('#dlg-confirm');
  check('요구자에게 최종 확인창(닉네임·학과·MBTI)', ['동행자별', '컴퓨터공학과', 'INFP'].every((t) => cfText.includes(t)));
  check('최종 확인창에 실명·학번 없음', !/실명2|20210|20212/.test(cfText));
  await rp.screenshot({ path: `${shotDir}/22-confirm-modal.png` });
  check('동행자 화면은 요구자 확인 대기', (await cp.textContent('#companion-body')).includes('최종 확인'));

  // 요구자 수락 → 확정
  await rp.click('#btn-confirm-accept');
  await cp.waitForFunction(() => document.querySelector('#companion-body [data-act=start]'), null, { timeout: 10000 });
  check('확정되면 동행자에게 [동행 시작] 버튼', true);

  // 서로의 위치 마커
  await rp.waitForSelector('#map .partner-icon', { timeout: 12000 });
  await cp.waitForSelector('#map .partner-icon', { timeout: 12000 });
  check('서로의 위치 마커가 지도에 보임', true);
  const before = await rp.locator('#map .partner-icon').boundingBox();
  await cp.context().setGeolocation({ latitude: 37.5590, longitude: 126.9995 });
  await sleep(9000);
  await rp.waitForSelector('#map .partner-icon');
  const after = await rp.locator('#map .partner-icon').boundingBox();
  check('동행자가 움직이면 마커도 움직임', Math.abs(after.y - before.y) > 3 || Math.abs(after.x - before.x) > 3, `y ${before.y.toFixed(0)} → ${after.y.toFixed(0)}`);
  await rp.screenshot({ path: `${shotDir}/23-partner-marker.png` });

  // 동행 시작, 새로고침해도 시간 유지
  await cp.click('[data-act=start]');
  await cp.waitForSelector('.cc-elapsed');
  await rp.waitForSelector('.cc-elapsed', { timeout: 10000 });
  await sleep(6000);
  const t1 = await cp.textContent('.cc-elapsed');
  await cp.reload();
  await cp.waitForSelector('.cc-elapsed', { timeout: 10000 });
  const t2 = await cp.textContent('.cc-elapsed');
  const sec = (t) => t.split(':').reduce((a, v) => a * 60 + Number(v), 0);
  check('새로고침해도 경과 시간이 이어짐', sec(t2) >= sec(t1) && sec(t2) < sec(t1) + 8 && sec(t2) >= 5, `${t1} → ${t2}`);
  check('요구자 화면도 자동으로 "동행 중"', (await rp.textContent('#companion-body')).includes('동행 중'));
  await cp.screenshot({ path: `${shotDir}/24-active-timer.png` });

  // 종료
  cp.once('dialog', (d) => d.accept());
  await cp.click('[data-act=end]');
  await cp.waitForFunction(() => document.querySelector('#companion-body [data-act=open-form], #companion-body') && !document.querySelector('.cc-elapsed'), null, { timeout: 10000 });
  await rp.waitForFunction(() => !document.querySelector('.cc-elapsed'), null, { timeout: 10000 });
  check('종료하면 양쪽 모두 동행 화면이 끝남', true);
  await sleep(500);
  check('종료 후 상대 마커 제거', (await rp.locator('#map .partner-icon').count()) === 0 && (await cp.locator('#map .partner-icon').count()) === 0);

  // 프로필 누적
  await cp.click('.profile-btn');
  await cp.waitForFunction(() => document.querySelector('#profile-stats').textContent.includes('동행 1회'), null, { timeout: 5000 });
  check('프로필에 동행 횟수·누적 시간', true, await cp.textContent('#profile-stats'));
  await cp.screenshot({ path: `${shotDir}/25-profile-stats.png` });

  // 최종 거절 시나리오
  await rp.reload(); await rp.waitForSelector('#view-main:not([hidden])');
  await rp.check('#chk-location');
  await rp.click('#companion-fab');
  await rp.fill('#req-note', '두 번째 요청이에요 도와주세요');
  await rp.click('#form-request button[type=submit]');
  await cp.keyboard.press('Escape').catch(() => {});
  await cp.waitForSelector('#dlg-incoming[open]', { timeout: 10000 }).catch(async () => {
    await cp.click('.profile-btn').catch(() => {});
  });
  if (await cp.locator('#dlg-incoming[open]').count() === 0) { await cp.reload(); await cp.waitForSelector('#dlg-incoming[open]', { timeout: 10000 }); }
  await cp.click('#btn-incoming-accept');
  await rp.waitForSelector('#dlg-confirm[open]', { timeout: 10000 });
  await rp.click('#btn-confirm-decline');
  await cp.waitForFunction(() => [...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('동행 요구자가 거절했습니다.')), null, { timeout: 10000 });
  check('요구자가 거절하면 동행자에게 "동행 요구자가 거절했습니다."', true);

  const all = [...req.errors, ...comp.errors, ...comp2.errors];
  check('브라우저 콘솔/네트워크 오류 없음', all.length === 0, all.slice(0, 6).join(' | '));
  await browser.close();
  const bad = results.filter((x) => !x).length;
  console.log(`\n${results.length - bad}/${results.length} 통과`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error('E2E 실패:', e); process.exit(2); });
