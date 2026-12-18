// 브라우저 확인: 프로필 창 누적 동행시간, 관리자 탭 사용자 관리(지정/해제 + 새로고침 유지), 게시판 상세에서 로고 → 지도
// 사용: node tests/e2e_admin_users.js <node_modules> <스크린샷 폴더>   환경: MODURO_E2E_BASE, MODURO_E2E_DB (임시 서버와 같은 DB)
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require(path.join(process.argv[2], 'playwright-core'));
const shotDir = process.argv[3];
const BASE = process.env.MODURO_E2E_BASE || 'http://127.0.0.1:8095';
const DB = process.env.MODURO_E2E_DB;
const results = [];
const check = (name, ok, d = '') => { results.push(ok); console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${d ? '  — ' + d : ''}`); };

async function makeUser(browser, n, role) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: 'ko-KR' });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('dialog', (d) => d.accept());                 // 확인 창은 '확인'
  const post = async (url, data, method = 'post') => (await ctx.request[method](BASE + url, { data })).json();
  const s = await post('/api/signup/start', { guardian_phone: '010-1234-5678', guardian_consent: true, name: `실명${n}`, email: `ua${n}@dgu.ac.kr` });
  await post('/api/signup/complete', { signup_token: s.signup_token, username: `ua_${n}`, password: 'abcd1234', password_confirm: 'abcd1234' });
  const l = await post('/api/login', { username: `ua_${n}`, password: 'abcd1234' });
  await post('/api/me/role', { role });
  await post('/api/me/profile', { nickname: `사용자${n}`, department: '컴퓨터공학과', student_id: `2021${n}0000`.slice(0, 10), birth_year: 2001, mbti: 'INFP', avatar: 3 }, 'put');
  if (role === 'requester') await post('/api/me/emergency-contact', { name: '보호자', phone: '010-1234-5678', relation: '부모', consent: true }, 'put');   // 등록 창이 시험을 가리지 않게
  return { ctx, page, errors, post, id: l.user.id };
}
const py = (code) => execFileSync('python', ['-I', '-c', code], { env: { ...process.env, PYTHONIOENCODING: 'utf-8' } });

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const adm = await makeUser(browser, 1, 'requester');
  const stu = await makeUser(browser, 2, 'companion');
  py(`import sqlite3;c=sqlite3.connect(r'${DB}');c.execute("UPDATE users SET is_admin=1 WHERE id=${adm.id}");`
    + `c.execute("INSERT INTO requests (requester_id,companion_id,status,created_at,duration_sec,completed) VALUES (${adm.id},${stu.id},'done',1,4500,1)");c.commit()`);

  // 프로필 창의 누적 동행시간
  const p = stu.page;
  await p.goto(BASE); await p.waitForSelector('#view-main:not([hidden])');
  await p.click('#btn-profile'); await p.waitForSelector('#dlg-profile[open]');
  await p.waitForFunction(() => document.querySelector('#profile-stats').textContent.includes('동행'));
  const stat = await p.textContent('#profile-stats');
  check('프로필 창에 동행 횟수·누적 동행시간', stat.includes('동행 1회') && stat.includes('1시간 15분'), stat);
  await p.keyboard.press('Escape'); await p.waitForSelector('#dlg-profile', { state: 'hidden' });

  // 관리자 탭 사용자 관리
  const a = adm.page;
  await a.goto(BASE); await a.waitForSelector('#view-main:not([hidden])');
  await a.click('#tab-admin');
  await a.waitForSelector('.user-admin-item');
  check('일반 사용자 화면에는 관리자 탭 없음', !(await p.isVisible('#tab-admin')));
  const rowText = await a.textContent('.user-admin');
  check('목록에 누적 동행시간 표시', rowText.includes('1시간 15분'), '');
  check('본인 행 해제 버튼은 비활성', await a.locator('.user-admin-item', { hasText: '사용자1' }).locator('button').isDisabled());
  await a.fill('#ua-q', '사용자2'); await a.click('.user-admin-search button');
  await a.waitForFunction(() => document.querySelectorAll('.user-admin-item').length === 1);
  await a.locator('.user-admin-item', { hasText: '사용자2' }).locator('button').click();
  await a.waitForSelector('.user-admin-item .user-admin-badge');
  check('관리자로 지정되고 배지가 보임', true);
  await a.reload(); await a.waitForSelector('#view-main:not([hidden])'); await a.click('#tab-admin'); await a.waitForSelector('.user-admin-item');
  const t2 = await a.locator('.user-admin-item', { hasText: '사용자2' }).textContent();
  check('새로고침해도 관리자 유지', t2.includes('관리자'), t2.trim().slice(0, 60));
  await p.reload(); await p.waitForSelector('#view-main:not([hidden])');
  check('지정된 사용자는 다시 로그인 없이 관리자 탭이 보임', await p.isVisible('#tab-admin'));
  await a.locator('.user-admin-item', { hasText: '사용자2' }).locator('button').click();
  await a.waitForFunction(() => !document.querySelector('.user-admin-item .user-admin-badge') || document.querySelectorAll('.user-admin-badge').length === 1);
  await a.screenshot({ path: `${shotDir}/50-user-admin.png` });
  await a.reload(); await a.waitForSelector('#view-main:not([hidden])'); await a.click('#tab-admin'); await a.waitForSelector('.user-admin-item');
  const t3 = await a.locator('.user-admin-item', { hasText: '사용자2' }).textContent();
  check('해제 후 새로고침해도 유지', !t3.includes('관리자 해제'), t3.trim().slice(0, 60));

  // 로고 → 지도 (게시판 상세 화면에서)
  await adm.post('/api/posts', { title: '로고 시험', body: '본문', category: '자유게시판' });
  await a.click('#tab-board'); await a.waitForSelector('#board-root .item-btn');
  await a.click('#board-root .item-btn');
  await a.waitForSelector('#board-root >> text=로고 시험');
  await a.click('#btn-home');
  await a.waitForSelector('#panel-map:not([hidden])');
  check('게시판 상세에서 로고를 누르면 지도 탭', (await a.getAttribute('#tab-map', 'aria-selected')) === 'true');
  await a.click('#tab-ai'); await a.focus('#btn-home'); await a.keyboard.press('Enter');
  await a.waitForSelector('#panel-map:not([hidden])');
  check('키보드(Enter)로도 이동, AI 탭에서도 동작', true);
  const outline = await a.$eval('#btn-home', (el) => { el.focus(); return getComputedStyle(el).outlineStyle; });
  check('포커스 표시가 보임', outline !== 'none', outline);
  const border = await a.$eval('#btn-home', (el) => getComputedStyle(el).borderTopWidth + ' ' + getComputedStyle(el).backgroundColor);
  check('버튼 테두리·배경 없음', border.startsWith('0px') && border.includes('rgba(0, 0, 0, 0)'), border);

  const errs = [...adm.errors, ...stu.errors];
  check('자바스크립트 오류 없음', errs.length === 0, errs.join(' | '));
  await browser.close();
  const bad = results.filter((x) => !x).length;
  console.log(`\n${results.length - bad}/${results.length} 통과`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
