// SOS 화면 확인(한 번): 카운트다운, 취소(서버에 아무것도 안 남음), 바깥 클릭 무시, 모바일 폭 헤더.
// 사용: node tests/e2e_sos.js <playwright-core가 있는 node_modules> <스크린샷 폴더>   (서버를 빈 DB로 먼저 띄울 것)
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require(path.join(process.argv[2], 'playwright-core'));
const shotDir = process.argv[3];
const BASE = process.env.MODURO_E2E_BASE || 'http://127.0.0.1:8128';
const DB = process.env.MODURO_E2E_DB;
const results = [];
const check = (name, ok, d = '') => { results.push(ok); console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${d ? '  — ' + d : ''}`); };

async function makeUser(browser, n, role, viewport) {
  const ctx = await browser.newContext({ viewport, locale: 'ko-KR' });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const post = async (url, data, method = 'post') => (await ctx.request[method](BASE + url, { data })).json();
  const s = await post('/api/signup/start', { guardian_phone: '010-1234-5678', guardian_consent: true, name: `실명${n}`, email: `sos${n}@dgu.ac.kr` });
  await post('/api/signup/complete', { signup_token: s.signup_token, username: `sos_${n}`, password: 'abcd1234', password_confirm: 'abcd1234' });
  await post('/api/login', { username: `sos_${n}`, password: 'abcd1234' });
  await post('/api/me/role', { role });
  await post('/api/me/profile', { nickname: `닉${n}`, department: '컴퓨터공학과', student_id: `2021${n}0000`.slice(0, 10), birth_year: 2001, mbti: 'INFP', avatar: 3 }, 'put');
  return { ctx, page, errors, post };
}

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const stu = await makeUser(browser, 1, 'requester', { width: 1280, height: 900 });
  const comp = await makeUser(browser, 2, 'companion', { width: 1280, height: 900 });
  const adm = await makeUser(browser, 3, 'requester', { width: 1280, height: 900 });
  execFileSync('python', ['-I', path.join(__dirname, '..', 'server.py'), 'make-admin', 'sos_3'], { env: { ...process.env, MODURO_DB: DB } });
  const p = stu.page;
  await p.goto(BASE); await p.waitForSelector('#view-main:not([hidden])');

  // 비상연락처가 없으면 등록 화면이 먼저 뜸 → 가입 때 번호가 미리 채워짐
  await p.waitForSelector('#dlg-contact[open]');
  check('비상연락처 등록 화면 + 가입 번호 미리 채움', (await p.inputValue('#ct-phone')) === '010-1234-5678');
  await p.fill('#ct-name', '김보호'); await p.selectOption('#ct-relation', '부모');
  await p.click('#form-contact button[type=submit]');
  check('동의 체크 없이는 저장 안 됨', (await p.textContent('#form-contact .form-error')).includes('동의'));
  await p.check('#ct-consent'); await p.click('#form-contact button[type=submit]');
  await p.waitForSelector('#dlg-contact', { state: 'hidden' });

  check('요구자에게 SOS 버튼 보임', await p.isVisible('#btn-sos'));
  await comp.page.goto(BASE); await comp.page.waitForSelector('#view-main:not([hidden])');
  check('동행자에게는 SOS 버튼 없음', !(await comp.page.isVisible('#btn-sos')));
  const box = await p.locator('#btn-sos').boundingBox();
  const pbox = await p.locator('#btn-profile').boundingBox();
  check('SOS 지름 64~72px, 프로필 버튼 왼쪽 12~16px 간격', box.width >= 64 && box.width <= 72 && Math.abs(pbox.x - (box.x + box.width) - 14) <= 2, `${box.width} gap ${Math.round(pbox.x - box.x - box.width)}`);

  // 카운트다운 → 취소
  await p.click('#btn-sos');
  await p.waitForSelector('#dlg-sos[open]');
  check('누르면 확인 없이 바로 카운트다운(7)', (await p.textContent('#sos-count')) === '7');
  await p.mouse.click(5, 5);                       // 바깥 클릭
  check('바깥을 눌러도 안 닫힘', await p.locator('#dlg-sos').evaluate((d) => d.open));
  await p.click('#btn-sos', { force: true }).catch(() => {});
  await p.waitForTimeout(2300);
  const n = Number(await p.textContent('#sos-count'));
  check('숫자가 줄어듦', n >= 4 && n <= 5, String(n));
  await p.screenshot({ path: `${shotDir}/40-sos-count.png` });
  await p.click('#sos-cancel');
  check('취소하면 닫힘', !(await p.locator('#dlg-sos').evaluate((d) => d.open)));
  await p.waitForTimeout(6000);                    // 원래 실행됐을 시각을 넘겨도
  const list = await (await adm.ctx.request.get(BASE + '/api/admin/sos')).json();
  check('취소하면 서버에 요청이 없음', list.sos.length === 0, JSON.stringify(list.sos));

  // 실제 실행 한 번: 위치 권한이 없어도 접수되고 관리자 화면에 뜸
  await p.click('#btn-sos');
  await p.waitForSelector('#sos-ok', { timeout: 15000 });
  check('접수 완료 화면 + 시연 문구', (await p.textContent('#dlg-sos')).includes('긴급 요청 접수 완료') && (await p.textContent('#dlg-sos')).includes('실제 문자 발송 및 119 신고는 이루어지지 않습니다'));
  check('위치 확인 불가로 표시(권한 없음)', (await p.textContent('#dlg-sos')).includes('현재 위치 확인 불가'));
  await p.screenshot({ path: `${shotDir}/41-sos-done.png` });
  await p.click('#sos-ok');
  await adm.page.goto(BASE); await adm.page.waitForSelector('#view-main:not([hidden])');
  await adm.page.click('#btn-contact-later');
  await adm.page.click('#tab-admin');
  await adm.page.waitForSelector('.sos-admin-item', { timeout: 8000 });
  const t = await adm.page.textContent('#sos-admin-root');
  check('관리자 탭 맨 위에 긴급 알림(이름·미확인), 보호자 번호는 없음', t.includes('긴급상황 발생') && t.includes('실명1') && t.includes('미확인') && !t.includes('010-'), t.slice(0, 120));
  await adm.page.click('[data-sosnext]');
  await p.waitForFunction(() => document.querySelector('#sos-status') && !document.querySelector('#sos-status').hidden && document.querySelector('#sos-status').textContent.includes('대응하고'), null, { timeout: 8000 });
  check('관리자가 대응 시작하면 학생 화면 상태가 바뀜', true);
  await adm.page.screenshot({ path: `${shotDir}/42-sos-admin.png` });

  // 모바일 폭 헤더
  const mob = await makeUser(browser, 4, 'requester', { width: 360, height: 740 });
  await mob.page.goto(BASE); await mob.page.waitForSelector('#view-main:not([hidden])');
  await mob.page.click('#btn-contact-later').catch(() => {});
  const mb = await mob.page.locator('#btn-sos').boundingBox();
  const over = await mob.page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  check('모바일: SOS 48px 이상, 가로 스크롤 없음', mb.width >= 48 && !over, `${mb.width}px over=${over}`);
  await mob.page.screenshot({ path: `${shotDir}/43-sos-mobile.png` });

  const errs = [...stu.errors, ...comp.errors, ...adm.errors, ...mob.errors];
  check('자바스크립트 오류 없음', errs.length === 0, errs.join(' | '));
  await browser.close();
  const bad = results.filter((x) => !x).length;
  console.log(`\n${results.length - bad}/${results.length} 통과`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
