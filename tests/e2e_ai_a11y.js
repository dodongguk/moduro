// 모두로 4단계 브라우저 E2E: AI 안내 화면 + 웹 접근성 점검(axe-core, 터치 크기, 글자 크기, 키보드, 포커스 표시).
// 사용: node tests/e2e_ai_a11y.js <playwright-core·axe-core가 있는 node_modules> <스크린샷 폴더>
// 서버를 빈 DB로 먼저 띄울 것 (MODURO_E2E_BASE, 기본 http://127.0.0.1:8127). 관리자 화면 점검을 위해 MODURO_E2E_DB(DB 경로)도 필요.
const path = require('path');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { chromium } = require(path.join(process.argv[2], 'playwright-core'));
const AXE = fs.readFileSync(path.join(process.argv[2], 'axe-core', 'axe.min.js'), 'utf8');
const shotDir = process.argv[3];
const BASE = process.env.MODURO_E2E_BASE || 'http://127.0.0.1:8127';
const DB = process.env.MODURO_E2E_DB;
const results = [];
function check(name, ok, detail = '') {
  results.push(ok);
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`);
}

async function axeCheck(page, label) {
  await page.evaluate(AXE);
  const r = await page.evaluate(async () => (await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] } })).violations
    .map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.slice(0, 3).map((n) => n.target.join(' ')) })));
  check(`axe(WCAG 2.1 A/AA) ${label}`, r.length === 0, r.map((v) => `${v.id}[${v.nodes.join(', ')}]`).join(' | '));
}

// 보이는 조작 요소가 44x44px 이상인지 (글 속에 끼어 있는 링크와 지도 조각은 제외)
async function sizeCheck(page, label) {
  const small = await page.evaluate(() => {
    const out = [];
    document.querySelectorAll('button, input:not([type=hidden]), select, textarea, [role=tab], [role=radio], summary, a[href]').forEach((el) => {
      if (el.closest('#map') && !el.closest('.leaflet-control')) return;           // 지도 위 표시물
      if (el.closest('.leaflet-control-attribution')) return;                       // 지도 저작권 표기(글 속 링크)
      if (el.closest('.ai-sources, .post-body, .help, p, li > a') && el.tagName === 'A') return;   // 문장 속 링크
      const cs = getComputedStyle(el), r = el.getBoundingClientRect();
      if (cs.visibility === 'hidden' || cs.display === 'none' || r.width === 0 || r.height === 0) return;
      if (el.type === 'checkbox' || el.type === 'radio') { if (r.width < 24 || r.height < 24) out.push(`${el.id || el.name || el.tagName} ${r.width | 0}x${r.height | 0}`); return; }
      if (r.width < 44 || r.height < 44) out.push(`${el.id || el.className || el.textContent.trim().slice(0, 12)} ${r.width | 0}x${r.height | 0}`);
    });
    return out;
  });
  check(`터치 크기 44px 이상 ${label}`, small.length === 0, small.slice(0, 6).join(' | '));
}

async function fontCheck(page, label) {
  const tiny = await page.evaluate(() => {
    const out = [];
    const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (!n.textContent.trim()) continue;
      const el = n.parentElement;
      if (el.closest('.leaflet-container, script, style')) continue;
      const cs = getComputedStyle(el), r = el.getBoundingClientRect();
      if (cs.visibility === 'hidden' || cs.display === 'none' || r.width === 0 || el.closest('[hidden]')) continue;
      if (el.closest('.visually-hidden')) continue;
      if (parseFloat(cs.fontSize) < 15) out.push(`${n.textContent.trim().slice(0, 14)} ${cs.fontSize}`);
    }
    return out;
  });
  check(`글자 크기 15px 이상 ${label}`, tiny.length === 0, tiny.slice(0, 5).join(' | '));
}

// Tab 키만으로 모든 조작 요소에 닿고, 닿을 때마다 포커스 표시(윤곽선)가 보이는지
async function keyboardCheck(page, label, rootSel) {
  const expected = await page.evaluate((sel) => {
    const root = document.querySelector(sel);
    return [...root.querySelectorAll('button, input:not([type=hidden]), select, textarea, a[href], [tabindex="0"]')]
      .filter((el) => { const r = el.getBoundingClientRect(); return r.width && r.height && getComputedStyle(el).visibility !== 'hidden' && !el.disabled && !el.closest('[hidden]') && !el.closest('#map'); }).length;
  }, rootSel);
  await page.evaluate((sel) => { const first = document.querySelector(sel); first.setAttribute('tabindex', '-1'); first.focus(); first.removeAttribute('tabindex'); }, `${rootSel} :is(h1,h2)`).catch(() => {});
  let reached = 0, noRing = [];
  const seen = new Set();
  for (let i = 0; i < expected + 12; i++) {
    await page.keyboard.press('Tab');
    const info = await page.evaluate((sel) => {
      const el = document.activeElement;
      if (!el || !document.querySelector(sel).contains(el)) return null;
      const cs = getComputedStyle(el);
      const ring = (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) >= 2) || (cs.boxShadow && cs.boxShadow !== 'none');
      return { key: String([...document.querySelectorAll('*')].indexOf(el)) + (el.id || el.className || el.tagName), ring: !!ring };
    }, rootSel);
    if (info && !seen.has(info.key)) { seen.add(info.key); reached++; if (!info.ring) noRing.push(info.key); }
  }
  check(`키보드(Tab)로 모든 조작 요소에 닿음 ${label}`, reached >= expected, `${reached}/${expected}`);
  check(`포커스 표시가 보임 ${label}`, noRing.length === 0, noRing.slice(0, 4).join(' | '));
}

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: 'ko-KR', geolocation: { latitude: 37.5585, longitude: 126.9995 }, permissions: ['geolocation'] });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => { if (m.type() === 'error' && !m.text().startsWith('Failed to load resource')) errors.push(m.text()); });
  page.on('response', (r) => { if (r.status() >= 400 && !(r.url().includes('/api/login') && r.status() === 401) && !(r.url().endsWith('/api/posts') && r.status() === 403)) errors.push(`${r.status()} ${new URL(r.url()).pathname}`); });

  // ---------------------------------------------------------------- 로그인 전 화면 접근성
  await page.goto(BASE);
  await page.waitForSelector('#view-login:not([hidden])');
  check('문서 언어가 한국어(lang=ko)', (await page.getAttribute('html', 'lang')) === 'ko');
  await axeCheck(page, '로그인 화면');
  await sizeCheck(page, '로그인 화면');
  await fontCheck(page, '로그인 화면');
  check('로그인 화면 왼쪽에 첫 화면 이미지(대체 글 있음)', await page.isVisible('.login-hero') && (await page.getAttribute('.login-hero', 'alt')).length > 10);
  const hb = await page.locator('.login-hero').boundingBox(), cb = await page.locator('#view-login .auth-card').boundingBox();
  check('이미지가 로그인 카드의 왼쪽', hb.x + hb.width <= cb.x + 1, `${Math.round(hb.x + hb.width)} <= ${Math.round(cb.x)}`);
  await page.click('text=회원가입');
  check('보호자 전화번호 입력칸(label 연결, tel)', !!(await page.$('label[for=su-guardian]')) && (await page.getAttribute('#su-guardian', 'type')) === 'tel');
  await axeCheck(page, '회원가입 1단계');
  await sizeCheck(page, '회원가입 1단계');
  await page.click('#view-signup1 [data-go=login]');

  // 사용자 만들기 (API) 후 로그인 화면으로 로그인
  const post = async (url, data, method = 'post') => (await ctx.request[method](BASE + url, { data })).json();
  const s = await post('/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': true,  name: '접근성', email: 'a11y@dgu.ac.kr' });
  await post('/api/signup/complete', { signup_token: s.signup_token, username: 'a11y_user', password: 'abcd1234', password_confirm: 'abcd1234' });
  await page.fill('#login-username', 'a11y_user');
  await page.fill('#login-password', 'abcd1234');
  await page.press('#login-password', 'Enter');
  await page.waitForSelector('#view-role:not([hidden])');
  await axeCheck(page, '역할 선택 화면');
  await sizeCheck(page, '역할 선택 화면');
  await post('/api/me/role', { role: 'requester' });
  await post('/api/me/profile', { nickname: '접근성왕', department: '불교학부', student_id: '2021000001', birth_year: 2002, mbti: 'INFP', avatar: 4 }, 'put');
  await page.goto(BASE);
  await page.waitForSelector('#view-main:not([hidden])');

  // ---------------------------------------------------------------- 지도 탭 안내 배너 (공지사항/종강)
  const pr = await page.locator('#promo').boundingBox(), mapBox = await page.locator('#map').boundingBox();
  check('배너가 지도 탭의 지도 위쪽에 있음', pr.y + pr.height <= mapBox.y + 1);
  check('처음에는 공지사항 장', await page.evaluate(() => document.querySelector('[data-slide="0"]').classList.contains('is-on')));
  await page.waitForFunction(() => document.querySelector('[data-slide="1"]').classList.contains('is-on'), null, { timeout: 4000 });
  check('2초 남짓 뒤 종강 장으로 넘어감', true);
  await page.waitForFunction(() => document.querySelector('[data-slide="0"]').classList.contains('is-on'), null, { timeout: 4000 });
  check('다시 공지사항 장으로 돌아옴(반복)', true);
  const tr = await page.evaluate(() => getComputedStyle(document.querySelector('.promo-slide')).transitionDuration);
  check('넘어가는 시간 0.3초', tr === '0.3s', tr);
  await page.click('#promo-pause');
  await page.waitForTimeout(300);
  const held = await page.evaluate(() => document.querySelector('.promo-slide.is-on').dataset.slide);
  await page.waitForTimeout(2800);
  check('멈춤 버튼을 누르면 넘어가지 않음', (await page.evaluate(() => document.querySelector('.promo-slide.is-on').dataset.slide)) === held);
  await page.click('#promo-pause');
  for (const t of ['report', 'board', 'ai']) {
    await page.click(`#tab-${t}`);
    check(`배너는 ${t} 탭에는 없음`, !(await page.isVisible('#promo')));
  }
  await page.click('#tab-map');
  await page.waitForSelector('#promo', { state: 'visible' });
  await page.locator('[data-slide="0"]').evaluate((el) => el.click());      // 공지사항 장 → 게시판 공지사항 카테고리
  await page.waitForSelector('#board-root [data-cat="공지사항"][aria-pressed=true]');
  check('공지사항 장을 누르면 게시판 공지사항이 열림', await page.isVisible('#panel-board'));

  // ---------------------------------------------------------------- AI 안내
  await page.click('#tab-ai');
  await page.waitForSelector('#ai-root #form-ai');
  await page.waitForFunction(() => document.querySelector('#ai-mode').textContent.length > 0);
  const modeText = await page.textContent('#ai-mode');
  check('AI 연결이 없으면 자료 검색 방식이라고 알려 줌', modeText.includes('AI 연결 없이') || modeText.includes('AI가 자료를'), modeText);
  check('질문 입력창과 보내기 버튼', await page.isVisible('#ai-q') && (await page.textContent('#btn-ai-send')) === '보내기');
  check('입력창에 접근 가능한 이름(label)', (await page.getAttribute('#ai-q', 'id')) === 'ai-q' && !!(await page.$('label[for=ai-q]')));
  await page.screenshot({ path: `${shotDir}/40-ai-empty.png` });

  await page.click('#btn-ai-send');
  check('빈 질문은 안내', (await page.textContent('#ai-error')).includes('입력해 주세요'));
  await page.fill('#ai-q', '수업도우미는 어떻게 신청하나요?');
  await page.press('#ai-q', 'Enter');
  await page.waitForSelector('#ai-log .ai-bot:not(:has-text("찾는 중"))', { timeout: 15000 });
  const bot1 = await page.locator('#ai-log .ai-bot').last();
  check('답변에 출처(참고한 자료) 목록이 있음', (await bot1.locator('.ai-sources li').count()) >= 1 && (await bot1.textContent()).includes('참고한 자료'));
  const link = bot1.locator('.ai-sources a').first();
  check('출처 링크는 새 창 + noopener', (await link.getAttribute('target')) === '_blank' && (await link.getAttribute('rel')).includes('noopener') && (await link.getAttribute('href')).startsWith('https://'));
  check('질문 입력창은 비워지고 다시 입력 가능', (await page.inputValue('#ai-q')) === '' && !(await page.isDisabled('#btn-ai-send')));
  await page.screenshot({ path: `${shotDir}/41-ai-answer.png` });

  await page.fill('#ai-q', '학생회관 엘리베이터는 어디에 있어요?');
  await page.click('#btn-ai-send');
  await page.waitForFunction(() => document.querySelectorAll('#ai-log .ai-bot').length === 2 && !document.querySelector('#ai-log .ai-bot:last-child').textContent.includes('찾는 중'));
  const bot2 = await page.locator('#ai-log .ai-bot').last();
  const t2 = await bot2.textContent();
  check('편의시설 위치는 "자료에 없어요, 센터에 문의해 주세요."', t2.includes('자료에 없어요, 센터에 문의해 주세요.') && (await bot2.locator('.ai-sources').count()) === 0, t2.slice(0, 60));
  await page.screenshot({ path: `${shotDir}/42-ai-notfound.png` });

  await page.click('[data-example]');
  await page.waitForFunction(() => document.querySelectorAll('#ai-log .ai-bot').length === 3 && !document.querySelector('#ai-log .ai-bot:last-child').textContent.includes('찾는 중'));
  check('예시 질문 버튼으로도 질문됨', true);

  await page.fill('#ai-q', '<img src=x onerror=alert(1)> 도우미');
  await page.click('#btn-ai-send');
  await page.waitForFunction(() => document.querySelectorAll('#ai-log .ai-bot').length === 4 && !document.querySelector('#ai-log .ai-bot:last-child').textContent.includes('찾는 중'));
  check('질문·답변의 HTML은 실행되지 않고 글자로 보임', (await page.locator('#ai-log img').count()) === 0);

  // ---------------------------------------------------------------- 탭별 접근성
  await axeCheck(page, 'AI 안내 탭');
  await sizeCheck(page, 'AI 안내 탭');
  await fontCheck(page, 'AI 안내 탭');
  await keyboardCheck(page, 'AI 안내 탭', '#panel-ai');

  await page.click('#tab-map');
  await page.waitForSelector('#map .leaflet-tile-loaded', { timeout: 15000 }).catch(() => {});
  await axeCheck(page, '지도 탭');
  await sizeCheck(page, '지도 탭');
  await fontCheck(page, '지도 탭');
  await page.click('#companion-fab');
  await axeCheck(page, '지도 탭(동행 카드 열림)');
  await sizeCheck(page, '지도 탭(동행 카드 열림)');
  await keyboardCheck(page, '지도 탭', '#panel-map');

  await page.click('#tab-report');
  await page.waitForSelector('#report-root [data-act=write]');
  await axeCheck(page, '시설 제보 목록');
  await sizeCheck(page, '시설 제보 목록');
  await page.click('#report-root [data-act=write]');
  await axeCheck(page, '시설 제보 쓰기');
  await sizeCheck(page, '시설 제보 쓰기');
  await keyboardCheck(page, '시설 제보 쓰기', '#panel-report');

  await page.click('#tab-board');
  await page.waitForSelector('#board-root .cat-bar');
  check('일반 사용자에게도 게시판 글쓰기 버튼이 있음', await page.isVisible('#board-root [data-act=write]'));
  const chips = await page.locator('#board-root .cat-bar [data-cat]').allTextContents();
  check('게시판 1차 카테고리: 전체/공지사항/자유게시판/이벤트', chips.join('|') === '전체|공지사항|자유게시판|이벤트', chips.join('|'));
  check('배너에서 들어왔으니 "공지사항"이 눌려 있음', (await page.getAttribute('#board-root [data-cat="공지사항"]', 'aria-pressed')) === 'true');
  await page.click('#board-root [data-cat="공지사항"]');
  await page.waitForFunction(() => document.querySelector('#board-root [data-cat="공지사항"]')?.getAttribute('aria-pressed') === 'true');
  check('공지사항 탭이 비어 있으면 안내 문구', (await page.textContent('#board-root .empty')).includes('공지사항이(가) 없어요'));
  await axeCheck(page, '게시판(카테고리 선택)');
  await page.click('#board-root [data-cat="자유게시판"]');
  await page.waitForSelector('#board-root [data-cat="자유게시판"][aria-pressed=true]');
  await axeCheck(page, '게시판 목록');
  await sizeCheck(page, '게시판 목록');
  const wr = await page.evaluate(async () => (await fetch('/api/posts', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ category: '공지사항', title: 'x', body: 'y' }) })).status);
  check('일반 사용자가 API로 공지사항을 써도 403', wr === 403, String(wr));
  await page.click('#board-root [data-act=write]');
  const opts = await page.locator('#po-cat option').allTextContents();
  check('일반 사용자는 글쓰기에서 자유게시판만 고를 수 있음', opts.join('|') === '자유게시판', opts.join('|'));
  await page.fill('#po-title', '자유게시판 점검 글');
  await page.fill('#po-body', '졸업 전에 벚꽃길 걷기');
  await page.click('#form-post button[type=submit]');
  await page.waitForSelector('#board-root .item-btn');
  check('일반 사용자도 자유게시판 글을 쓸 수 있음', (await page.textContent('#board-root .item-list')).includes('자유게시판 점검 글'));
  await axeCheck(page, '게시판 목록(글 있음)');

  await page.click('#btn-profile');
  await page.waitForSelector('#dlg-profile[open]');
  await axeCheck(page, '프로필 창');
  await sizeCheck(page, '프로필 창');
  await keyboardCheck(page, '프로필 창', '#dlg-profile');
  await page.keyboard.press('Escape');

  // 탭 키보드 조작 (방향키)
  await page.focus('#tab-map');
  await page.keyboard.press('ArrowRight');
  check('탭을 방향키로 이동', (await page.getAttribute('#tab-report', 'aria-selected')) === 'true');
  await page.keyboard.press('End');
  check('End 키로 마지막 탭(AI 안내)', (await page.getAttribute('#tab-ai', 'aria-selected')) === 'true');

  // 관리자 탭 (관리자 지정 후)
  if (DB) {
    execFileSync('python', [path.join(__dirname, '..', 'server.py'), 'make-admin', 'a11y_user'], { env: { ...process.env, MODURO_DB: DB } });
    await page.reload();
    await page.waitForSelector('#view-main:not([hidden])');
    await page.click('#tab-admin');
    await page.waitForSelector('#admin-root h2');
    await axeCheck(page, '관리자 탭');
    await sizeCheck(page, '관리자 탭');
    // 관리자: 게시판에서 공지사항·이벤트를 쓸 수 있고, 공지사항은 전체 목록 맨 위에 고정
    await page.click('#tab-board');
    await page.waitForSelector('#board-root [data-act=write]');
    await page.click('#board-root [data-act=write]');
    const aopts = await page.locator('#po-cat option').allTextContents();
    check('관리자는 세 카테고리를 모두 고를 수 있음', aopts.join('|') === '공지사항|자유게시판|이벤트', aopts.join('|'));
    await page.selectOption('#po-cat', '공지사항');
    await page.fill('#po-title', '기말 공지');
    await page.fill('#po-body', '공지 내용이에요.');
    await page.click('#form-post button[type=submit]');
    await page.waitForSelector('#board-root .item-btn');
    const first = await page.locator('#board-root .item-btn').first().textContent();
    check('공지사항이 전체 목록 맨 위에 "공지사항" 표시와 함께 보임', first.includes('공지사항') && first.includes('기말 공지'), first.slice(0, 40));
    await page.click('#board-root .item-btn');
    await page.waitForSelector('#pd-cat');
    check('글 상세에도 카테고리가 보임', (await page.textContent('#pd-cat')) === '공지사항');
    await axeCheck(page, '게시글 상세(관리자)');
    await page.click('#board-root [data-act=back]');
    await page.waitForSelector('#board-root [data-cat="이벤트"]');
    await page.click('#board-root [data-cat="이벤트"]');
    await page.waitForSelector('#board-root [data-cat="이벤트"][aria-pressed=true]');
    check('이벤트 탭에는 공지사항이 안 보임', (await page.locator('#board-root .item-btn').count()) === 0);
    await page.click('#tab-admin');
    await page.waitForSelector('#admin-root h2');
    await page.focus('#tab-map');
    await page.keyboard.press('End');
    check('관리자에게는 End 키가 관리자 탭까지 감', (await page.getAttribute('#tab-admin', 'aria-selected')) === 'true');
  }

  // 모바일 폭
  const m = await browser.newContext({ viewport: { width: 390, height: 800 }, locale: 'ko-KR' });
  await m.request.post(BASE + '/api/login', { data: { username: 'a11y_user', password: 'abcd1234' } });
  const mp = await m.newPage();
  await mp.goto(BASE);
  await mp.waitForSelector('#view-main:not([hidden])');
  for (const tab of ['map', 'report', 'board', 'ai']) {
    await mp.click(`#tab-${tab}`);
    await mp.waitForTimeout(500);
    const over = await mp.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1);
    check(`모바일 390px 가로 스크롤 없음 (${tab})`, !over);
  }
  await sizeCheck(mp, '모바일 AI 안내');
  await mp.screenshot({ path: `${shotDir}/43-ai-mobile.png` });

  check('브라우저 콘솔/네트워크 오류 없음', errors.length === 0, errors.slice(0, 5).join(' | '));
  await browser.close();
  const bad = results.filter((x) => !x).length;
  console.log(`\n${results.length - bad}/${results.length} 통과`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error('E2E 실패:', e); process.exit(2); });
