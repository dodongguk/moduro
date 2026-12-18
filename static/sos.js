/* 모두로 — 비상연락처 등록과 SOS 긴급 지원 (시연 모드: 문자·119는 모의, 관리자 접수만 실제 저장).
   companion.js 가 3초마다 받는 /api/poll 결과('moduro:poll')를 그대로 재사용한다. */
(() => {
  'use strict';
  const M = window.Moduro;
  if (!M) return;

  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const COUNT = 7;
  const STATUS = {
    unconfirmed: { label: '미확인', cls: 'sos-s-red', mine: '관리자 확인 대기 중', mineCls: 'sos-m-orange' },
    responding: { label: '대응 중', cls: 'sos-s-orange', mine: '관리자가 요청을 확인하고 대응하고 있습니다.', mineCls: 'sos-m-blue' },
    resolved: { label: '처리 완료', cls: 'sos-s-green', mine: '긴급상황 처리가 완료되었습니다.', mineCls: 'sos-m-green' },
  };

  const S = {
    isRequester: false, contact: null, prefill: null,
    own: null,                 // 서버에 있는 내 SOS
    ownSeen: null,             // 상태 변경 알림용
    dismissedResolved: null,   // '확인'으로 닫은 처리 완료 요청 번호
    phase: 'idle',             // idle | counting | processing | done
    timer: null, pos: undefined, adminJson: '', adminSeen: new Set(), adminFirst: true, sosMap: null,
    serverTime: 0,
  };

  const btn = $('#btn-sos');
  const dlg = $('#dlg-sos');
  const body = $('#sos-body');
  const banner = $('#sos-status');
  const call = async (method, url, data) => {
    try { return await M.api(method, url, data); } catch (e) { if (e.status === 401) M.sessionExpired(); throw e; }
  };
  const toast = (m, k) => (M.toast ? M.toast(m, k) : undefined);
  const when = (sec) => new Date(sec * 1000).toLocaleString('ko-KR', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' });

  // ------------------------------------------------------------ 비상연락처
  const cdlg = $('#dlg-contact');
  const cform = $('#form-contact');
  const formatPhone = (v) => {
    const d = v.replace(/\D/g, '').slice(0, 11);
    if (d.length < 4) return d;
    if (d.length < 8) return `${d.slice(0, 3)}-${d.slice(3)}`;
    return `${d.slice(0, 3)}-${d.slice(3, 7)}-${d.slice(7)}`;
  };
  cform.phone.addEventListener('input', () => { cform.phone.value = formatPhone(cform.phone.value); });

  async function loadContact() {
    try {
      const r = await call('GET', '/api/me/emergency-contact');
      S.contact = r.contact; S.prefill = r.prefill_phone;
    } catch { /* 다음에 다시 */ }
  }

  function openContact() {
    const c = S.contact;
    cform.name.value = c ? c.name : '';
    cform.phone.value = c ? c.phone : formatPhone(S.prefill || '');      // 가입 때 적은 보호자 번호를 미리 채움
    cform.relation.value = c ? c.relation : '';
    cform.consent.checked = c ? c.consent : false;
    $('.form-error', cform).textContent = '';
    $('#contact-title').textContent = c ? '비상연락처 수정' : '비상연락처 등록';
    if (!cdlg.open) cdlg.showModal();
    cform.name.focus();
  }
  const closeContact = () => { if (cdlg.open) cdlg.close(); };
  $('#btn-contact-close').addEventListener('click', closeContact);
  $('#btn-contact-later').addEventListener('click', closeContact);
  cdlg.addEventListener('cancel', (e) => { e.preventDefault(); closeContact(); });

  cform.addEventListener('submit', async (e) => {
    e.preventDefault();
    const err = $('.form-error', cform);
    err.textContent = '';
    const name = cform.name.value.trim();
    if (!name) { err.textContent = '보호자 이름을 입력해 주세요.'; cform.name.focus(); return; }
    if (!/^010-\d{4}-\d{4}$/.test(cform.phone.value)) { err.textContent = '휴대폰 번호는 010-0000-0000 형식으로 입력해 주세요.'; cform.phone.focus(); return; }
    if (!cform.relation.value) { err.textContent = '보호자와의 관계를 선택해 주세요.'; cform.relation.focus(); return; }
    if (!cform.consent.checked) { err.textContent = '보호자에게 동의를 받았다는 확인이 필요해요.'; cform.consent.focus(); return; }
    const b = $('button[type=submit]', cform);
    b.disabled = true;
    try {
      const r = await call('PUT', '/api/me/emergency-contact', {
        name, phone: cform.phone.value, relation: cform.relation.value, consent: true,
      });
      S.contact = r.contact;
      closeContact();
      paintProfileContact();
      toast('비상연락처를 저장했어요.');
    } catch (ex) { err.textContent = ex.error || '저장하지 못했어요.'; } finally { b.disabled = false; }
  });

  // 프로필 창의 비상연락처 칸 (본인만 보임)
  async function paintProfileContact() {
    const box = $('#pf-contact-box');
    box.hidden = !S.isRequester;
    if (!S.isRequester) return;
    $('#pf-contact-text').textContent = S.contact ? `${S.contact.name} (${S.contact.relation}) · ${S.contact.phone}` : '등록 안 됨';
  }
  $('#btn-contact-edit').addEventListener('click', openContact);
  document.addEventListener('moduro:profile-open', async () => { await loadContact(); paintProfileContact(); });

  // ------------------------------------------------------------ 위치 (새 권한 팝업 없이, 이미 허용된 경우만)
  async function getPosition() {
    if (!('geolocation' in navigator)) return null;
    let granted = false;
    try {
      if (navigator.permissions && navigator.permissions.query) {
        granted = (await navigator.permissions.query({ name: 'geolocation' })).state === 'granted';
      } else {
        granted = localStorage.getItem('moduro.locationConsent') === '1';
      }
    } catch { granted = false; }
    if (!granted) return null;
    return new Promise((resolve) => {
      navigator.geolocation.getCurrentPosition(
        (p) => resolve({ lat: p.coords.latitude, lng: p.coords.longitude }),
        () => resolve(null),
        { enableHighAccuracy: true, maximumAge: 10000, timeout: 5000 });
    });
  }

  // ------------------------------------------------------------ SOS 대화상자
  const mockNote = '<p class="sos-demo-in">시연 모드 · 실제 문자 발송 및 119 신고는 이루어지지 않습니다.</p>';
  function setTitle(t) { $('#sos-title').textContent = t; }

  function viewCounting(n) {
    setTitle('긴급 구조 요청');
    body.innerHTML = `
      <p class="sos-count" id="sos-count" aria-hidden="true">${n}</p>
      <p class="sos-msg">잠시 후 긴급 요청이 실행됩니다.</p>
      <button type="button" class="btn btn-block sos-cancel" id="sos-cancel">긴급 요청 취소</button>`;
    $('#sos-cancel').addEventListener('click', cancelCount);
    $('#sos-cancel').focus();
  }

  const ICON = { wait: '⏳', ok: '✔', fail: '✖', none: '✔' };
  function items(state) {
    const rows = [
      ['① 현재 위치 확인', state.loc], ['② 보호자 긴급문자 발송(모의)', state.sms],
      ['③ 119 신고(모의)', state.c119], ['④ 관리자 긴급 요청 등록', state.admin]];
    return `<ul class="sos-items">${rows.map(([t, s]) => `
      <li class="sos-item sos-i-${s.k}"><span class="sos-ico" aria-hidden="true">${ICON[s.k] || ICON.wait}</span>
        <span>${t}${s.t ? ` — <strong>${esc(s.t)}</strong>` : ''}</span></li>`).join('')}</ul>`;
  }

  function viewProcessing(state) {
    setTitle('긴급 요청 처리 중...');
    let extra = '';
    if (state.admin.k === 'fail') {
      extra = `<p class="form-error" role="alert">긴급 요청을 관리자에게 전달하지 못했어요. 다시 시도해 주세요.</p>
        <button type="button" class="btn btn-block sos-retry" id="sos-retry">다시 시도</button>`;
    }
    body.innerHTML = items(state) + extra;
    const r = $('#sos-retry');
    if (r) { r.addEventListener('click', () => runActivation(true)); r.focus(); }
  }

  function viewDone(state) {
    setTitle('긴급 요청 접수 완료');
    const st = STATUS[(S.own && S.own.status) || 'unconfirmed'];
    body.innerHTML = `
      <p><span class="sos-tag">SOS 시연 모드</span></p>
      ${items(state)}
      <p class="sos-mine ${st.mineCls}" id="sos-mine-line">관리자 응답: ${esc(st.mine)}</p>
      <button type="button" class="btn btn-block btn-primary" id="sos-ok">확인</button>`;
    $('#sos-ok').addEventListener('click', closeDialog);
    $('#sos-ok').focus();
  }

  // 이미 진행 중인 요청이 있을 때: 새로 만들지 않고 현재 상태만 보여 줌
  function viewExisting() {
    setTitle('긴급 요청 접수 완료');
    const st = STATUS[S.own.status];
    body.innerHTML = `
      <p><span class="sos-tag">SOS 시연 모드</span></p>
      <p class="sos-msg">이미 접수된 긴급 요청이 있어요. 새로 만들지 않아요.</p>
      <p class="sos-mine ${st.mineCls}" id="sos-mine-line">관리자 응답: ${esc(st.mine)}</p>
      <button type="button" class="btn btn-block btn-primary" id="sos-ok">확인</button>`;
    $('#sos-ok').addEventListener('click', closeDialog);
    $('#sos-ok').focus();
  }

  function closeDialog() { S.phase = 'idle'; if (dlg.open) dlg.close(); }

  function unresolved() { return S.own && S.own.status !== 'resolved'; }

  function startCount() {
    if (S.phase !== 'idle') { if (!dlg.open) dlg.showModal(); return; }   // 반복 클릭으로 타이머가 겹치지 않음
    if (unresolved()) { S.phase = 'done'; viewExisting(); dlg.showModal(); return; }
    S.phase = 'counting';
    S.pos = undefined;
    getPosition().then((p) => { S.pos = p; });                           // 카운트다운 동안 위치 확인
    let n = COUNT;
    viewCounting(n);
    dlg.showModal();
    S.timer = setInterval(() => {
      n -= 1;
      if (n <= 0) { clearInterval(S.timer); S.timer = null; runActivation(false); return; }
      const el = $('#sos-count');
      if (el) el.textContent = String(n);
      const sr = $('#sos-msg-live');
      if (sr) sr.textContent = String(n);
    }, 1000);
  }

  function cancelCount() {
    if (S.phase !== 'counting') return;
    clearInterval(S.timer); S.timer = null;      // 서버로는 아무것도 보내지 않음
    S.phase = 'idle';
    if (dlg.open) dlg.close();
    btn.focus();
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function runActivation(retry) {
    S.phase = 'processing';
    const state = { loc: { k: 'wait' }, sms: { k: 'wait' }, c119: { k: 'wait' }, admin: { k: 'wait' } };
    // 위치 확인이 아직이면 잠깐 기다림 (최대 6초)
    let waited = 0;
    while (S.pos === undefined && waited < 6000) { await sleep(100); waited += 100; }
    const pos = S.pos || null;
    state.loc = pos ? { k: 'ok', t: '완료' } : { k: 'none', t: '현재 위치 확인 불가' };
    viewProcessing(state);
    // ④ 실제 등록은 기다리지 않고 바로 (위치가 없어도 접수)
    const adminReq = call('POST', '/api/sos', pos ? { lat: pos.lat, lng: pos.lng } : {})
      .then((r) => { S.own = r.sos; S.ownSeen = r.sos.status; state.admin = { k: 'ok', t: r.existing ? '이미 접수됨' : '완료' }; return r; })
      .catch(() => { state.admin = { k: 'fail', t: '실패' }; return null; });
    adminReq.then(() => { if (S.phase === 'processing') viewProcessing(state); });
    // ② ③ 은 모의: 0.5초 간격으로 완료 표시
    await sleep(500);
    state.sms = S.contact ? { k: 'ok', t: '완료(모의)' } : { k: 'none', t: '등록 정보 없음' };
    viewProcessing(state);
    await sleep(500);
    state.c119 = { k: 'ok', t: '완료(모의)' };
    viewProcessing(state);
    const res = await adminReq;
    if (!res) { viewProcessing(state); return; }       // 실패: 접수 완료를 보이지 않고 재시도 버튼
    S.phase = 'done';
    viewDone(state);
    paintBanner();
  }

  dlg.addEventListener('cancel', (e) => {
    e.preventDefault();
    if (S.phase === 'counting') cancelCount();
    else if (S.phase === 'done') closeDialog();
  });
  // 바깥 영역을 눌러도 닫히지 않게: 별도 click 핸들러를 두지 않는다.

  // ------------------------------------------------------------ 내 SOS 상태 (폴링으로 동기화)
  function paintBanner() {
    const o = S.own;
    const show = S.isRequester && o && (o.status !== 'resolved' || S.dismissedResolved !== o.id)
      && (o.status !== 'resolved' || (S.serverTime - (o.resolved_at || 0)) < 600);
    if (!show) { banner.hidden = true; return; }
    const st = STATUS[o.status];
    banner.hidden = false;
    banner.className = `sos-status ${st.mineCls}`;
    banner.innerHTML = `<span><strong>SOS</strong> · ${esc(st.mine)}</span>${o.status === 'resolved' ? '<button type="button" class="sos-status-x" aria-label="알림 닫기">✕</button>' : ''}`;
    const x = $('.sos-status-x', banner);
    if (x) x.addEventListener('click', () => { S.dismissedResolved = o.id; banner.hidden = true; });
  }

  function onOwnPoll(sos) {
    const prev = S.own;
    S.own = sos;
    if (sos && prev && prev.id === sos.id && prev.status !== sos.status) {
      toast(`긴급 요청 상태: ${STATUS[sos.status].mine}`, sos.status === 'resolved' ? 'info' : 'warn');
      const line = $('#sos-mine-line');
      if (line && dlg.open) { line.className = `sos-mine ${STATUS[sos.status].mineCls}`; line.textContent = `관리자 응답: ${STATUS[sos.status].mine}`; }
    }
    paintBanner();
  }

  // ------------------------------------------------------------ 관리자 화면
  const aroot = $('#sos-admin-root');
  const coordText = (r) => (r.lat == null ? '현재 위치 확인 불가' : `위도 ${r.lat.toFixed(5)}, 경도 ${r.lng.toFixed(5)}`);

  function paintAdmin(list) {
    const json = JSON.stringify(list);
    if (json === S.adminJson) return;                 // 바뀐 게 없으면 다시 그리지 않음 (입력·포커스 유지)
    S.adminJson = json;
    const live = list.filter((r) => r.status !== 'resolved');
    if (!list.length) { aroot.innerHTML = ''; return; }
    aroot.innerHTML = `
      <section class="sos-admin ${live.length ? 'sos-admin-live' : ''}" aria-label="긴급 요청">
        <h2 class="sos-admin-h">${live.length ? '🚨 긴급상황 발생' : '긴급 요청 기록'}</h2>
        <ul class="sos-admin-list">${list.map((r) => {
    const st = STATUS[r.status];
    const next = r.status === 'unconfirmed' ? ['responding', '대응 시작'] : (r.status === 'responding' ? ['resolved', '처리 완료로 바꾸기'] : null);
    return `<li class="sos-admin-item ${st.cls}" data-id="${r.id}">
            <p class="item-main"><strong>${r.status === 'resolved' ? '' : '긴급상황 발생 · '}${esc(r.student_name)}</strong>
              <span class="sos-badge ${st.cls}">${st.label}</span></p>
            <p class="item-sub">발생 ${when(r.created_at)} · ${coordText(r)} · 보호자 정보 ${r.contact_registered ? '등록됨' : '없음'}</p>
            <div class="sos-admin-actions">
              <button type="button" class="btn btn-ghost" data-sosmap="${r.id}" ${r.lat == null ? 'disabled' : ''}>지도에서 위치 확인</button>
              ${next ? `<button type="button" class="btn btn-primary" data-sosnext="${r.id}" data-to="${next[0]}">${next[1]}</button>` : ''}
            </div></li>`;
  }).join('')}</ul></section>`;
    S.adminList = list;
  }

  aroot.addEventListener('click', async (e) => {
    const m = e.target.closest('[data-sosmap]');
    if (m) return openSosMap(Number(m.dataset.sosmap));
    const n = e.target.closest('[data-sosnext]');
    if (!n) return;
    n.disabled = true;
    try {
      const r = await call('POST', `/api/admin/sos/${n.dataset.sosnext}/status`, { status: n.dataset.to });
      S.adminJson = '';
      paintAdmin(r.sos);
    } catch (ex) { toast(ex.error || '상태를 바꾸지 못했어요.', 'error'); n.disabled = false; }
  });

  async function openSosMap(id) {
    const r = (S.adminList || []).find((x) => x.id === id);
    if (!r || r.lat == null || !window.L) return;
    const d = $('#dlg-sosmap');
    d.showModal();
    if (!S.sosMap) {
      let cfg = {};
      try { cfg = await M.api('GET', '/api/config'); } catch { /* 기본값 */ }
      S.sosMap = L.map('sosmap', { zoomControl: true });
      L.tileLayer(cfg.tile_url || 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19, attribution: cfg.tile_attribution || '&copy; OpenStreetMap' }).addTo(S.sosMap);
    }
    if (S.sosMarker) S.sosMarker.remove();
    S.sosMarker = L.marker([r.lat, r.lng]).addTo(S.sosMap);
    S.sosMap.setView([r.lat, r.lng], 18);
    setTimeout(() => S.sosMap.invalidateSize(), 50);
  }
  $('#btn-sosmap-close').addEventListener('click', () => $('#dlg-sosmap').close());

  function onAdminPoll(list) {
    paintAdmin(list);
    const fresh = list.filter((r) => r.status === 'unconfirmed' && !S.adminSeen.has(r.id));
    list.forEach((r) => S.adminSeen.add(r.id));
    if (!S.adminFirst && fresh.length) toast('🚨 새 긴급 요청이 들어왔어요. 관리자 탭을 확인해 주세요.', 'error');
    S.adminFirst = false;
  }

  document.addEventListener('moduro:poll', (e) => {
    const res = e.detail;
    S.serverTime = res.server_time;
    if (S.isRequester) onOwnPoll(res.sos);
    if (res.admin_sos) onAdminPoll(res.admin_sos);
  });

  // ------------------------------------------------------------ 연결
  btn.addEventListener('click', startCount);

  document.addEventListener('moduro:main', async (e) => {
    const u = e.detail || M.user;
    S.isRequester = !!u && u.role === 'requester';
    btn.hidden = !S.isRequester;
    S.adminFirst = true;
    if (!S.isRequester) return;
    await loadContact();
    paintProfileContact();
    if (!S.contact && !cdlg.open) openContact();          // 비상연락처가 없는 요구자에게 등록을 권유
  });

  document.addEventListener('moduro:logout', () => {
    clearInterval(S.timer); S.timer = null;
    S.phase = 'idle'; S.isRequester = false; S.contact = null; S.own = null; S.dismissedResolved = null;
    S.adminJson = ''; S.adminSeen = new Set(); S.adminFirst = true;
    btn.hidden = true; banner.hidden = true; aroot.innerHTML = '';
    ['#dlg-sos', '#dlg-contact', '#dlg-sosmap'].forEach((s) => { const d = $(s); if (d.open) d.close(); });
  });
})();
