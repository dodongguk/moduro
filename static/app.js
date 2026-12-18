/* 모두로(MODURO) 프론트엔드 — 1단계: 로그인, 회원가입, 역할 선택, 프로필 */
(() => {
  'use strict';

  const AVATARS = ['쥐', '소', '호랑이', '토끼', '용', '뱀', '말', '양', '원숭이', '닭', '개', '돼지'];
  const ROLE_LABEL = { requester: '동행 요구자', companion: '동행자' };
  const VIEWS = ['login', 'signup1', 'signup2', 'role', 'main'];

  const state = {
    user: null,
    signup: null,          // { token, name, email }
    checkedUsername: null, // 중복 확인을 통과한 아이디
    config: { email_domain: 'dgu.ac.kr', avatar_count: 12, birth_year_min: 1980, birth_year_max: 2020 },
    pendingAvatar: null,
  };

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const avatarSrc = (n) => `/static/profiles/zodiac-${String(n || 1).padStart(2, '0')}.webp`;

  // ------------------------------------------------------------ API
  async function api(method, url, body) {
    const opts = { method, headers: {}, credentials: 'same-origin' };
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    let res;
    try {
      res = await fetch(url, opts);
    } catch {
      throw { status: 0, error: '서버에 연결할 수 없어요. 인터넷 연결을 확인해 주세요.' };
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw { status: res.status, ...data, error: data.error || '요청을 처리하지 못했어요.' };
    return data;
  }

  // ------------------------------------------------------------ 화면 전환
  function show(view) {
    VIEWS.forEach((v) => { $(`#view-${v}`).hidden = v !== view; });
    clearMessages(document);
    const title = { login: '로그인', signup1: '회원가입', signup2: '회원가입', role: '역할 선택', main: '지도' }[view];
    document.title = `${title} · 모두로 MODURO`;
    // 화면이 바뀌면 첫 입력칸(또는 제목)으로 포커스를 옮겨 스크린리더/키보드 사용자가 길을 잃지 않게 함
    const root = $(`#view-${view}`);
    const target = view === 'main' ? $('[role=tab][aria-selected=true]') : (root.querySelector('input:not([readonly])') || root.querySelector('h1'));
    if (target) {
      if (target.tagName === 'H1') target.setAttribute('tabindex', '-1');
      requestAnimationFrame(() => target.focus());
    }
    window.scrollTo(0, 0);
  }

  const emit = (name, detail) => document.dispatchEvent(new CustomEvent(`moduro:${name}`, { detail }));

  function routeAfterLogin() {
    if (!state.user.role) return show('role');
    renderTopbar();
    $('#tab-admin').hidden = !state.user.is_admin;      // 관리자 탭은 관리자에게만 보임
    selectTab('map', false);
    show('main');
    emit('main', state.user);
  }

  // ------------------------------------------------------------ 메시지
  function clearMessages(root) {
    $$('.form-error, .form-success', root).forEach((el) => { el.textContent = ''; });
    $$('[aria-invalid=true]', root).forEach((el) => el.removeAttribute('aria-invalid'));
  }

  function showError(form, err) {
    const box = $('.form-error', form);
    box.textContent = err.error || String(err);
    if (err.field) {
      const input = form.querySelector(`[name="${err.field}"]`);
      if (input) { input.setAttribute('aria-invalid', 'true'); input.focus(); }
    }
  }

  async function withBusy(button, fn) {
    if (button.disabled) return;
    const label = button.textContent;
    button.disabled = true;
    button.setAttribute('aria-busy', 'true');
    try { return await fn(); } finally {
      button.disabled = false;
      button.removeAttribute('aria-busy');
      button.textContent = label;
    }
  }

  // ------------------------------------------------------------ 로그인
  $('#form-login').addEventListener('submit', (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    clearMessages(form);
    const username = form.username.value.trim();
    const password = form.password.value;
    if (!username || !password) return showError(form, { error: '아이디와 비밀번호를 입력해 주세요.', field: username ? 'password' : 'username' });
    withBusy($('button[type=submit]', form), async () => {
      try {
        const { user } = await api('POST', '/api/login', { username, password });
        state.user = user;
        form.reset();
        routeAfterLogin();
      } catch (err) {
        form.password.value = '';
        showError(form, err);
      }
    });
  });

  $$('[data-go]').forEach((btn) => btn.addEventListener('click', () => show(btn.dataset.go)));

  // ------------------------------------------------------------ 회원가입 1단계
  $('#form-signup1').addEventListener('submit', (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    clearMessages(form);
    const name = form.name.value.trim();
    const email = form.email.value.trim().toLowerCase();
    const domain = state.config.email_domain;
    if (!name) return showError(form, { error: '이름을 입력해 주세요.', field: 'name' });
    if (!new RegExp(`^[a-z0-9._%+-]+@${domain.replace(/\./g, '\\.')}$`).test(email)) {
      return showError(form, { error: `학교 메일(@${domain})만 가입할 수 있어요.`, field: 'email' });
    }
    const guardian = form.guardian_phone.value.trim();
    if (!guardian) return showError(form, { error: '보호자 전화번호를 입력해 주세요.', field: 'guardian_phone' });
    if (!/^0\d{8,10}$/.test(guardian.replace(/\D/g, '').replace(/^82/, '0'))) {
      return showError(form, { error: '전화번호를 다시 확인해 주세요. 예: 010-1234-5678', field: 'guardian_phone' });
    }
    if (!form.guardian_consent.checked) return showError(form, { error: '보호자 전화번호 수집·이용에 동의해 주세요.', field: 'guardian_consent' });
    withBusy($('button[type=submit]', form), async () => {
      try {
        const res = await api('POST', '/api/signup/start', { name, email, guardian_phone: guardian, guardian_consent: true });
        state.signup = { token: res.signup_token, name: res.name, email: res.email };
        state.checkedUsername = null;
        $('#form-signup2').reset();
        $('#su-username-help').textContent = '영문, 숫자, 밑줄(_)로 4~20자';
        $('#su-password2-help').textContent = '';
        $('#su-who').textContent = res.name;
        show('signup2');
      } catch (err) { showError(form, err); }
    });
  });

  // ------------------------------------------------------------ 회원가입 2단계
  const usernameInput = $('#su-username');
  usernameInput.addEventListener('input', () => {
    state.checkedUsername = null;
    $('#su-username-help').textContent = '영문, 숫자, 밑줄(_)로 4~20자';
    $('#su-username-help').className = 'help';
  });

  async function checkUsername() {
    const help = $('#su-username-help');
    const username = usernameInput.value.trim();
    try {
      const res = await api('POST', '/api/signup/check-username', { username });
      if (res.available) {
        state.checkedUsername = res.username;
        help.textContent = `'${res.username}'은(는) 사용할 수 있는 아이디예요.`;
        help.className = 'help ok';
        return true;
      }
      help.textContent = '이미 사용 중인 아이디예요. 다른 아이디를 입력해 주세요.';
      help.className = 'help bad';
      usernameInput.setAttribute('aria-invalid', 'true');
      return false;
    } catch (err) {
      help.textContent = err.error;
      help.className = 'help bad';
      usernameInput.setAttribute('aria-invalid', 'true');
      return false;
    }
  }
  $('#btn-check-username').addEventListener('click', (e) => withBusy(e.currentTarget, checkUsername));

  const pw1 = $('#su-password');
  const pw2 = $('#su-password2');
  function comparePasswords() {
    const help = $('#su-password2-help');
    if (!pw2.value) { help.textContent = ''; help.className = 'help'; return; }
    const same = pw1.value === pw2.value;
    help.textContent = same ? '비밀번호가 일치해요.' : '비밀번호가 일치하지 않아요.';
    help.className = same ? 'help ok' : 'help bad';
  }
  pw1.addEventListener('input', comparePasswords);
  pw2.addEventListener('input', comparePasswords);

  $('#form-signup2').addEventListener('submit', (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    clearMessages(form);
    if (!state.signup) return show('signup1');
    const username = usernameInput.value.trim();
    if (pw1.value !== pw2.value) return showError(form, { error: '비밀번호 확인이 일치하지 않아요.', field: 'password_confirm' });
    withBusy($('button[type=submit]', form), async () => {
      if (state.checkedUsername !== username && !(await checkUsername())) {
        return showError(form, { error: '아이디를 확인해 주세요.', field: 'username' });
      }
      try {
        await api('POST', '/api/signup/complete', {
          signup_token: state.signup.token, username, password: pw1.value, password_confirm: pw2.value,
        });
        state.signup = null;
        $('#form-signup1').reset();
        form.reset();
        show('login');
        $('#login-username').value = username;
        $('#login-password').focus();
        $('#view-login .form-success').textContent = '가입이 끝났어요. 로그인해 주세요.';
      } catch (err) {
        if (err.status === 400 && !err.field) { // 가입 시간이 지난 경우
          state.signup = null;
          show('signup1');
          return showError($('#form-signup1'), err);
        }
        showError(form, err);
      }
    });
  });

  // ------------------------------------------------------------ 역할 선택 (최초 1회)
  let chosenRole = null;
  const roleCards = $$('.role-card');
  function chooseRole(card) {
    chosenRole = card.dataset.role;
    roleCards.forEach((c) => {
      const on = c === card;
      c.setAttribute('aria-checked', String(on));
      c.tabIndex = on ? 0 : -1;
    });
    $('#btn-role-confirm').disabled = false;
  }
  roleCards.forEach((card, i) => {
    card.tabIndex = i === 0 ? 0 : -1;
    card.addEventListener('click', () => chooseRole(card));
    card.addEventListener('keydown', (e) => {
      if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return;
      e.preventDefault();
      const next = roleCards[(i + (e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 1) + roleCards.length) % roleCards.length];
      chooseRole(next);
      next.focus();
    });
  });
  $('#btn-role-confirm').addEventListener('click', (e) => {
    const view = $('#view-role');
    clearMessages(view);
    if (!chosenRole) return;
    withBusy(e.currentTarget, async () => {
      try {
        const { user } = await api('POST', '/api/me/role', { role: chosenRole });
        state.user = user;
        routeAfterLogin();
      } catch (err) {
        $('.form-error', view).textContent = err.error;
        if (err.status === 409) { const { user } = await api('GET', '/api/me'); state.user = user; routeAfterLogin(); }
      }
    });
  });

  // ------------------------------------------------------------ 탭
  const tabs = $$('.tabs [role=tab]');       // 상단 메뉴만 (게시판 안의 하위 메뉴 role=tab은 제외)
  function selectTab(key, focus = true) {
    tabs.forEach((t) => {
      const on = t.id === `tab-${key}`;
      t.setAttribute('aria-selected', String(on));
      t.tabIndex = on ? 0 : -1;
      $(`#${t.getAttribute('aria-controls')}`).hidden = !on;
      if (on && focus) t.focus();
    });
    document.title = `${$(`#tab-${key}`).textContent} · 모두로 MODURO`;
    // 지도 탭에서는 지도를 크게 보이도록 배너를 숨김
    emit('tab', key);
  }
  // 왼쪽 위 로고 → 지도 화면 (열려 있던 창은 닫음. 진행 중인 SOS 창은 그대로 둠)
  $('#btn-home').addEventListener('click', () => {
    $$('dialog[open]').forEach((d) => { if (d.id !== 'dlg-sos') d.close(); });
    selectTab('map');
  });
  tabs.forEach((t, i) => {
    t.addEventListener('click', () => selectTab(t.id.slice(4)));
    t.addEventListener('keydown', (e) => {
      const vis = tabs.filter((x) => !x.hidden);          // 숨겨진 관리자 탭은 건너뜀
      const k = vis.indexOf(t);
      let j = null;
      if (e.key === 'ArrowRight') j = (k + 1) % vis.length;
      if (e.key === 'ArrowLeft') j = (k - 1 + vis.length) % vis.length;
      if (e.key === 'Home') j = 0;
      if (e.key === 'End') j = vis.length - 1;
      if (j === null) return;
      e.preventDefault();
      selectTab(vis[j].id.slice(4));
    });
  });

  // ------------------------------------------------------------ 프로필
  const dlg = $('#dlg-profile');
  const pform = $('#form-profile');
  const grid = $('#avatar-grid');

  function renderTopbar() {
    const p = state.user.profile;
    const img = $('#topbar-avatar');
    img.src = avatarSrc(p.avatar);
    const who = (p.nickname || state.user.name) + '님' + (state.user.is_admin ? ' (admin)' : '');
    $('#btn-profile .profile-btn-label').textContent = who;
    $('#btn-profile').setAttribute('aria-label', `내 프로필: ${who}, ${ROLE_LABEL[state.user.role] || ''}`);
  }

  function buildBirthOptions() {
    const sel = $('#pf-birth');
    const { birth_year_min: min, birth_year_max: max } = state.config;
    sel.innerHTML = '';
    sel.add(new Option('선택해 주세요', ''));
    for (let y = min; y <= max; y++) sel.add(new Option(`${y}년생`, String(y)));
  }

  function buildAvatarGrid() {
    grid.innerHTML = '';
    for (let n = 1; n <= state.config.avatar_count; n++) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'avatar-option';
      b.setAttribute('role', 'radio');
      b.dataset.n = n;
      b.setAttribute('aria-label', AVATARS[n - 1] || `${n}번`);
      b.innerHTML = `<img class="avatar" src="${avatarSrc(n)}" alt="" loading="lazy">`;
      b.addEventListener('click', () => pickAvatar(n, true));
      b.addEventListener('keydown', onAvatarKey);
      grid.appendChild(b);
    }
  }

  function syncAvatarGrid() {
    const cur = state.pendingAvatar || 1;
    $$('.avatar-option', grid).forEach((b) => {
      const on = Number(b.dataset.n) === state.pendingAvatar;
      b.setAttribute('aria-checked', String(on));
      b.tabIndex = Number(b.dataset.n) === cur ? 0 : -1;
    });
    $('#profile-avatar').src = avatarSrc(state.pendingAvatar);
    $('#profile-avatar').alt = state.pendingAvatar ? `프로필 사진: ${AVATARS[state.pendingAvatar - 1]}` : '기본 프로필 사진(아직 고르지 않음)';
  }

  function toggleGrid(open) {
    grid.hidden = !open;
    $('#btn-avatar').setAttribute('aria-expanded', String(open));
    if (open) {
      const cur = grid.querySelector('[tabindex="0"]');
      if (cur) cur.focus();
    }
  }

  function pickAvatar(n, close) {
    state.pendingAvatar = n;
    syncAvatarGrid();
    if (close) { toggleGrid(false); $('#btn-avatar').focus(); }
  }

  function onAvatarKey(e) {
    const opts = $$('.avatar-option', grid);
    const i = opts.indexOf(e.currentTarget);
    const cols = getComputedStyle(grid).gridTemplateColumns.split(' ').length || 4;
    const move = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: cols, ArrowUp: -cols }[e.key];
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); toggleGrid(false); $('#btn-avatar').focus(); return; }
    if (move === undefined) return;
    e.preventDefault();
    const j = Math.min(opts.length - 1, Math.max(0, i + move));
    opts.forEach((o, k) => { o.tabIndex = k === j ? 0 : -1; });
    opts[j].focus();
  }

  $('#btn-avatar').addEventListener('click', () => toggleGrid(grid.hidden));

  function fillProfile() {
    const u = state.user;
    const p = u.profile;
    clearMessages(pform);
    $('#pf-name').value = u.name;
    pform.nickname.value = p.nickname || '';
    pform.department.value = p.department || '';
    pform.student_id.value = p.student_id || '';
    pform.birth_year.value = p.birth_year ? String(p.birth_year) : '';
    pform.mbti.value = p.mbti || '';
    $('#profile-role').textContent = `역할: ${ROLE_LABEL[u.role] || '미정'}`;
    state.pendingAvatar = p.avatar || null;
    syncAvatarGrid();
    toggleGrid(false);
  }

  let profileOpener = null;
  function openProfile(opener) {
    profileOpener = opener || $('#btn-profile');
    fillProfile();
    dlg.showModal();
    $('#btn-avatar').focus();
    emit('profile-open', state.user);
  }
  $('#btn-profile').addEventListener('click', (e) => openProfile(e.currentTarget));
  const closeProfile = () => { dlg.close(); if (profileOpener) profileOpener.focus(); };
  $('#btn-profile-close').addEventListener('click', closeProfile);
  dlg.addEventListener('cancel', (e) => {
    if (!grid.hidden) { e.preventDefault(); toggleGrid(false); $('#btn-avatar').focus(); return; }
    e.preventDefault();
    closeProfile();
  });
  dlg.addEventListener('click', (e) => { if (e.target === dlg) closeProfile(); }); // 바깥 영역 클릭

  pform.mbti.addEventListener('input', () => { pform.mbti.value = pform.mbti.value.toUpperCase(); });

  pform.addEventListener('submit', (e) => {
    e.preventDefault();
    clearMessages(pform);
    const mbti = pform.mbti.value.trim().toUpperCase();
    if (mbti && !/^[EI][SN][TF][JP]$/.test(mbti)) return showError(pform, { error: 'MBTI는 ENFP처럼 4글자로 입력해 주세요.', field: 'mbti' });
    const sid = pform.student_id.value.trim();
    if (sid && !/^\d{6,12}$/.test(sid)) return showError(pform, { error: '학번은 숫자만 6~12자리로 입력해 주세요.', field: 'student_id' });
    withBusy($('button[type=submit]', pform), async () => {
      try {
        const { user } = await api('PUT', '/api/me/profile', {
          nickname: pform.nickname.value, department: pform.department.value, student_id: sid,
          birth_year: pform.birth_year.value || null, mbti, avatar: state.pendingAvatar || 1,   // 사진을 안 골랐으면 화면에 보이는 기본 사진(1번)으로 저장
        });
        state.user = user;
        renderTopbar();
        $('.form-success', pform).textContent = '저장했어요.';
        emit('user-updated', user);
      } catch (err) {
        if (err.status === 401) return sessionExpired();
        showError(pform, err);
      }
    });
  });

  $('#btn-logout').addEventListener('click', async () => {
    try { await api('POST', '/api/logout', {}); } catch { /* 이미 끊긴 세션이어도 로그인 화면으로 */ }
    state.user = null;
    emit('logout');
    dlg.close();
    show('login');
  });

  function sessionExpired() {
    state.user = null;
    emit('logout');
    $$('dialog[open]').forEach((d) => d.close());
    show('login');
    $('#view-login .form-error').textContent = '로그인 시간이 지났어요. 다시 로그인해 주세요.';
  }

  // 동행 모듈(companion.js)에서 쓰는 공용 기능
  window.Moduro = {
    api, avatarSrc, AVATARS, ROLE_LABEL, openProfile, sessionExpired,
    get user() { return state.user; },
    set user(u) { state.user = u; renderTopbar(); },
  };

  // ------------------------------------------------------------ 시작
  async function boot() {
    try { state.config = { ...state.config, ...(await api('GET', '/api/config')) }; } catch { /* 기본값 사용 */ }
    $$('.email-domain').forEach((el) => { el.textContent = state.config.email_domain; });
    $('#su-email').placeholder = `example@${state.config.email_domain}`;
    buildBirthOptions();
    buildAvatarGrid();
    try {
      const { user } = await api('GET', '/api/session');
      state.user = user;
    } catch { state.user = null; }
    if (state.user) routeAfterLogin(); else show('login');
  }
  boot();
})();
