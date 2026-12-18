/* 모두로(MODURO) — 동행 버킷리스트.
   게시판 탭 안의 '동행 버킷리스트' 하위 메뉴: 전체 버킷리스트 / 나의 버킷리스트 / 대학생활 도감.
   모든 데이터는 서버(/api/bucket/...)에 저장되고, 정원·권한 검사도 서버가 한다. 사용자 글은 항상 esc()로 이스케이프한다.
   아이콘은 인라인 SVG(24×24, 선 2px)이고 이모지는 쓰지 않는다. */
(() => {
  'use strict';
  const M = window.Moduro;
  const root = document.getElementById('bucket-root');
  const subPosts = document.getElementById('sub-posts');
  const subBucket = document.getElementById('sub-bucket');
  const boardRoot = document.getElementById('board-root');
  if (!M || !root || !subPosts || !subBucket || !boardRoot) return;

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const toast = (m, k) => (M.toast ? M.toast(m, k) : undefined);
  const call = async (method, url, body) => {
    try { return await M.api(method, url, body); } catch (e) { if (e.status === 401) M.sessionExpired(); throw e; }
  };

  /* ------------------------------------------------------------ 아이콘 */
  const P = {
    utensils: ['M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2', 'M7 2v20', 'M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7'],
    palette: ['M12 22a1 1 0 0 1 0-20 10 9 0 0 1 10 9 5 5 0 0 1-5 5h-2.25a1.75 1.75 0 0 0-1.4 2.8l.3.4a1.75 1.75 0 0 1-1.4 2.8z',
      { c: [13.5, 6.5, 0.6] }, { c: [17.5, 10.5, 0.6] }, { c: [6.5, 12.5, 0.6] }, { c: [8.5, 7.5, 0.6] }],
    cap: ['M21.42 10.922a1 1 0 0 0-.019-1.838L12.83 5.18a2 2 0 0 0-1.66 0L2.6 9.08a1 1 0 0 0 0 1.832l8.57 3.908a2 2 0 0 0 1.66 0z', 'M22 10v6', 'M6 12.5V16a6 3 0 0 0 12 0v-3.5'],
    book: ['M12 7v14', 'M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z'],
    mountain: ['m8 3 4 8 5-5 5 15H2L8 3z'],
    handheart: ['M11 14h2a2 2 0 1 0 0-4h-3c-.6 0-1.1.2-1.4.6L3 16', 'm7 20 1.6-1.4c.3-.4.8-.6 1.4-.6h4c1.1 0 2.1-.4 2.8-1.2l4.6-4.4a2 2 0 0 0-2.75-2.91l-4.2 3.9', 'm2 15 6 6',
      'M19.5 8.5c.7-.7 1.5-1.6 1.5-2.7A2.73 2.73 0 0 0 16 4a2.78 2.78 0 0 0-5 1.8c0 1.2.8 2 1.5 2.8L16 12Z'],
    sparkles: ['M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z',
      'M20 3v4', 'M22 5h-4', 'M4 17v2', 'M5 18H3'],
    ticket: ['M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z', 'M13 5v2', 'M13 17v2', 'M13 11v2'],
    trophy: ['M6 9H4.5a2.5 2.5 0 0 1 0-5H6', 'M18 9h1.5a2.5 2.5 0 0 0 0-5H18', 'M4 22h16', 'M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22',
      'M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22', 'M18 2H6v7a6 6 0 0 0 12 0V2Z'],
    camera: ['M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z', { c: [12, 13, 3] }],
    party: ['M5.8 11.3 2 22l10.7-3.79', 'M4 3h.01', 'M22 8h.01', 'M15 2h.01', 'M22 20h.01',
      'm22 2-2.24.75a2.9 2.9 0 0 0-1.96 3.12c.1.86-.57 1.63-1.45 1.63h-.38c-.86 0-1.6.6-1.76 1.44L14 10',
      'm22 13-.82-.33c-.86-.34-1.82.2-1.98 1.11-.11.7-.72 1.22-1.43 1.22H17', 'm11 2 .33.82c.34.86-.2 1.82-1.11 1.98C9.52 4.9 9 5.52 9 6.23V7',
      'M11 13c1.93 1.93 2.83 4.17 2 5-.83.83-3.07-.07-5-2-1.93-1.93-2.83-4.17-2-5 .83-.83 3.07.07 5 2Z'],
    calendar: ['M8 2v4', 'M16 2v4', { r: [3, 4, 18, 18, 2] }, 'M3 10h18', 'M8 14h.01', 'M12 14h.01', 'M16 14h.01', 'M8 18h.01', 'M12 18h.01'],
    pin: ['M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0', { c: [12, 10, 3] }],
    users: ['M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2', { c: [9, 7, 4] }, 'M22 21v-2a4 4 0 0 0-3-3.87', 'M16 3.13a4 4 0 0 1 0 7.75'],
    flag: ['M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z', 'M4 22v-7'],
    check: ['M20 6 9 17l-5-5'],
    plus: ['M5 12h14', 'M12 5v14'],
    minus: ['M5 12h14'],
    x: ['M18 6 6 18', 'm6 6 12 12'],
    grid: [{ r: [3, 3, 7, 7, 1] }, { r: [14, 3, 7, 7, 1] }, { r: [3, 14, 7, 7, 1] }, { r: [14, 14, 7, 7, 1] }],
    heart: ['M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z'],
  };
  function ico(name, size = 24, cls = '') {
    const parts = (P[name] || P.sparkles).map((p) => {
      if (typeof p === 'string') return `<path d="${p}"/>`;
      if (p.c) return `<circle cx="${p.c[0]}" cy="${p.c[1]}" r="${p.c[2]}"/>`;
      return `<rect x="${p.r[0]}" y="${p.r[1]}" width="${p.r[2]}" height="${p.r[3]}" rx="${p.r[4]}"/>`;
    }).join('');
    return `<svg class="bk-ico ${cls}" viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${parts}</svg>`;
  }

  /* ------------------------------------------------------------ 카테고리 · 스탬프 · 추천 */
  const CATS = [
    { name: '일상·식사', icon: 'utensils', bg: '#FFF3E4', fg: '#B85C12', stamp: '첫 식탁' },
    { name: '문화·예술', icon: 'palette', bg: '#F3ECFF', fg: '#8051C6', stamp: '새로운 시선' },
    { name: '캠퍼스', icon: 'cap', bg: '#EAF2FF', fg: '#3268C5', stamp: '캠퍼스의 추억' },
    { name: '학업·성장', icon: 'book', bg: '#FFF6D9', fg: '#996500', stamp: '함께하는 성장' },
    { name: '여행·나들이', icon: 'mountain', bg: '#E5F7EC', fg: '#237B51', stamp: '새로운 발걸음' },
    { name: '봉사·교류', icon: 'handheart', bg: '#FFEAF0', fg: '#B84670', stamp: '따뜻한 연결' },
    { name: '기타', icon: 'sparkles', bg: '#E1F6F3', fg: '#16766B', stamp: '특별한 하루' },
  ];
  const CAT = Object.fromEntries(CATS.map((c) => [c.name, c]));
  const catOf = (n) => CAT[n] || CAT['기타'];
  const catStyle = (c) => `--bg:${c.bg};--fg:${c.fg}`;
  const catBadge = (c, size = 40) => `<span class="bk-badge" style="${catStyle(c)}">${ico(c.icon, Math.round(size * 0.55))}</span>`;

  const TEMPLATES = [
    { title: '새로운 친구와 학식 먹기', category: '일상·식사', icon: 'utensils' },
    { title: '남산에서 함께 야경 보기', category: '여행·나들이', icon: 'mountain' },
    { title: '학교 축제 함께 즐기기', category: '캠퍼스', icon: 'party' },
    { title: '함께 영화 보러 가기', category: '문화·예술', icon: 'ticket' },
    { title: '공모전에 함께 도전하기', category: '학업·성장', icon: 'trophy' },
    { title: '캠퍼스 사진 산책하기', category: '여행·나들이', icon: 'camera' },
    { title: '함께 봉사활동 참여하기', category: '봉사·교류', icon: 'handheart' },
  ];
  const TAGS = ['계단 없는 이동 경로', '엘리베이터 이용', '휠체어 접근', '천천히 이동하기', '중간 휴식', '문자 중심 의사소통', '이동 동행 지원'];
  const STATUS = { open: '모집 중', full: '모집 완료', done: '활동 종료', cancelled: '활동 취소' };
  const STATUS_ICON = { open: 'users', full: 'check', done: 'flag', cancelled: 'x' };

  /* ------------------------------------------------------------ 보기 도우미 */
  const whenText = (sec) => new Date(sec * 1000).toLocaleString('ko-KR', { month: 'long', day: 'numeric', weekday: 'short', hour: 'numeric', minute: '2-digit' });
  const dateOnly = (sec) => new Date(sec * 1000).toLocaleDateString('ko-KR', { year: 'numeric', month: 'long', day: 'numeric' });
  const statusChip = (it) => {
    const label = (it.status === 'open' && it.started) ? '일정 지남' : STATUS[it.status];
    return `<span class="bk-status bk-st-${it.status}">${ico(STATUS_ICON[it.status], 14)}${esc(label)}</span>`;
  };
  const tagsHtml = (tags, max) => {
    const shown = max ? tags.slice(0, max) : tags;
    const more = max && tags.length > max ? `<span class="bk-tag bk-tag-more" title="${esc(tags.slice(max).join(', '))}">+${tags.length - max}</span>` : '';
    return tags.length ? `<div class="bk-tags">${shown.map((t) => `<span class="bk-tag">${esc(t)}</span>`).join('')}${more}</div>` : '';
  };
  const progress = (it) => {
    const pct = Math.round((it.accepted_n / it.capacity) * 100);
    return `<div class="bk-progress"><div class="bk-progress-row"><span>${ico('users', 16)} 함께할 친구 ${it.accepted_n}/${it.capacity}명</span><span>모집 진행률 ${pct}%</span></div>
      <div class="bk-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}" aria-label="모집 진행률"><span style="width:${pct}%"></span></div></div>`;
  };

  // 사용자별 버튼 (한 곳에서 정해서 카드·상세·나의 목록이 같은 규칙을 쓴다)
  function action(it) {
    const id = it.id;
    if (it.mine) {
      if (it.status === 'cancelled') return { label: '취소된 활동', disabled: true };
      if (it.status === 'done') return { label: it.my_completed ? '달성 완료' : '활동 종료', disabled: true, done: true };
      return { label: '모집 관리', act: 'open', id, primary: true };
    }
    if (it.status === 'cancelled') return { label: '취소된 활동', disabled: true };
    if (it.my_state === 'accepted') {                                  // 정원이 찼어도 확정된 사람에게는 '참여 확정'이 먼저
      if (it.status === 'done') return it.can_confirm ? { label: '활동 완료 확인', act: 'confirm', id, primary: true } : { label: '달성 완료', disabled: true, done: true };
      return { label: '참여 확정', act: 'open', id, ok: true };
    }
    if (it.my_state === 'pending') return it.status === 'done' ? { label: '마감됨', disabled: true } : { label: '승인 대기 중', act: 'open', id, wait: true };
    if (it.my_state === 'rejected') return { label: '신청 미승인', disabled: true };
    if (it.status === 'done') return { label: '활동 종료', disabled: true };
    if (it.status === 'full') return { label: '모집 완료', disabled: true };
    if (it.started) return { label: '신청 마감', disabled: true };
    return { label: '함께하기', act: 'apply', id, primary: true };
  }
  const actionBtn = (a) => `<button type="button" class="btn ${a.primary ? 'btn-primary' : 'btn-secondary'} bk-act${a.ok ? ' bk-act-ok' : ''}${a.wait ? ' bk-act-wait' : ''}${a.done ? ' bk-act-done' : ''}"
    ${a.disabled ? 'disabled' : `data-bk="${a.act}" data-id="${a.id}"`}>${a.ok || a.done ? ico('check', 18) : a.wait ? ico('calendar', 18) : ''}${esc(a.label)}</button>`;

  /* ------------------------------------------------------------ 상태 */
  const S = { mode: 'all', cat: '', data: {}, json: {}, loading: false, timer: null, user: null, busy: false };
  const dlg = document.createElement('dialog');
  dlg.id = 'dlg-bk'; dlg.className = 'bk-dialog'; dlg.setAttribute('aria-labelledby', 'bk-dlg-title');
  dlg.innerHTML = '<div id="bk-dlg-body"></div>';
  document.body.appendChild(dlg);
  const dbody = $('#bk-dlg-body', dlg);
  let opener = null;
  const openDlg = (html, focusSel) => {
    dbody.innerHTML = html;
    if (!dlg.open) { opener = document.activeElement; dlg.showModal(); }
    const f = focusSel ? $(focusSel, dlg) : $('[data-focus]', dlg);
    if (f) f.focus();
  };
  const closeDlg = () => { if (dlg.open) dlg.close(); };
  dlg.addEventListener('close', () => { if (opener && document.contains(opener)) opener.focus(); opener = null; });
  const dlgHead = (title) => `<div class="bk-dlg-head"><h2 id="bk-dlg-title">${title}</h2>
    <button type="button" class="btn-icon" data-bk="close" aria-label="닫기">${ico('x', 20)}</button></div>`;

  /* ------------------------------------------------------------ 하위 메뉴 (게시글 ↔ 동행 버킷리스트) */
  function showSub(which, focus) {
    const bucket = which === 'bucket';
    subPosts.setAttribute('aria-selected', String(!bucket)); subPosts.tabIndex = bucket ? -1 : 0;
    subBucket.setAttribute('aria-selected', String(bucket)); subBucket.tabIndex = bucket ? 0 : -1;
    boardRoot.hidden = bucket; root.hidden = !bucket;
    clearInterval(S.timer); S.timer = null;
    if (bucket) {
      render(); load(false);
      S.timer = setInterval(() => { if (!document.hidden && !dlg.open && !S.busy && !root.hidden) load(true); }, 15000);
    }
    if (focus) (bucket ? subBucket : subPosts).focus();
  }
  subPosts.addEventListener('click', () => showSub('posts'));
  subBucket.addEventListener('click', () => showSub('bucket'));
  [subPosts, subBucket].forEach((b) => b.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { e.preventDefault(); showSub(b === subPosts ? 'bucket' : 'posts', true); }
  }));
  document.addEventListener('moduro:board-category', () => showSub('posts'));     // 지도 배너의 '공지사항'은 게시글 쪽
  document.addEventListener('moduro:logout', () => {
    closeDlg(); showSub('posts'); S.data = {}; S.json = {}; S.mode = 'all'; S.cat = '';
  });

  /* ------------------------------------------------------------ 불러오기 / 그리기 */
  const URLS = { all: () => `/api/bucket/items${S.cat ? `?category=${encodeURIComponent(S.cat)}` : ''}`, mine: () => '/api/bucket/mine', book: () => '/api/bucket/book' };

  async function load(silent) {
    const mode = S.mode, cat = S.cat, key = mode + '|' + cat;
    try {
      const data = await call('GET', URLS[mode]());
      const json = JSON.stringify(data);
      if (S.mode !== mode || S.cat !== cat) return;           // 그 사이 메뉴·카테고리를 바꿨다면 늦게 온 응답은 버린다
      if (silent && S.json[key] === json) return;
      S.json[key] = json; S.data[mode] = data;
      render();
    } catch (e) {
      if (!silent) { S.data[mode] = S.data[mode] || null; render(e.error || '불러오지 못했어요. 잠시 뒤 다시 시도해 주세요.'); }
    }
  }

  function setMode(mode, cat) {
    S.mode = mode;
    if (cat !== undefined) S.cat = cat;
    S.json = {};
    render();
    load(false);
  }

  function render(error) {
    const tabs = [['all', '전체 버킷리스트'], ['mine', '나의 버킷리스트'], ['book', '대학생활 도감']];
    const keep = document.activeElement && root.contains(document.activeElement) ? document.activeElement.dataset.bkTab : null;
    root.innerHTML = `
      <div class="bk-tabs" role="tablist" aria-label="동행 버킷리스트 메뉴">
        ${tabs.map(([k, t]) => `<button type="button" role="tab" class="bk-tab" id="bk-tab-${k}" data-bk-tab="${k}" aria-selected="${S.mode === k}" tabindex="${S.mode === k ? 0 : -1}" aria-controls="bk-panel">${t}</button>`).join('')}
      </div>
      <div id="bk-panel" role="tabpanel" aria-labelledby="bk-tab-${S.mode}" tabindex="-1">
        ${error ? `<p class="form-error" role="alert">${esc(error)}</p>` : ''}
        ${S.mode === 'all' ? viewAll() : S.mode === 'mine' ? viewMine() : viewBook()}
      </div>`;
    if (keep) { const b = $(`[data-bk-tab="${keep}"]`, root); if (b) b.focus(); }
  }

  /* ---- ① 전체 */
  function viewAll() {
    const items = S.data.all ? S.data.all.items : null;
    const hero = `
      <section class="bk-hero" aria-labelledby="bk-hero-title">
        <div class="bk-hero-text">
          <h2 id="bk-hero-title">함께하면 가능한 일들</h2>
          <p>혼자서는 망설였던 경험,<br>이제 함께 시작해 보세요.</p>
          <button type="button" class="btn btn-primary bk-make" data-bk="make">${ico('plus', 20)} 버킷리스트 만들기</button>
        </div>
        <div class="bk-hero-art" aria-hidden="true">
          <span style="--bg:#EAF2FF;--fg:#3268C5">${ico('mountain', 30)}</span><span style="--bg:#FFEAF0;--fg:#B84670">${ico('handheart', 30)}</span>
          <span style="--bg:#FFF6D9;--fg:#996500">${ico('flag', 30)}</span><span style="--bg:#F3ECFF;--fg:#8051C6">${ico('camera', 30)}</span>
        </div>
      </section>`;
    const recs = `
      <section class="bk-section" aria-labelledby="bk-rec-title">
        <h3 id="bk-rec-title">이런 경험은 어때요?</h3>
        <ul class="bk-rec" aria-label="추천 버킷리스트 (눌러서 만들기)">${TEMPLATES.map((t, i) => {
    const c = catOf(t.category);
    return `<li><button type="button" class="bk-rec-card" data-bk="template" data-i="${i}" style="${catStyle(c)}">
            <span class="bk-badge">${ico(t.icon, 22)}</span><span class="bk-rec-title">${esc(t.title)}</span><span class="bk-rec-cat">추천 · ${esc(t.category)}</span></button></li>`;
  }).join('')}</ul>
      </section>`;
    const filter = `
      <div class="bk-filter" role="group" aria-label="활동 카테고리">
        <button type="button" class="chip" data-bk="cat" data-cat="" aria-pressed="${S.cat === ''}">${ico('grid', 18)} 전체</button>
        ${CATS.map((c) => `<button type="button" class="chip bk-chip" style="${catStyle(c)}" data-bk="cat" data-cat="${esc(c.name)}" aria-pressed="${S.cat === c.name}">${ico(c.icon, 18)} ${esc(c.name)}</button>`).join('')}
      </div>`;
    let list;
    if (items === null && !S.data.all) list = '<p class="empty" role="status">불러오는 중이에요…</p>';
    else if (!items || !items.length) {
      list = `<div class="bk-empty">${ico('flag', 40)}<p class="bk-empty-t">아직 모집 중인 버킷리스트가 없어요.</p><p>첫 번째 경험을 제안해 보세요!</p>
        <button type="button" class="btn btn-primary" data-bk="make">버킷리스트 만들기</button></div>`;
    } else list = `<ul class="bk-grid" aria-label="모집 중인 버킷리스트">${items.map((it) => `<li>${card(it)}</li>`).join('')}</ul>`;
    return hero + recs + `<section class="bk-section" aria-labelledby="bk-list-title"><h3 id="bk-list-title">모집 중인 버킷리스트</h3>${filter}${list}</section>`;
  }

  function card(it) {
    const c = catOf(it.category);
    return `<article class="bk-card" style="${catStyle(c)}">
      <button type="button" class="bk-card-main" data-bk="detail" data-id="${it.id}" aria-label="${esc(it.title)} 자세히 보기">
        <span class="bk-card-top">${catBadge(c)}<span class="bk-cat-name">${esc(c.name)}</span>${statusChip(it)}</span>
        <strong class="bk-title">${esc(it.title)}</strong>
        <span class="bk-desc">${esc(it.description)}</span>
        <span class="bk-meta">${ico('calendar', 16)}<span><span class="bk-k">날짜</span> ${esc(whenText(it.start_at))}</span></span>
        <span class="bk-meta">${ico('pin', 16)}<span><span class="bk-k">장소</span> ${esc(it.place)}</span></span>
        ${tagsHtml(it.tags, 2)}
        <span class="bk-author">${esc(it.author.nickname)}</span>
      </button>
      <div class="bk-card-foot">${progress(it)}${actionBtn(action(it))}</div>
    </article>`;
  }

  /* ---- ② 나의 */
  function viewMine() {
    const d = S.data.mine;
    if (!d) return '<p class="empty" role="status">불러오는 중이에요…</p>';
    const created = d.created.length ? `<ul class="bk-rows">${d.created.map((it) => row(it, true)).join('')}</ul>`
      : `<div class="bk-empty bk-empty-s">${ico('flag', 32)}<p class="bk-empty-t">아직 만든 버킷리스트가 없어요.</p>
         <button type="button" class="btn btn-primary" data-bk="make">버킷리스트 만들기</button></div>`;
    const applied = d.applied.length ? `<ul class="bk-rows">${d.applied.map((it) => row(it, false)).join('')}</ul>`
      : `<div class="bk-empty bk-empty-s">${ico('users', 32)}<p class="bk-empty-t">아직 함께할 경험을 찾지 못했어요.</p>
         <button type="button" class="btn btn-secondary" data-bk="browse">버킷리스트 둘러보기</button></div>`;
    return `<section class="bk-section" aria-labelledby="bk-mc"><h3 id="bk-mc">내가 만든 버킷리스트</h3>${created}</section>
      <section class="bk-section" aria-labelledby="bk-ma"><h3 id="bk-ma">내가 신청한 버킷리스트</h3>${applied}</section>`;
  }

  function row(it, owner) {
    const c = catOf(it.category);
    const stateLabel = owner ? STATUS[it.status] : ({ pending: '승인 대기', accepted: '참여 확정', rejected: '신청 미승인' }[it.my_state] || '');
    const badge = owner && it.pending_n ? `<span class="bk-new" aria-label="대기 중인 신청 ${it.pending_n}건">신청 ${it.pending_n}건</span>` : '';
    const extra = !owner && it.can_confirm ? actionBtn({ label: '활동 완료 확인', act: 'confirm', id: it.id, primary: true }) : '';
    return `<li class="bk-row" style="${catStyle(c)}">
      <button type="button" class="bk-row-main" data-bk="detail" data-id="${it.id}" aria-label="${esc(it.title)} 자세히 보기">
        ${catBadge(c, 44)}
        <span class="bk-row-text"><strong>${esc(it.title)}</strong>
          <span class="bk-row-sub">${esc(whenText(it.start_at))} · ${esc(it.place)}</span>
          <span class="bk-row-sub">${esc(c.name)} · 함께할 친구 ${it.accepted_n}/${it.capacity}명</span></span>
        <span class="bk-row-state"><span class="bk-state bk-state-${owner ? it.status : it.my_state}">${esc(stateLabel)}</span>${badge}</span>
      </button>${extra}
    </li>`;
  }

  /* ---- ③ 도감 */
  function stampSvg(c, earned, size) {
    return `<span class="bk-stamp-disc ${earned ? 'is-on' : ''}" style="${earned ? catStyle(c) : ''}">${ico(c.icon, size)}${earned ? `<span class="bk-stamp-check">${ico('check', 14)}</span>` : ''}</span>`;
  }
  function viewBook() {
    const d = S.data.book;
    if (!d) return '<p class="empty" role="status">불러오는 중이에요…</p>';
    const st = d.stats, pct = Math.round((st.stamps / st.stamp_total) * 100);
    const empty = !st.achieved;
    return `
      <section class="bk-book-head" aria-labelledby="bk-book-title">
        <h2 id="bk-book-title">나의 대학생활 도감</h2>
        <p>함께한 순간들이 나의 대학생활을 채워갑니다.</p>
        <dl class="bk-stats">
          <div><dt>달성한 버킷리스트</dt><dd>${st.achieved}<small>개</small></dd></div>
          <div><dt>함께한 친구</dt><dd>${st.friends}<small>명</small></dd></div>
          <div><dt>획득한 경험 스탬프</dt><dd>${st.stamps}<small>개</small></dd></div>
        </dl>
        <div class="bk-progress"><div class="bk-progress-row"><span>나의 경험 컬렉션 ${st.stamps}/${st.stamp_total}</span><span>진행률 ${pct}%</span></div>
          <div class="bk-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}" aria-label="경험 컬렉션 진행률"><span style="width:${pct}%"></span></div></div>
      </section>
      ${empty ? `<div class="bk-empty bk-empty-s">${ico('sparkles', 36)}<p class="bk-empty-t">아직 비어 있는 나의 대학생활 도감</p><p>첫 번째 경험을 함께 시작해 볼까요?</p>
        <button type="button" class="btn btn-primary" data-bk="browse">새로운 경험 찾기</button></div>` : ''}
      <section class="bk-section" aria-labelledby="bk-st-title"><h3 id="bk-st-title">경험 스탬프</h3>
        <ul class="bk-stamps">${d.stamps.map((s) => {
    const c = catOf(s.category);
    return `<li><button type="button" class="bk-stamp ${s.earned ? 'is-on' : ''}" data-bk="stamp" data-cat="${esc(s.category)}"
            aria-label="${esc(s.name)}, ${esc(s.category)}, ${s.earned ? `획득 ${esc(dateOnly(s.first_at))}` : '아직 획득하지 못했어요. 누르면 이 분야의 모집 활동을 볼 수 있어요'}">
            ${stampSvg(c, s.earned, 44)}<strong>${esc(s.name)}</strong><span class="bk-stamp-cat">${esc(s.category)}</span>
            <span class="bk-stamp-date">${s.earned ? esc(dateOnly(s.first_at)) : '미획득'}</span></button></li>`;
  }).join('')}</ul>
      </section>
      ${d.records.length ? `<section class="bk-section" aria-labelledby="bk-rc-title"><h3 id="bk-rc-title">완료한 활동 기록</h3>
        <ul class="bk-rows">${d.records.map((r) => recordRow(r)).join('')}</ul></section>` : ''}`;
  }
  function recordRow(r) {
    const c = catOf(r.category);
    return `<li class="bk-row bk-record" style="${catStyle(c)}">${catBadge(c, 44)}
      <span class="bk-row-text"><strong>${esc(r.title)}</strong>
        <span class="bk-row-sub">${ico('calendar', 14)} ${esc(dateOnly(r.start_at))} · ${ico('pin', 14)} ${esc(r.place)}</span>
        <span class="bk-row-sub">${esc(c.name)} · 완료 확인 ${r.confirmed_n}명</span></span>
      <span class="bk-state bk-state-done">${ico('check', 14)} 달성 완료</span></li>`;
  }

  /* ------------------------------------------------------------ 대화상자: 상세 / 신청 확인 / 만들기 / 스탬프 */
  async function showDetail(id, back) {
    let it;
    try { it = (await call('GET', `/api/bucket/items/${id}`)).item; } catch (e) { toast(e.error || '불러오지 못했어요.', 'error'); return; }
    paintDetail(it);
  }

  function paintDetail(it, err) {
    const c = catOf(it.category), a = action(it);
    let manage = '';
    if (it.mine) {
      const apps = (it.applicants || []).map((p) => `<li class="bk-person"><img class="avatar avatar-sm" src="${M.avatarSrc(p.avatar)}" alt=""><span>${esc(p.nickname)}</span>
          <span class="bk-person-act"><button type="button" class="btn btn-primary" data-bk="accept" data-id="${it.id}" data-uid="${p.user_id}" aria-label="${esc(p.nickname)} 수락">수락</button>
          <button type="button" class="btn btn-secondary" data-bk="reject" data-id="${it.id}" data-uid="${p.user_id}" aria-label="${esc(p.nickname)} 거절">거절</button></span></li>`).join('');
      const parts = (it.participants || []).map((p) => `<li class="bk-person"><img class="avatar avatar-sm" src="${M.avatarSrc(p.avatar)}" alt=""><span>${esc(p.nickname)}</span>${p.completed ? `<span class="bk-state bk-state-done">${ico('check', 14)} 완료 확인</span>` : ''}</li>`).join('');
      const live = it.status === 'open' || it.status === 'full';
      manage = `<section class="bk-manage" aria-labelledby="bk-mg">
        <h3 id="bk-mg">모집 관리</h3>
        ${live || (it.applicants || []).length ? `<h4>참여 신청 ${it.pending_n}건</h4>${apps ? `<ul class="bk-people">${apps}</ul>` : '<p class="help">대기 중인 신청이 없어요.</p>'}` : ''}
        <h4>함께하는 친구</h4>${parts ? `<ul class="bk-people">${parts}</ul>` : '<p class="help">아직 확정된 친구가 없어요.</p>'}
        ${live ? `<div class="bk-manage-act">
          <button type="button" class="btn btn-primary" data-bk="complete" data-id="${it.id}" ${it.can_complete ? '' : 'disabled aria-describedby="bk-complete-help"'}>활동 완료 요청</button>
          <button type="button" class="btn btn-danger" data-bk="cancel" data-id="${it.id}">활동 취소</button></div>
          ${it.can_complete ? '' : `<p class="help" id="bk-complete-help">${it.started ? '참여가 확정된 친구가 한 명 이상 있어야' : '활동 시간이 지나고, 참여가 확정된 친구가 한 명 이상 있어야'} 완료 요청을 할 수 있어요.</p>`}` : ''}
      </section>`;
    }
    const mine = !it.mine && (it.can_withdraw ? `<button type="button" class="btn btn-danger" data-bk="withdraw" data-id="${it.id}">${it.my_state === 'pending' ? '신청 취소' : '참여 취소'}</button>` : '');
    openDlg(`${dlgHead('버킷리스트')}
      <div class="bk-detail" style="${catStyle(c)}">
        <p class="bk-detail-cat">${catBadge(c, 44)}<strong>${esc(c.name)}</strong>${statusChip(it)}</p>
        <h3 class="bk-detail-title">${esc(it.title)}</h3>
        <p class="pre bk-detail-desc">${esc(it.description)}</p>
        <ul class="bk-facts">
          <li>${ico('calendar', 18)}<span><span class="bk-k">날짜</span> ${esc(whenText(it.start_at))}</span></li>
          <li>${ico('pin', 18)}<span><span class="bk-k">장소</span> ${esc(it.place)}</span></li>
          <li>${ico('users', 18)}<span><span class="bk-k">작성자</span> ${esc(it.author.nickname)}</span></li>
        </ul>
        ${progress(it)}
        ${it.tags.length ? `<h4 class="bk-sub">함께 고려해 주세요</h4>${tagsHtml(it.tags)}<p class="help">필요한 배려 사항이에요. 장소의 접근성이 확인됐다는 뜻은 아니에요.</p>` : ''}
        ${err ? `<p class="form-error" role="alert">${esc(err)}</p>` : ''}
        ${manage}
        <div class="bk-detail-foot">${mine}${a.act === 'open' ? '' : actionBtn(a)}</div>
      </div>`, '.bk-dlg-head .btn-icon');
  }

  function viewApply(it) {
    const c = catOf(it.category);
    openDlg(`${dlgHead('참여 신청 확인')}
      <form class="bk-form" id="bk-apply-form" style="${catStyle(c)}">
        <p class="bk-detail-cat">${catBadge(c, 40)}<strong>${esc(it.title)}</strong></p>
        <ul class="bk-facts">
          <li>${ico('calendar', 18)}<span><span class="bk-k">날짜</span> ${esc(whenText(it.start_at))}</span></li>
          <li>${ico('pin', 18)}<span><span class="bk-k">장소</span> ${esc(it.place)}</span></li>
        </ul>
        ${it.tags.length ? `<h4 class="bk-sub">함께 고려해 주세요</h4>${tagsHtml(it.tags)}` : '<p class="help">작성자가 적은 배려 사항이 없어요.</p>'}
        <label class="consent"><input type="checkbox" id="bk-apply-ok" data-focus><span><strong>활동 일정과 함께 고려할 사항을 확인했어요.</strong></span></label>
        <p class="form-error" role="alert"></p>
        <div class="bk-form-foot"><button type="button" class="btn btn-secondary" data-bk="close">취소</button>
          <button type="submit" class="btn btn-primary" disabled id="bk-apply-go">신청하기</button></div>
      </form>`, '#bk-apply-ok');
    const ok = $('#bk-apply-ok'), go = $('#bk-apply-go');
    ok.addEventListener('change', () => { go.disabled = !ok.checked; });
    $('#bk-apply-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!ok.checked || S.busy) return;
      S.busy = true; go.disabled = true;
      try {
        await call('POST', `/api/bucket/items/${it.id}/apply`, {});
        closeDlg(); toast('참여를 신청했어요. 작성자가 수락하면 확정돼요.'); load(false);
      } catch (ex) { $('.form-error', dlg).textContent = ex.error || '신청하지 못했어요.'; go.disabled = !ok.checked; } finally { S.busy = false; }
    });
  }

  function twoDigits(n) { return String(n).padStart(2, '0'); }
  function localInput(d) { return `${d.getFullYear()}-${twoDigits(d.getMonth() + 1)}-${twoDigits(d.getDate())}T${twoDigits(d.getHours())}:${twoDigits(d.getMinutes())}`; }

  function viewMake(tpl) {
    const pre = tpl || {};
    const min = localInput(new Date(Date.now() + 60000));
    openDlg(`${dlgHead('나의 버킷리스트 만들기')}
      <form class="bk-form" id="bk-make-form" novalidate>
        <p class="lead">함께 이루고 싶은 경험을 소개해 주세요.</p>
        <div class="field"><label for="bk-title">활동 제목 <small>(필수, 최대 50자)</small></label>
          <input id="bk-title" name="title" maxlength="50" autocomplete="off" placeholder="예) 친구들과 함께 학교 축제 즐기기" value="${esc(pre.title || '')}" data-focus></div>
        <fieldset class="field bk-fieldset"><legend>활동 카테고리 <small>(필수)</small></legend>
          <div class="bk-cat-pick">${CATS.map((c) => `<label class="bk-cat-opt" style="${catStyle(c)}">
            <input type="radio" name="category" value="${esc(c.name)}" class="visually-hidden" ${pre.category === c.name ? 'checked' : ''}>
            <span class="bk-cat-face">${ico(c.icon, 20)}<span>${esc(c.name)}</span></span></label>`).join('')}</div></fieldset>
        <div class="field"><label for="bk-desc">활동 소개 <small>(필수, 최대 500자)</small></label>
          <textarea id="bk-desc" name="description" rows="4" maxlength="500" placeholder="활동 내용과 함께하고 싶은 이유를 적어 주세요."></textarea></div>
        <div class="bk-two">
          <div class="field"><label for="bk-when">활동 날짜와 시간 <small>(필수)</small></label>
            <input id="bk-when" name="when" type="datetime-local" min="${min}"></div>
          <div class="field"><label for="bk-cap-n">모집 인원 <small>(작성자 포함 2~10명)</small></label>
            <div class="bk-stepper"><button type="button" class="btn-icon" data-bk="cap-" aria-label="인원 줄이기">${ico('minus', 18)}</button>
              <output id="bk-cap-n" aria-live="polite">4</output><button type="button" class="btn-icon" data-bk="cap+" aria-label="인원 늘리기">${ico('plus', 18)}</button>명</div></div>
        </div>
        <div class="field"><label for="bk-place">만남 장소 <small>(필수)</small></label>
          <input id="bk-place" name="place" maxlength="100" autocomplete="off" placeholder="구체적인 만남 위치를 적어 주세요. 예) 동국대학교 정문 앞">
          </div>
        <fieldset class="field bk-fieldset"><legend>함께 고려해 주세요 <small>(선택)</small></legend>
          <div class="bk-tag-pick">${TAGS.map((t, i) => `<label class="bk-tag-opt"><input type="checkbox" name="tag" value="${esc(t)}" class="visually-hidden"><span>${ico('check', 14)}${esc(t)}</span></label>`).join('')}</div>
          <label class="bk-other" for="bk-other">기타 직접 입력</label>
          <input id="bk-other" name="other" maxlength="20" autocomplete="off" placeholder="예) 큰 글씨 안내가 필요해요">
          <p class="help">장애 유형을 공개하지 않고도 함께 활동할 때 필요한 조건을 전달할 수 있어요. 장애 유형, 진단명, 의료정보는 적지 마세요.</p></fieldset>
        <p class="bk-public">${ico('users', 16)} 입력한 내용은 모집 글에서 다른 사용자에게 공개돼요.</p>
        <p class="form-error" role="alert"></p>
        <div class="bk-form-foot"><button type="button" class="btn btn-secondary" data-bk="close">취소</button>
          <button type="submit" class="btn btn-primary" id="bk-make-go">버킷리스트 등록하기</button></div>
      </form>`);
    const form = $('#bk-make-form'), out = $('#bk-cap-n');
    let cap = 4;
    form.addEventListener('click', (e) => {
      const b = e.target.closest('[data-bk^="cap"]');
      if (!b) return;
      cap = Math.min(10, Math.max(2, cap + (b.dataset.bk === 'cap+' ? 1 : -1)));
      out.textContent = String(cap);
    });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (S.busy) return;                                    // 두 번 눌러도 한 번만 보낸다
      const err = $('.form-error', form), go = $('#bk-make-go');
      const fail = (m, el) => { err.textContent = m; if (el) el.focus(); };
      const title = form.title.value.trim(), desc = form.description.value.trim(), place = form.place.value.trim();
      const category = (form.querySelector('input[name=category]:checked') || {}).value;
      err.textContent = '';
      if (!title) return fail('활동 제목을 입력해 주세요.', form.title);
      if (!category) return fail('활동 카테고리를 골라 주세요.', form.querySelector('input[name=category]'));
      if (!desc) return fail('활동 소개를 입력해 주세요.', form.description);
      if (!form.when.value) return fail('활동 날짜와 시간을 골라 주세요.', form.when);
      const ts = Math.floor(new Date(form.when.value).getTime() / 1000);
      if (!(ts > Date.now() / 1000)) return fail('지난 날짜와 시간에는 만들 수 없어요.', form.when);
      if (!place) return fail('만남 장소를 입력해 주세요.', form.place);
      const tags = $$('input[name=tag]:checked', form).map((x) => x.value);
      if (form.other.value.trim()) tags.push(form.other.value.trim());
      S.busy = true; go.disabled = true;
      try {
        await call('POST', '/api/bucket/items', { title, category, description: desc, start_at: ts, place, capacity: cap, tags });
        closeDlg(); toast('버킷리스트를 등록했어요.');
        S.mode = 'all'; S.cat = ''; S.json = {}; render(); load(false);
      } catch (ex) { fail(ex.error || '등록하지 못했어요. 입력한 내용은 그대로 있어요. 다시 시도해 주세요.'); go.disabled = false; } finally { S.busy = false; }
    });
  }

  function viewStamp(stamp, then) {
    const c = catOf(stamp.category);
    openDlg(`<div class="bk-celebrate" role="alertdialog" aria-labelledby="bk-dlg-title" style="${catStyle(c)}">
      <div class="bk-celebrate-stamp"><span class="bk-stamp-disc is-on is-big">${ico(c.icon, 72)}<span class="bk-stamp-check">${ico('check', 18)}</span></span></div>
      <h2 id="bk-dlg-title">새로운 경험을 달성했어요!</h2>
      <p class="bk-celebrate-name">${esc(stamp.name)}</p>
      <p>함께한 소중한 순간이<br>대학생활 도감에 기록되었어요.</p>
      <div class="bk-form-foot"><button type="button" class="btn btn-primary" data-bk="to-book" data-focus>도감 확인하기</button>
        <button type="button" class="btn btn-secondary" data-bk="close">닫기</button></div></div>`);
    if (then) then();
  }

  function stampRecords(cat) {
    const d = S.data.book;
    const c = catOf(cat), s = d.stamps.find((x) => x.category === cat);
    const recs = d.records.filter((r) => r.category === cat);
    openDlg(`${dlgHead(esc(s.name))}
      <div class="bk-detail" style="${catStyle(c)}">
        <p class="bk-detail-cat">${stampSvg(c, true, 36)}<strong>${esc(c.name)}</strong><span class="bk-state bk-state-done">${ico('check', 14)} ${esc(dateOnly(s.first_at))} 첫 달성</span></p>
        <ul class="bk-rows">${recs.map((r) => recordRow(r)).join('')}</ul>
        <div class="bk-form-foot"><button type="button" class="btn btn-secondary" data-bk="close" data-focus>닫기</button></div></div>`);
  }

  /* ------------------------------------------------------------ 행동 처리 */
  async function mutate(url, okMsg, id, onDone) {
    if (S.busy) return;
    S.busy = true;
    try {
      const res = await call('POST', url, {});
      if (okMsg) toast(okMsg);
      if (res.new_stamp) viewStamp(res.new_stamp);
      else if (dlg.open && res.item) paintDetail(res.item);
      if (onDone) onDone(res);
      await load(false);
    } catch (ex) {
      toast(ex.error || '처리하지 못했어요.', 'error');
      if (dlg.open) { try { const it = (await call('GET', `/api/bucket/items/${id}`)).item; paintDetail(it, ex.error); } catch { /* 닫힘 */ } }
      load(false);
    } finally { S.busy = false; }
  }

  const ACTIONS = {
    close: () => closeDlg(),
    make: () => viewMake(),
    template: (b) => { const t = TEMPLATES[Number(b.dataset.i)]; if (t) viewMake(t); },
    cat: (b) => { S.cat = b.dataset.cat; S.json = {}; S.data.all = null; render(); const nb = $(`[data-bk=cat][data-cat="${CSS.escape(S.cat)}"]`, root); if (nb) nb.focus(); load(false); },
    browse: () => setMode('all', ''),
    detail: (b) => showDetail(b.dataset.id),
    apply: async (b) => {
      try { viewApply((await call('GET', `/api/bucket/items/${b.dataset.id}`)).item); } catch (e) { toast(e.error || '불러오지 못했어요.', 'error'); }
    },
    withdraw: (b) => mutate(`/api/bucket/items/${b.dataset.id}/withdraw`, '취소했어요.', b.dataset.id),
    accept: (b) => mutate(`/api/bucket/items/${b.dataset.id}/members/${b.dataset.uid}/accept`, '참여를 수락했어요.', b.dataset.id),
    reject: (b) => mutate(`/api/bucket/items/${b.dataset.id}/members/${b.dataset.uid}/reject`, '신청을 거절했어요.', b.dataset.id),
    cancel: (b) => { if (window.confirm('이 활동을 취소할까요? 취소하면 되돌릴 수 없어요.')) mutate(`/api/bucket/items/${b.dataset.id}/cancel`, '활동을 취소했어요.', b.dataset.id); },
    complete: (b) => mutate(`/api/bucket/items/${b.dataset.id}/complete`, '활동 완료를 기록했어요. 참여한 친구가 완료를 확인하면 도감에 기록돼요.', b.dataset.id),
    confirm: (b) => mutate(`/api/bucket/items/${b.dataset.id}/confirm`, '활동 완료를 확인했어요. 도감에 기록됐어요.', b.dataset.id),
    'to-book': () => { closeDlg(); setMode('book'); },
    stamp: (b) => {
      const s = (S.data.book && S.data.book.stamps || []).find((x) => x.category === b.dataset.cat);
      if (s && s.earned) stampRecords(s.category); else setMode('all', b.dataset.cat);
    },
    noop: () => {},
  };

  function onClick(e) {
    const tab = e.target.closest('[data-bk-tab]');
    if (tab && root.contains(tab)) { if (S.mode !== tab.dataset.bkTab) setMode(tab.dataset.bkTab); return; }
    const b = e.target.closest('[data-bk]');
    if (!b || b.disabled) return;
    const fn = ACTIONS[b.dataset.bk];
    if (fn) fn(b);
  }
  root.addEventListener('click', onClick);
  dlg.addEventListener('click', onClick);
  root.addEventListener('keydown', (e) => {
    const t = e.target.closest('[data-bk-tab]');
    if (!t || (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft')) return;
    e.preventDefault();
    const order = ['all', 'mine', 'book'], i = order.indexOf(t.dataset.bkTab);
    setMode(order[(i + (e.key === 'ArrowRight' ? 1 : 2)) % 3]);
    const nb = $(`[data-bk-tab="${S.mode}"]`, root); if (nb) nb.focus();
  });
  dlg.addEventListener('cancel', () => { /* ESC로 닫기: 기본 동작 그대로 */ });
})();
