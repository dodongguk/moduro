// 모두로 3단계 브라우저 E2E: 시설 제보 · 관리자 답변 · 게시판. 서로 다른 브라우저 3개(사용자 둘, 관리자)로 직접 눌러 본다.
// 사용: node tests/e2e_board.js <playwright-core가 있는 node_modules> <스크린샷 폴더>
// 서버를 빈 DB로 먼저 띄울 것. 환경변수: MODURO_E2E_BASE(기본 http://127.0.0.1:8125), MODURO_E2E_DB(서버가 쓰는 DB 경로 — 관리자 지정 명령에 사용)
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require(path.join(process.argv[2], 'playwright-core'));
const shotDir = process.argv[3];
const BASE = process.env.MODURO_E2E_BASE || 'http://127.0.0.1:8125';
const DB = process.env.MODURO_E2E_DB;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
function check(name, ok, detail = '') {
  results.push(ok);
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`);
}

async function makeUser(browser, label, n) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: 'ko-KR' });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(`${label} ${e.message}`));
  page.on('console', (m) => { if (m.type() === 'error' && !m.text().startsWith('Failed to load resource')) errors.push(`${label} ${m.text()}`); });
  page.on('response', (r) => { if (r.status() >= 400) errors.push(`${label} ${r.status()} ${new URL(r.url()).pathname}`); });
  const post = async (url, data, method = 'post') => (await ctx.request[method](BASE + url, { data })).json();
  const s = await post('/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': true,  name: `실명${n}`, email: `bd${n}@dgu.ac.kr` });
  await post('/api/signup/complete', { signup_token: s.signup_token, username: `bd_${n}`, password: 'abcd1234', password_confirm: 'abcd1234' });
  await post('/api/login', { username: `bd_${n}`, password: 'abcd1234' });
  await post('/api/me/role', { role: n % 2 ? 'requester' : 'companion' });
  await post('/api/me/profile', { nickname: label, department: '컴퓨터공학과', student_id: `2021${n}0000`.slice(0, 10), birth_year: 2001, mbti: 'INFP', avatar: n + 2 }, 'put');
  return { ctx, page, errors, label };
}
const openTab = async (page, id) => { await page.click(`#tab-${id}`); await page.waitForSelector(`#panel-${id}:not([hidden])`); };
const toastText = (page) => page.locator('.toast').allTextContents();

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const u1 = await makeUser(browser, '제보왕', 1);
  const u2 = await makeUser(browser, '댓글러', 2);
  const ad = await makeUser(browser, '관리자님', 3);
  // 관리자 지정: python server.py make-admin 아이디
  let adminOk = true;
  try {
    execFileSync('python', ['-I', path.join(__dirname, '..', 'server.py'), 'make-admin', 'bd_3'], { env: { ...process.env, MODURO_DB: DB } });
  } catch { adminOk = false; }
  check('python server.py make-admin bd_3 (종료 코드 0)', adminOk);
  for (const u of [u1, u2, ad]) { await u.page.goto(BASE); await u.page.waitForSelector('#view-main:not([hidden])'); }
  const [p1, p2, pa] = [u1.page, u2.page, ad.page];

  check('일반 사용자에게는 관리자 탭이 없음', !(await p1.isVisible('#tab-admin')));
  check('관리자에게는 관리자 탭이 보임', await pa.isVisible('#tab-admin'));

  // ---------------------------------------------------------------- 시설 제보
  await openTab(p1, 'report');
  check('제보 첫 화면: 빈 목록 안내 + 맨 아래 글쓰기 버튼', (await p1.textContent('#report-root')).includes('아직 쓴 제보가 없어요') && await p1.isVisible('#report-root [data-act=write]'));
  await p1.click('#report-root [data-act=write]');
  check('글쓰기 화면: 장소/유형 기본문구/상세 내용', await p1.isVisible('#rp-place') && await p1.isVisible('#rp-desc'));
  const sel0 = await p1.$eval('#rp-category', (s) => s.options[s.selectedIndex].text);
  check('불편 유형 첫 문구는 "유형을 선택해 주세요."', sel0 === '유형을 선택해 주세요.', sel0);
  const opts = await p1.$$eval('#rp-category option', (o) => o.map((x) => x.text));
  check('유형 5가지', JSON.stringify(opts.slice(1)) === JSON.stringify(['계단 혹은 경사로', '승강기', '장애인 화장실', '통행 장애물', '기타']), opts.join(' / '));
  await p1.click('#form-report button[type=submit]');
  check('빈 칸이면 등록 안 됨', (await p1.textContent('#form-report .form-error')).includes('시설 또는 장소'));
  await p1.fill('#rp-place', '중앙도서관 1층 승강기');
  await p1.click('#form-report button[type=submit]');
  check('유형을 안 고르면 안내', (await p1.textContent('#form-report .form-error')).includes('불편 유형'));
  await p1.selectOption('#rp-category', '승강기');
  const sel1 = await p1.$eval('#rp-category', (s) => s.options[s.selectedIndex].text);
  check('고르면 문구가 선택한 유형으로 바뀜', sel1 === '승강기');
  await p1.fill('#rp-desc', '문이 닫히다 멈춰서 휠체어가 낄 뻔했어요.');
  await p1.screenshot({ path: `${shotDir}/30-report-write.png` });
  await p1.click('#form-report button[type=submit]');
  await p1.waitForSelector('#report-root .item-list');
  check('등록하면 첫 화면으로 돌아가 목록 맨 위에 보임', (await p1.textContent('#report-root .item-list li:first-child')).includes('중앙도서관 1층 승강기'));
  check('아직 답변 없음 표시', (await p1.textContent('#report-root .item-list li:first-child')).includes('처리 대기'));
  await p1.click('#report-root .item-btn');
  await sleep(400);
  check('답변 없는 제보를 누르면 "아직 처리되지 않은 항목입니다!" 알림', (await toastText(p1)).some((t) => t.includes('아직 처리되지 않은 항목입니다!')));
  check('그리고 목록 화면은 그대로', await p1.isVisible('#report-root .item-list') && !(await p1.locator('#report-root dl.detail').count()));
  await p1.screenshot({ path: `${shotDir}/31-report-list.png` });

  await openTab(p2, 'report');
  await p2.waitForSelector('#report-root .empty, #report-root .item-list');
  check('다른 사용자는 남의 제보를 볼 수 없음', (await p2.textContent('#report-root')).includes('아직 쓴 제보가 없어요'));

  // ---------------------------------------------------------------- 관리자 답변
  await openTab(pa, 'admin');
  await pa.waitForSelector('.admin-item');
  const adminText = await pa.textContent('#admin-root');
  check('관리자는 모든 제보를 봄(작성자 닉네임, 실명·학번 없음)', adminText.includes('중앙도서관 1층 승강기') && adminText.includes('제보왕') && !/실명1|20211/.test(adminText));
  await pa.screenshot({ path: `${shotDir}/32-admin.png` });
  await pa.fill('.admin-item textarea', '이번 주 안에 점검하겠습니다. 제보 감사합니다.');
  await pa.click('[data-answer]');
  await pa.waitForFunction(() => document.querySelector('.admin-item .status-done'));
  check('관리자 답변 저장 → "답변 완료"', true);
  const t1 = await p1.waitForFunction(() => [...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('관리자가 답변')), null, { timeout: 8000 }).then(() => true, () => false);
  check('제보자에게 답변 알림(3초 폴링)', t1);
  await openTab(p1, 'map'); await openTab(p1, 'report');
  await p1.waitForSelector('#report-root .status-done');
  await p1.click('#report-root .item-btn');
  await p1.waitForSelector('#report-root dl.detail');
  const det = await p1.textContent('#report-root dl.detail');
  check('답변이 있으면 눌렀을 때 답변을 보여줌', det.includes('이번 주 안에 점검하겠습니다') && det.includes('문이 닫히다'));
  await p1.screenshot({ path: `${shotDir}/33-report-answer.png` });
  await p1.click('#report-root [data-act=back]');
  await p1.waitForSelector('#report-root .item-list');
  check('뒤로가기 → 제보 목록', await p1.isVisible('#report-root .item-list'));
  // 일반 사용자의 관리자 API 직접 호출
  const st403 = await p1.evaluate(async () => (await fetch('/api/admin/reports')).status);
  check('일반 사용자가 관리자 API를 직접 불러도 403', st403 === 403);

  // ---------------------------------------------------------------- 게시판
  await openTab(p1, 'board');
  await p1.waitForSelector('#board-root [data-act=write]');
  check('게시판 첫 화면: 글쓰기 버튼과 검색(돋보기)', await p1.isVisible('#board-root [data-act=write]') && await p1.isVisible('.search-btn') && await p1.isVisible('#bd-q'));
  await p1.click('#board-root [data-act=write]');
  await p1.fill('#po-title', '   ');
  await p1.fill('#po-body', '내용만 있음');
  await p1.click('#form-post button[type=submit]');
  check('제목이 공백뿐이면 등록 안 됨', (await p1.textContent('#form-post .form-error')).includes('제목'));
  await p1.fill('#po-title', '휠체어 경사로 후기');
  await p1.fill('#po-body', '   ');
  await p1.click('#form-post button[type=submit]');
  check('내용이 공백뿐이면 등록 안 됨', (await p1.textContent('#form-post .form-error')).includes('내용'));
  await p1.fill('#po-body', '본관 뒤쪽 경사로가 완만해서 혼자서도 올라갈 수 있었어요.');
  await p1.screenshot({ path: `${shotDir}/34-post-write.png` });
  await p1.click('#form-post button[type=submit]');
  await p1.waitForSelector('#board-root .item-list');
  check('등록하면 게시판 첫 화면, 방금 쓴 글이 맨 위', (await p1.textContent('#board-root .item-list li:first-child')).includes('휠체어 경사로 후기'));

  await openTab(p2, 'board');
  await p2.waitForSelector('#board-root .item-list');
  check('다른 사용자도 그 글을 봄', (await p2.textContent('#board-root')).includes('휠체어 경사로 후기'));
  await p2.click('#board-root .item-btn');
  await p2.waitForSelector('#pd-title');
  check('상세: 제목·작성자·시간·내용·좋아요·댓글 입력칸', (await p2.textContent('#pd-title')) === '휠체어 경사로 후기' && (await p2.textContent('#pd-author')) === '제보왕'
    && (await p2.textContent('#pd-time')).length > 8 && (await p2.textContent('#pd-body')).includes('완만해서') && await p2.isVisible('#btn-like') && await p2.isVisible('#cm-body'));
  check('남의 글에는 삭제 버튼이 없음', !(await p2.isVisible('#btn-delete')));
  check('왼쪽 아래 뒤로가기', await p2.isVisible('#board-root .bottom-bar [data-act=back]'));
  await p2.click('#btn-like');
  await p2.waitForFunction(() => document.querySelector('#pd-likes').textContent === '1');
  check('좋아요를 누르면 1', true);
  // 작성자 화면에서도 (5초 이내 자동 반영)
  await p1.click('#board-root .item-btn');
  await p1.waitForSelector('#pd-title');
  check('작성자 화면에도 좋아요 1이 보임', (await p1.textContent('#pd-likes')) === '1');
  check('작성자에게는 삭제 버튼이 보임', await p1.isVisible('#btn-delete'));
  await p2.click('#btn-like');
  await p2.waitForFunction(() => document.querySelector('#pd-likes').textContent === '0');
  check('다시 누르면 취소(0)', true);
  await p2.click('#btn-like');
  await p2.waitForFunction(() => document.querySelector('#pd-likes').textContent === '1');
  await p2.fill('#cm-body', '정보 고마워요!');
  await p2.click('#form-comment button[type=submit]');
  await p2.waitForSelector('#pd-comments .comment');
  check('댓글 등록 → 바로 목록에 보임', (await p2.textContent('#pd-comments')).includes('정보 고마워요!'));
  const seen = await p1.waitForFunction(() => document.querySelector('#pd-comments')?.textContent.includes('정보 고마워요!'), null, { timeout: 12000 }).then(() => true, () => false);
  check('다른 사용자 화면에 댓글이 자동으로 나타남(5초 갱신)', seen);
  await p1.screenshot({ path: `${shotDir}/35-post-detail.png` });

  // 검색
  await p2.click('#board-root [data-act=back]');
  await p2.waitForSelector('#board-root .item-list');
  await p2.fill('#bd-q', '경사로');
  await p2.click('.search-btn');
  await p2.waitForSelector('#board-root .lead');
  check('검색(제목)', (await p2.textContent('#board-root .item-list')).includes('휠체어 경사로 후기'));
  await p2.fill('#bd-q', '혼자서도');
  await p2.press('#bd-q', 'Enter');
  await p2.waitForFunction(() => document.querySelector('#board-root .lead')?.textContent.includes('혼자서도'));
  check('검색(내용, Enter)', (await p2.textContent('#board-root .lead')).includes('1건'));
  await p2.fill('#bd-q', '없는말qqzz');
  await p2.press('#bd-q', 'Enter');
  await p2.waitForSelector('#board-root .empty');
  check('검색 결과가 없으면 안내', (await p2.textContent('#board-root .empty')).includes('검색 결과가 없어요'));
  await p2.click('[data-act=clear]');
  await p2.waitForSelector('#board-root .item-list');

  // 삭제: 남의 글은 서버가 막음
  const del403 = await p2.evaluate(async () => {
    const id = document.querySelector('[data-post]').dataset.post;
    return (await fetch(`/api/posts/${id}`, { method: 'DELETE' })).status;
  });
  check('남의 글을 주소로 직접 지우려 해도 403', del403 === 403);
  p1.once('dialog', (d) => d.accept());
  await p1.click('#btn-delete');
  await p1.waitForSelector('#board-root .item-list, #board-root .empty');
  check('작성자가 지우면 목록에서 사라짐', !(await p1.textContent('#board-root')).includes('휠체어 경사로 후기'));

  const all = [...u1.errors, ...u2.errors, ...ad.errors];
  check('브라우저 콘솔/네트워크 오류 없음(의도한 403 제외)', all.filter((e) => !/ 403 \/api\/(admin|posts)/.test(e)).length === 0, all.slice(0, 6).join(' | '));

  // 모바일 폭
  const m = await browser.newContext({ viewport: { width: 390, height: 800 }, locale: 'ko-KR' });
  const mp = await m.newPage();
  await m.request.post(BASE + '/api/login', { data: { username: 'bd_1', password: 'abcd1234' } });
  await mp.goto(BASE); await mp.waitForSelector('#view-main:not([hidden])');
  await openTab(mp, 'board');
  const overflow = await mp.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
  check('모바일 390px 가로 스크롤 없음(게시판)', !overflow);
  await mp.screenshot({ path: `${shotDir}/36-board-mobile.png` });

  await browser.close();
  const bad = results.filter((x) => !x).length;
  console.log(`\n${results.length - bad}/${results.length} 통과`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error('E2E 실패:', e); process.exit(2); });
