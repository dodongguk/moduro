/* 모두로(MODURO) 3단계 — 시설 제보, 게시판, 관리자 화면.
   각 탭 안에서 목록 / 글쓰기 / 상세 화면을 갈아 끼우는 방식이다. 사용자 글은 항상 esc()로 이스케이프한다. */
(() => {
  'use strict';
  const M = window.Moduro;
  if (!M) return;

  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const CATEGORIES = ['계단 혹은 경사로', '승강기', '장애인 화장실', '통행 장애물', '기타'];
  const toast = (m, k) => (M.toast ? M.toast(m, k) : window.alert(m));

  function when(sec) {
    const d = new Date(sec * 1000);
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }
  async function call(method, url, body) {
    try {
      return await M.api(method, url, body);
    } catch (err) {
      if (err.status === 401) M.sessionExpired();
      throw err;
    }
  }
  // 화면을 바꾼 뒤 제목으로 포커스를 옮겨 스크린리더/키보드 사용자가 길을 잃지 않게 함
  function focusHeading(root) {
    const h = $('h2', root);
    if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
  }
  const busy = async (btn, fn) => {
    btn.disabled = true;
    try { return await fn(); } finally { btn.disabled = false; }
  };

  /* ============================================================ 시설 제보 */
  const rep = { root: $('#report-root'), list: [] };

  async function reportList(focus = true) {
    try { rep.list = (await call('GET', '/api/reports')).reports; } catch (e) { toast(e.error, 'error'); return; }
    const items = rep.list.map((r) => `
      <li><button type="button" class="item-btn" data-report="${r.id}">
        <span class="item-main"><strong>${esc(r.place)}</strong><span class="tag">${esc(r.category)}</span></span>
        <span class="item-sub">${when(r.created_at)}</span>
        <span class="status ${r.answer ? 'status-done' : 'status-wait'}">${r.answer ? '답변 완료' : '처리 대기'}</span>
      </button></li>`).join('');
    rep.root.innerHTML = `
      <h2>시설 제보</h2>
      <p class="lead">불편했던 시설을 알려 주세요. 관리자가 확인하고 답변해 드려요.</p>
      ${rep.list.length ? `<ul class="item-list" aria-label="내가 쓴 제보">${items}</ul>`
        : '<p class="empty">아직 쓴 제보가 없어요. 아래 글쓰기 버튼을 눌러 첫 제보를 남겨 보세요.</p>'}
      <div class="bottom-bar"><button type="button" class="btn btn-primary" data-act="write">글쓰기</button></div>`;
    if (focus) focusHeading(rep.root);
  }

  function reportWrite() {
    rep.root.innerHTML = `
      <h2>시설 제보 쓰기</h2>
      <form id="form-report" novalidate>
        <div class="field"><label for="rp-place">시설 또는 장소</label>
          <input id="rp-place" name="place" type="text" maxlength="60" autocomplete="off" placeholder="예: 중앙도서관 1층 승강기"></div>
        <div class="field"><label for="rp-category">불편 유형</label>
          <select id="rp-category" name="category">
            <option value="" selected disabled>유형을 선택해 주세요.</option>
            ${CATEGORIES.map((c) => `<option value="${esc(c)}">${esc(c)}</option>`).join('')}
          </select></div>
        <div class="field"><label for="rp-desc">상세 내용</label>
          <textarea id="rp-desc" name="description" rows="8" maxlength="2000" placeholder="어떤 점이 불편했는지 자세히 적어 주세요."></textarea></div>
        <p class="form-error" role="alert"></p>
        <div class="bottom-bar">
          <button type="button" class="btn btn-ghost" data-act="back">뒤로가기</button>
          <button type="submit" class="btn btn-primary">등록</button>
        </div>
      </form>`;
    focusHeading(rep.root);
  }

  function reportDetail(r) {
    rep.root.innerHTML = `
      <h2>제보 답변</h2>
      <dl class="detail">
        <div><dt>시설 또는 장소</dt><dd>${esc(r.place)}</dd></div>
        <div><dt>불편 유형</dt><dd>${esc(r.category)}</dd></div>
        <div><dt>제보 내용</dt><dd class="pre">${esc(r.description)}</dd></div>
        <div><dt>관리자 답변 <small>${r.answered_at ? when(r.answered_at) : ''}</small></dt><dd class="pre answer">${esc(r.answer)}</dd></div>
      </dl>
      <div class="bottom-bar"><button type="button" class="btn btn-ghost" data-act="back">뒤로가기</button></div>`;
    focusHeading(rep.root);
  }

  rep.root.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.act === 'write') return reportWrite();
    if (b.dataset.act === 'back') return reportList();
    if (b.dataset.report) {
      const r = rep.list.find((x) => x.id === Number(b.dataset.report));
      if (!r) return;
      if (r.answer) reportDetail(r);
      else toast('아직 처리되지 않은 항목입니다!');     // 목록 화면은 그대로 둔다
    }
  });
  rep.root.addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    const err = $('.form-error', f);
    err.textContent = '';
    const body = { place: f.place.value.trim(), category: f.category.value, description: f.description.value };
    const miss = !body.place ? ['시설 또는 장소를 입력해 주세요.', f.place]
      : !body.category ? ['불편 유형을 선택해 주세요.', f.category]
        : !body.description.trim() ? ['상세 내용을 입력해 주세요.', f.description] : null;
    if (miss) { err.textContent = miss[0]; miss[1].focus(); return; }
    await busy($('button[type=submit]', f), async () => {
      try {
        await call('POST', '/api/reports', body);
        await reportList();                  // 첫 화면으로 돌아가면 방금 쓴 제보가 맨 위
        toast('제보를 등록했어요. 관리자에게 전달됐어요.');
      } catch (ex) { err.textContent = ex.error; }
    });
  });

  /* ============================================================ 게시판 */
  const bd = { root: $('#board-root'), q: '', cat: '', openId: null, view: 'list', timer: null, count: -1, likes: -1, seq: 0 };
  const BOARD_CATS = ['공지사항', '자유게시판', '이벤트'];     // 게시판 1차 카테고리 (서버와 같은 순서)
  const ADMIN_ONLY = ['공지사항', '이벤트'];                   // 관리자만 쓸 수 있는 카테고리 (자유게시판은 누구나, 서버도 따로 확인)
  const isAdmin = () => !!(M.user && M.user.is_admin);
  const writableCats = () => BOARD_CATS.filter((c) => isAdmin() || !ADMIN_ONLY.includes(c));

  function stopTimer() { clearInterval(bd.timer); bd.timer = null; }

  async function boardList(focus = true) {
    bd.view = 'list'; bd.openId = null;
    stopTimer();
    const seq = ++bd.seq;                  // 늦게 도착한 옛 응답이 새 화면을 덮어쓰지 않게 함
    let posts;
    try { posts = (await call('GET', `/api/posts?q=${encodeURIComponent(bd.q)}&category=${encodeURIComponent(bd.cat)}`)).posts; } catch (e) { toast(e.error, 'error'); return; }
    if (seq !== bd.seq || bd.view !== 'list') return;
    const items = posts.map((p) => `
      <li><button type="button" class="item-btn" data-post="${p.id}">
        <span class="item-main"><span class="tag${p.category === '공지사항' ? ' tag-notice' : ''}">${esc(p.category)}</span> <strong>${esc(p.title)}</strong></span>
        <span class="item-preview">${esc(p.body)}</span>
        <span class="item-sub">${esc(p.author.nickname)} · ${when(p.created_at)} · ♥ ${p.like_count} · 💬 ${p.comment_count}</span>
      </button></li>`).join('');
    bd.root.innerHTML = `
      <div class="board-head">
        <h2>게시판</h2>
        <form class="search" role="search" id="form-search">
          <label class="visually-hidden" for="bd-q">게시글 검색</label>
          <input id="bd-q" type="search" maxlength="50" placeholder="검색" value="${esc(bd.q)}" autocomplete="off">
          <button type="submit" class="btn-icon search-btn" aria-label="검색">🔍</button>
        </form>
      </div>
      <div class="cat-bar" role="group" aria-label="게시판 카테고리">
        ${['', ...BOARD_CATS].map((c) => `<button type="button" class="chip" data-cat="${esc(c)}" aria-pressed="${bd.cat === c}">${c || '전체'}</button>`).join('')}
      </div>
      ${bd.q ? `<p class="lead">"${esc(bd.q)}" 검색 결과 ${posts.length}건 <button type="button" class="link-btn" data-act="clear">전체 보기</button></p>` : ''}
      ${posts.length ? `<ul class="item-list" aria-label="${esc(bd.cat || '전체')} 게시글 목록">${items}</ul>`
        : `<p class="empty">${bd.q ? '검색 결과가 없어요.'
          : bd.cat && ADMIN_ONLY.includes(bd.cat) ? `아직 ${esc(bd.cat)}이(가) 없어요.` : '아직 글이 없어요. 첫 글을 써 보세요.'}</p>`}
      <div class="bottom-bar"><button type="button" class="btn btn-primary" data-act="write">글쓰기</button></div>`;
    if (focus) focusHeading(bd.root);
    bd.timer = setInterval(refreshList, 10000);
  }

  // 목록을 보고 있는 동안 다른 사람의 새 글도 보이게 (검색창에 입력 중이면 건드리지 않음)
  async function refreshList() {
    if (bd.view !== 'list' || document.hidden || bd.root.contains(document.activeElement) && document.activeElement.tagName === 'INPUT') return;
    const focusedBtn = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.post : null;
    if (focusedBtn || document.activeElement === $('[data-act=write]', bd.root)) return;
    if (document.activeElement && document.activeElement.dataset && document.activeElement.dataset.cat !== undefined) return;
    await boardList(false);
  }

  function boardWrite() {
    bd.view = 'write'; stopTimer();
    bd.root.innerHTML = `
      <h2>글쓰기</h2>
      <form id="form-post" novalidate>
        ${isAdmin() ? `<div class="field"><label for="po-cat">카테고리</label>
          <select id="po-cat" name="category">${writableCats().map((c) => `<option value="${esc(c)}"${c === (writableCats().includes(bd.cat) ? bd.cat : '자유게시판') ? ' selected' : ''}>${esc(c)}</option>`).join('')}</select></div>`
          : '<input type="hidden" id="po-cat" name="category" value="자유게시판">'}
        <div class="field"><label for="po-title">제목</label>
          <input id="po-title" name="title" type="text" maxlength="100" autocomplete="off"></div>
        <div class="field"><label for="po-body">내용</label>
          <textarea id="po-body" name="body" rows="10" maxlength="3000"></textarea></div>
        <p class="form-error" role="alert"></p>
        <div class="bottom-bar">
          <button type="button" class="btn btn-ghost" data-act="back">뒤로가기</button>
          <button type="submit" class="btn btn-primary">등록하기</button>
        </div>
      </form>`;
    focusHeading(bd.root);
  }

  function commentsHtml(list) {
    return list.length ? list.map((c) => `
      <li class="comment"><img class="avatar avatar-sm" src="${M.avatarSrc(c.author.avatar)}" alt="">
        <div><strong>${esc(c.author.nickname)}</strong> <small>${when(c.created_at)}</small>
        <p class="pre">${esc(c.body)}</p></div></li>`).join('') : '<li class="empty">첫 댓글을 남겨 보세요.</li>';
  }

  function paintDetail(p, first) {
    if (first) {
      bd.root.innerHTML = `
        <article class="post">
          <p><span class="tag" id="pd-cat"></span></p>
          <h2 id="pd-title"></h2>
          <p class="post-meta"><img class="avatar avatar-sm" alt="" id="pd-avatar"> <span id="pd-author"></span> · <time id="pd-time"></time></p>
          <div class="post-body pre" id="pd-body"></div>
          <p class="like-row"><button type="button" class="chip" id="btn-like" aria-pressed="false">♥ 좋아요 <span id="pd-likes">0</span></button></p>
        </article>
        <section aria-labelledby="cm-title">
          <h3 id="cm-title">댓글 <span id="pd-ccount"></span></h3>
          <ul class="comment-list" id="pd-comments"></ul>
          <form id="form-comment" novalidate>
            <label class="visually-hidden" for="cm-body">댓글 쓰기</label>
            <textarea id="cm-body" name="body" rows="3" maxlength="500" placeholder="댓글을 입력하세요."></textarea>
            <p class="form-error" role="alert"></p>
            <button type="submit" class="btn btn-primary">댓글 등록</button>
          </form>
        </section>
        <div class="bottom-bar">
          <button type="button" class="btn btn-ghost" data-act="back">뒤로가기</button>
          <button type="button" class="btn btn-danger" data-act="delete" id="btn-delete" hidden>삭제</button>
        </div>`;
      $('#pd-cat').textContent = p.category;
      $('#pd-title').textContent = p.title;
      $('#pd-avatar').src = M.avatarSrc(p.author.avatar);
      $('#pd-author').textContent = p.author.nickname;
      $('#pd-time').textContent = when(p.created_at);
      $('#pd-body').textContent = p.body;
      $('#btn-delete').hidden = !p.mine;         // 내가 쓴 글일 때만 보임 (서버도 따로 확인)
      focusHeading(bd.root);
    }
    $('#pd-likes').textContent = p.like_count;
    $('#btn-like').setAttribute('aria-pressed', String(p.liked));
    $('#btn-like').classList.toggle('chip-on', p.liked);
    $('#pd-ccount').textContent = `(${p.comments.length})`;
    $('#pd-comments').innerHTML = commentsHtml(p.comments);
    bd.count = p.comments.length; bd.likes = p.like_count;
  }

  async function boardOpen(id) {
    let p;
    try { p = (await call('GET', `/api/posts/${id}`)).post; } catch (e) {
      toast(e.error, 'warn');
      if (e.status === 404) boardList();
      return;
    }
    bd.view = 'detail'; bd.openId = id;
    stopTimer();
    paintDetail(p, true);
    // 다른 사람이 누른 좋아요·단 댓글이 보이도록 5초마다 가져옴 (쓰던 댓글은 그대로 둠)
    bd.timer = setInterval(async () => {
      if (bd.view !== 'detail' || document.hidden) return;
      try {
        const n = (await call('GET', `/api/posts/${bd.openId}`)).post;
        if (n.like_count !== bd.likes || n.comments.length !== bd.count) paintDetail(n, false);
      } catch (e) { if (e.status === 404) { toast('글이 지워졌어요.', 'warn'); boardList(); } }
    }, 5000);
  }

  bd.root.addEventListener('click', async (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.post) return boardOpen(Number(b.dataset.post));
    if (b.dataset.act === 'write') return boardWrite();
    if (b.dataset.act === 'back') return boardList();
    if (b.dataset.act === 'clear') { bd.q = ''; return boardList(); }
    if (b.dataset.cat !== undefined) { bd.cat = b.dataset.cat; await boardList(false); const on = $(`[data-cat="${bd.cat}"]`, bd.root); if (on) on.focus(); return; }
    if (b.id === 'btn-like') {
      await busy(b, async () => {
        try {
          const r = await call('POST', `/api/posts/${bd.openId}/like`, {});
          $('#pd-likes').textContent = r.like_count;
          b.setAttribute('aria-pressed', String(r.liked));
          b.classList.toggle('chip-on', r.liked);
          bd.likes = r.like_count;
        } catch (ex) { toast(ex.error, 'error'); }
      });
    }
    if (b.id === 'btn-delete') {
      if (!window.confirm('이 글을 지울까요? 댓글과 좋아요도 함께 지워져요.')) return;
      await busy(b, async () => {
        try {
          await call('DELETE', `/api/posts/${bd.openId}`);
          toast('글을 지웠어요.');
          await boardList();
        } catch (ex) { toast(ex.error, 'error'); }
      });
    }
  });

  bd.root.addEventListener('submit', async (e) => {
    e.preventDefault();
    const f = e.target;
    const err = $('.form-error', f);
    if (f.id === 'form-search') {
      bd.q = $('#bd-q').value.trim();
      return boardList();
    }
    err.textContent = '';
    if (f.id === 'form-post') {
      const body = { category: f.category.value, title: f.title.value, body: f.body.value };
      if (!body.title.trim()) { err.textContent = '제목을 입력해 주세요.'; f.title.focus(); return; }
      if (!body.body.trim()) { err.textContent = '내용을 입력해 주세요.'; f.body.focus(); return; }
      await busy($('button[type=submit]', f), async () => {
        try {
          await call('POST', '/api/posts', body);
          bd.q = '';
          await boardList();                  // 첫 화면으로 돌아가면 방금 쓴 글이 맨 위
          toast('글을 등록했어요.');
        } catch (ex) { err.textContent = ex.error; }
      });
    }
    if (f.id === 'form-comment') {
      if (!f.body.value.trim()) { err.textContent = '댓글을 입력해 주세요.'; f.body.focus(); return; }
      await busy($('button[type=submit]', f), async () => {
        try {
          const r = await call('POST', `/api/posts/${bd.openId}/comments`, { body: f.body.value });
          f.body.value = '';
          paintDetail(r.post, false);
        } catch (ex) { err.textContent = ex.error; }
      });
    }
  });

  /* ============================================================ 관리자 */
  const ad = { root: $('#admin-root') };

  async function adminList(focus = true) {
    let list;
    try { list = (await call('GET', '/api/admin/reports')).reports; } catch (e) { toast(e.error, 'error'); return; }
    ad.root.innerHTML = `
      <h2>관리자 — 시설 제보</h2>
      <p class="lead">답변하지 않은 제보가 위에 보여요. 답변을 저장하면 제보한 사람에게 알림이 가요.</p>
      ${list.length ? '' : '<p class="empty">들어온 제보가 없어요.</p>'}
      <ul class="admin-list">${list.map((r) => `
        <li class="admin-item" data-id="${r.id}">
          <p class="item-main"><strong>${esc(r.place)}</strong><span class="tag">${esc(r.category)}</span>
            <span class="status ${r.answer ? 'status-done' : 'status-wait'}">${r.answer ? '답변 완료' : '처리 대기'}</span></p>
          <p class="item-sub">${esc(r.author)} · ${when(r.created_at)}</p>
          <p class="pre">${esc(r.description)}</p>
          <label for="ans-${r.id}">답변</label>
          <textarea id="ans-${r.id}" rows="3" maxlength="2000">${esc(r.answer || '')}</textarea>
          <p class="form-error" role="alert"></p>
          <button type="button" class="btn btn-primary" data-answer="${r.id}">${r.answer ? '답변 수정' : '답변 등록'}</button>
        </li>`).join('')}</ul>`;
    if (focus) focusHeading(ad.root);
  }

  ad.root.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-answer]');
    if (!b) return;
    const li = b.closest('.admin-item');
    const ta = $('textarea', li);
    const err = $('.form-error', li);
    err.textContent = '';
    if (!ta.value.trim()) { err.textContent = '답변을 입력해 주세요.'; ta.focus(); return; }
    await busy(b, async () => {
      try {
        await call('POST', '/api/admin/answer', { report_id: Number(b.dataset.answer), answer: ta.value });
        toast('답변을 저장했어요. 제보한 사람에게 알려 줄게요.');
        await adminList(false);
      } catch (ex) { err.textContent = ex.error; }
    });
  });

  /* ============================================================ 연결 */
  function onTab(key) {
    if (key !== 'board') stopTimer();
    if (key === 'report') reportList();
    if (key === 'board') boardList();
    if (key === 'admin') adminList();
  }
  document.addEventListener('moduro:tab', (e) => onTab(e.detail));
  // 지도 배너의 '공지사항'을 누르면 게시판이 공지사항 카테고리로 열림
  document.addEventListener('moduro:board-category', (e) => { bd.cat = e.detail || ''; bd.q = ''; boardList(); });
  document.addEventListener('moduro:logout', () => {
    stopTimer();
    [rep.root, bd.root, ad.root].forEach((r) => { r.innerHTML = ''; });
    bd.q = ''; bd.cat = '';
  });
})();
