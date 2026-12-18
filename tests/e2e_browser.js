// 모두로 1단계 브라우저 E2E 점검 (Edge 헤드리스)
// 사용: node tests/e2e_browser.js <playwright-core가 설치된 node_modules 경로> <스크린샷 폴더>
// 서버를 먼저 띄워야 함: MODURO_PORT=8123, 빈 DB (README 참고). Edge(msedge)로 실행.
const path = require('path');
const { chromium } = require(path.join(process.argv[2], 'playwright-core'));
const shotDir = process.argv[3];
const BASE = process.env.MODURO_E2E_BASE || 'http://127.0.0.1:8123';

const results = [];
function check(name, ok, detail = '') {
  results.push({ name, ok, detail });
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`);
}

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 860 }, locale: 'ko-KR' });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => { if (m.type() === 'error' && !m.text().startsWith('Failed to load resource')) errors.push(m.text()); });
  // 응답 오류는 URL로 판단: 틀린 비밀번호 로그인(401)처럼 일부러 만든 것만 허용
  page.on('response', (r) => {
    if (r.status() < 400) return;
    const u = new URL(r.url()).pathname;
    const expected = (u === '/api/login' && r.status() === 401);
    if (!expected) errors.push(`${r.status()} ${u}`);
  });

  await page.goto(BASE);
  await page.waitForSelector('#view-login:not([hidden])');
  check('첫 화면은 로그인', await page.isVisible('#login-username'));
  const focused = await page.waitForFunction(() => document.activeElement.id === 'login-username', null, { timeout: 2000 }).then(() => true, () => false);
  check('로그인 화면 포커스가 아이디 칸', focused);
  await page.screenshot({ path: `${shotDir}/01-login-pc.png` });

  // 회원가입 1단계
  await page.click('text=회원가입');
  await page.fill('#su-name', '김동국');
  await page.fill('#su-email', 'kim@gmail.com');
  await page.click('#form-signup1 button[type=submit]');
  const err1 = await page.textContent('#form-signup1 .form-error');
  check('학교 메일 아니면 거부', /dgu\.ac\.kr/.test(err1), err1);
  await page.fill('#su-email', 'kimdg@dgu.ac.kr');
  await page.click('#form-signup1 button[type=submit]');
  check('보호자 전화번호를 안 쓰면 거부', (await page.textContent('#form-signup1 .form-error')).includes('보호자 전화번호'));
  await page.fill('#su-guardian', '12-34');
  await page.click('#form-signup1 button[type=submit]');
  check('이상한 전화번호는 거부', (await page.textContent('#form-signup1 .form-error')).includes('전화번호를 다시'));
  await page.fill('#su-guardian', '01012345678');
  check('수집 목적 동의 문구가 화면에 있음', (await page.textContent('.privacy-box')).includes('수집 목적') && (await page.textContent('.privacy-box')).includes('보호자에게 연락'));
  await page.click('#form-signup1 button[type=submit]');
  check('동의하지 않으면 가입 진행 안 됨', (await page.textContent('#form-signup1 .form-error')).includes('동의'));
  await page.check('#su-consent');
  await page.click('#form-signup1 button[type=submit]');
  await page.waitForSelector('#view-signup2:not([hidden])');
  check('메일 확인 후 2단계로 이동', true);
  await page.screenshot({ path: `${shotDir}/02-signup2-pc.png` });

  // 회원가입 2단계
  await page.fill('#su-username', 'kimdg_01');
  await page.click('#btn-check-username');
  await page.waitForFunction(() => document.querySelector('#su-username-help').classList.contains('ok'));
  check('아이디 중복 확인(사용 가능)', true, await page.textContent('#su-username-help'));
  await page.fill('#su-password', 'abcd1234');
  await page.fill('#su-password2', 'abcd12345');
  check('비밀번호 불일치 실시간 안내', (await page.textContent('#su-password2-help')).includes('일치하지 않아요'));
  await page.click('#form-signup2 button[type=submit]');
  check('불일치면 가입 막힘', (await page.textContent('#form-signup2 .form-error')).includes('일치하지'));
  await page.fill('#su-password2', 'abcd1234');
  await page.click('#form-signup2 button[type=submit]');
  await page.waitForSelector('#view-login:not([hidden])');
  check('가입 후 로그인 화면으로 복귀', true, await page.textContent('#view-login .form-success'));
  check('가입한 아이디가 미리 채워짐', await page.inputValue('#login-username') === 'kimdg_01');

  // 같은 아이디로 다시 가입 시도 → 중복
  await page.click('text=회원가입');
  await page.fill('#su-name', '박중복');
  await page.fill('#su-email', 'park@dgu.ac.kr');
  await page.fill('#su-guardian', '010-9999-8888');
  await page.check('#su-consent');
  await page.click('#form-signup1 button[type=submit]');
  await page.waitForSelector('#view-signup2:not([hidden])');
  await page.fill('#su-username', 'kimdg_01');
  await page.click('#btn-check-username');
  await page.waitForFunction(() => document.querySelector('#su-username-help').classList.contains('bad'));
  check('이미 있는 아이디는 중복 안내', (await page.textContent('#su-username-help')).includes('이미 사용 중'));
  await page.click('#view-signup2 [data-go=signup1]');
  await page.click('#view-signup1 [data-go=login]');

  // 로그인 (키보드로 Enter 제출)
  await page.fill('#login-username', 'kimdg_01');
  await page.fill('#login-password', 'wrong999');
  await page.press('#login-password', 'Enter');
  await page.waitForFunction(() => document.querySelector('#form-login .form-error').textContent.length > 0);
  check('틀린 비밀번호 거부', true, await page.textContent('#form-login .form-error'));
  await page.fill('#login-password', 'abcd1234');
  await page.press('#login-password', 'Enter');
  await page.waitForSelector('#view-role:not([hidden])');
  check('최초 로그인 → 역할 선택 화면', true);
  await page.screenshot({ path: `${shotDir}/03-role-pc.png` });

  // 역할 선택: 키보드만 사용 (Tab으로 카드, 방향키로 이동, Enter로 확정)
  await page.focus('.role-card[data-role=requester]');
  await page.keyboard.press('ArrowRight');
  check('방향키로 역할 이동', await page.getAttribute('.role-card[data-role=companion]', 'aria-checked') === 'true');
  await page.keyboard.press('ArrowLeft');
  await page.keyboard.press('Tab');
  check('Tab으로 확인 버튼 이동', await page.evaluate(() => document.activeElement.id) === 'btn-role-confirm');
  await page.keyboard.press('Enter');
  await page.waitForSelector('#view-main:not([hidden])');
  check('역할 저장 후 메인 이동', true);
  check('처음엔 지도 탭', await page.getAttribute('#tab-map', 'aria-selected') === 'true' && await page.isVisible('#panel-map'));
  await page.screenshot({ path: `${shotDir}/04-main-pc.png` });

  // 탭 키보드 이동
  await page.focus('#tab-map');
  await page.keyboard.press('ArrowRight');
  check('방향키로 탭 이동(시설 제보)', await page.isVisible('#panel-report') && !(await page.isVisible('#panel-map')));
  await page.waitForSelector('#report-root h2', { timeout: 3000 }).catch(() => {});   // 제보 화면이 다 그려진 뒤(포커스가 옮겨진 뒤)에
  await page.focus('#tab-report');                                                  // 탭에 다시 초점을 두고 End 키를 누름
  await page.keyboard.press('End');
  await page.waitForSelector('#panel-ai', { state: 'visible', timeout: 3000 }).catch(() => {});
  check('End 키로 마지막 탭(AI 안내)', await page.isVisible('#panel-ai'));
  await page.keyboard.press('Home');

  // 프로필
  await page.click('#btn-profile');
  await page.waitForSelector('#dlg-profile[open]');
  check('프로필: 이름 자동 입력·읽기 전용', await page.inputValue('#pf-name') === '김동국' && await page.getAttribute('#pf-name', 'readonly') !== null);
  check('프로필: 역할 표시', (await page.textContent('#profile-role')).includes('동행 요구자'));
  const opts = await page.$$eval('#pf-birth option', (o) => o.map((x) => x.textContent));
  check('출생연도 1980~2020, "2002년생" 형식', opts[1] === '1980년생' && opts[opts.length - 1] === '2020년생' && opts.includes('2002년생'), `${opts.length - 1}개`);
  await page.click('#btn-avatar');
  check('사진 누르면 12개 펼침', (await page.$$('.avatar-option:visible')).length === 12);
  await page.screenshot({ path: `${shotDir}/05-profile-grid-pc.png` });
  await page.click('.avatar-option[data-n="7"]');
  check('고르면 펼침 닫히고 사진 바뀜', await page.isHidden('#avatar-grid') && (await page.getAttribute('#profile-avatar', 'src')).includes('zodiac-07'));
  await page.fill('#pf-nickname', '말띠동행');
  await page.fill('#pf-department', '컴퓨터공학과');
  await page.fill('#pf-student-id', '2021112233');
  await page.selectOption('#pf-birth', '2002');
  await page.fill('#pf-mbti', 'infj');
  check('MBTI 자동 대문자', await page.inputValue('#pf-mbti') === 'INFJ');
  await page.click('#form-profile button[type=submit]');
  await page.waitForFunction(() => document.querySelector('#form-profile .form-success').textContent.includes('저장'));
  check('저장 성공 안내', true);
  check('상단 프로필 버튼 사진도 바뀜', (await page.getAttribute('#topbar-avatar', 'src')).includes('zodiac-07'));
  await page.screenshot({ path: `${shotDir}/06-profile-saved-pc.png` });
  await page.keyboard.press('Escape');
  check('Esc로 프로필 닫기', !(await page.isVisible('#dlg-profile')));

  // 새로고침: 세션 유지 + 역할 화면 건너뜀 + 프로필 유지
  await page.reload();
  await page.waitForSelector('#view-main:not([hidden])');
  check('새로고침해도 로그인 유지, 역할 화면 건너뜀', true);
  await page.click('#btn-profile');
  const saved = await page.evaluate(() => ({
    nick: document.querySelector('#pf-nickname').value, dept: document.querySelector('#pf-department').value,
    sid: document.querySelector('#pf-student-id').value, birth: document.querySelector('#pf-birth').selectedOptions[0].textContent,
    mbti: document.querySelector('#pf-mbti').value, avatar: document.querySelector('#profile-avatar').getAttribute('src'),
  }));
  check('다시 열어도 프로필 그대로', saved.nick === '말띠동행' && saved.dept === '컴퓨터공학과' && saved.sid === '2021112233'
    && saved.birth === '2002년생' && saved.mbti === 'INFJ' && saved.avatar.includes('zodiac-07'), JSON.stringify(saved));

  // 로그아웃 후 재로그인 → 역할 화면 없이 바로 메인
  await page.click('#btn-logout');
  await page.waitForSelector('#view-login:not([hidden])');
  await page.fill('#login-username', 'kimdg_01');
  await page.fill('#login-password', 'abcd1234');
  await page.press('#login-password', 'Enter');
  await page.waitForSelector('#view-main:not([hidden])');
  check('재로그인 시 역할 선택 건너뜀', await page.isHidden('#view-role'));

  // 모바일
  const m = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2, locale: 'ko-KR' });
  const mp = await m.newPage();
  await mp.goto(BASE);
  await mp.waitForSelector('#view-login:not([hidden])');
  const overflow = await mp.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  check('모바일 로그인: 가로 스크롤 없음', !overflow);
  await mp.screenshot({ path: `${shotDir}/07-login-mobile.png` });
  await mp.fill('#login-username', 'kimdg_01');
  await mp.fill('#login-password', 'abcd1234');
  await mp.tap('#form-login button[type=submit]');
  await mp.waitForSelector('#view-main:not([hidden])');
  check('모바일 메인: 가로 스크롤 없음', !(await mp.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)));
  const tabH = await mp.$eval('#tab-map', (e) => e.getBoundingClientRect().height);
  check('모바일 탭 터치 높이 ≥ 48px', tabH >= 48, `${tabH}px`);
  await mp.screenshot({ path: `${shotDir}/08-main-mobile.png` });
  await mp.tap('#btn-profile');
  await mp.tap('#btn-avatar');
  await mp.screenshot({ path: `${shotDir}/09-profile-mobile.png`, fullPage: true });

  check('브라우저 콘솔 오류 없음', errors.length === 0, errors.join(' | '));
  await browser.close();
  const failed = results.filter((r) => !r.ok).length;
  console.log(`\n${results.length - failed}/${results.length} 통과`);
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
