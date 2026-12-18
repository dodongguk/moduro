/* 모두로(MODURO) 2단계 — 지도(Leaflet/OSM)와 동행 매칭.
   서버와는 3초마다 /api/poll 로 최신 상태를 주고받는다(다른 기기 사이 알림도 이것으로 전달). */
(() => {
  'use strict';
  const M = window.Moduro;
  if (!M) return;

  const POLL_MS = 3000;
  const LOCATION_PUSH_MS = 5000;
  const CAMPUS = [37.5585, 126.9995];          // 동국대 서울캠퍼스 (facilities.json 좌표 중심)
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const st = {
    running: false, timer: null, inflight: false,
    poll: null,                 // 마지막 /api/poll 응답
    offset: 0,                  // 서버시각 - 브라우저시각 (초)
    consent: false, watchId: null, myPos: null, lastPush: 0,
    dismissed: new Set(),       // 이번 화면에서 응답한 요청 (서버 반영 전 다시 뜨지 않게)
    confirmShownFor: null, formOpen: false,
    map: null, layers: {}, meMarker: null, meCircle: null, partnerMarker: null, partnerFor: null,
  };

  // ------------------------------------------------------------ 공통 표시 도구
  function toast(msg, kind = 'info') {
    const box = $('#toasts');
    const el = document.createElement('div');
    el.className = `toast toast-${kind}`;
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => el.remove(), 7000);
  }
  const birthText = (y) => (y ? `${y}년생` : '미입력');
  const distanceText = (m) => (m == null ? '거리를 알 수 없어요' : (m >= 1000 ? `약 ${(m / 1000).toFixed(1)}km` : `약 ${m}m`));
  function durationText(sec) {
    sec = Math.max(0, Math.floor(sec));
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return h ? `${h}시간 ${m}분 ${s}초` : (m ? `${m}분 ${s}초` : `${s}초`);
  }
  const clock = (sec) => {
    sec = Math.max(0, Math.floor(sec));
    const p = (n) => String(n).padStart(2, '0');
    return `${p(Math.floor(sec / 3600))}:${p(Math.floor((sec % 3600) / 60))}:${p(sec % 60)}`;
  };
  const serverNow = () => Date.now() / 1000 + st.offset;

  M.toast = toast;                       // board.js 등 다른 화면에서도 같은 알림을 쓴다
  // 누적 동행시간 글자: 1분 미만 / N분 / N시간 M분 (숫자는 서버 값만 받아서 표시)
  M.companionTime = (sec) => {
    const mins = Math.floor((Number(sec) || 0) / 60);
    if (mins < 1) return '1분 미만';
    return mins < 60 ? `${mins}분` : `${Math.floor(mins / 60)}시간 ${mins % 60}분`;
  };

  async function call(method, url, body) {
    try {
      return await M.api(method, url, body);
    } catch (err) {
      if (err.status === 401) { M.sessionExpired(); }
      throw err;
    }
  }

  // ------------------------------------------------------------ 지도
  async function initMap() {
    if (st.map) { st.map.invalidateSize(); return; }
    if (!window.L) {
      $('#map').innerHTML = '<p class="map-fallback">지도를 불러오지 못했어요. 인터넷 연결을 확인해 주세요.</p>';
      return;
    }
    if (st.mapStarting) return;
    st.mapStarting = true;
    // 타일 주소는 서버 설정(MODURO_TILE_URL)에서 받음. referrerPolicy는 일부러 지정하지 않음(페이지 정책을 따라 Referer가 가야 OSM이 허용)
    let cfg = {};
    try { cfg = await M.api('GET', '/api/config'); } catch { /* 기본값 사용 */ }
    st.map = L.map('map', { zoomControl: true, keyboard: true }).setView(CAMPUS, 17);
    L.tileLayer(cfg.tile_url || 'https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: cfg.tile_attribution || '&copy; OpenStreetMap',
    }).addTo(st.map);
    loadFacilities();
    // 3D 지도(static/map3d.js)가 지도와 시설 겹을 쓸 수 있게 알려 준다
    M.getMap = () => st.map;
    M.getLayers = () => st.layers;
    document.dispatchEvent(new CustomEvent('moduro:map-ready'));
  }

  async function loadFacilities() {
    let data;
    try { data = await M.api('GET', '/api/facilities'); } catch { return; }
    const bounds = [];
    for (const layer of data.layers || []) {
      const group = L.layerGroup();
      for (const it of layer.items || []) {
        const popup = `<strong>${esc(it.name)}</strong><br>${esc(it.description || '')}`;
        if (layer.kind === 'line' && it.points?.length) {
          L.polyline(it.points, { color: layer.color, weight: 6, opacity: 0.9, dashArray: layer.dash || null })
            .bindPopup(popup).bindTooltip(esc(it.name)).addTo(group);
          bounds.push(...it.points);
        } else if (layer.kind === 'point') {
          L.marker([it.lat, it.lng], {
            icon: L.divIcon({ className: 'fac-icon', html: `<span>${esc(layer.emoji || '●')}</span>`, iconSize: [30, 30] }),
            title: it.name, alt: it.name, keyboard: true,
          }).bindPopup(popup).addTo(group);
          bounds.push([it.lat, it.lng]);
        }
      }
      st.layers[layer.id] = group;
      const btn = document.querySelector(`.layer-toggle[data-layer="${layer.id}"]`);
      if (!btn || btn.getAttribute('aria-pressed') === 'true') group.addTo(st.map);
    }
    if (bounds.length) st.map.fitBounds(bounds, { padding: [20, 20], maxZoom: 18 });
  }

  document.querySelectorAll('.layer-toggle').forEach((btn) => {
    btn.addEventListener('click', () => {
      const on = btn.getAttribute('aria-pressed') !== 'true';
      btn.setAttribute('aria-pressed', String(on));
      const g = st.layers[btn.dataset.layer];
      if (g && st.map) { if (on) g.addTo(st.map); else g.remove(); }
    });
  });

  function drawMe() {
    if (!st.map || !st.myPos) return;
    const ll = [st.myPos.lat, st.myPos.lng];
    if (!st.meMarker) {
      st.meMarker = L.circleMarker(ll, { radius: 9, color: '#fff', weight: 3, fillColor: '#1565c0', fillOpacity: 1 })
        .bindTooltip('내 위치').addTo(st.map);
      st.meCircle = L.circle(ll, { radius: st.myPos.accuracy || 20, color: '#1565c0', weight: 1, fillOpacity: 0.08 }).addTo(st.map);
    } else {
      st.meMarker.setLatLng(ll);
      st.meCircle.setLatLng(ll).setRadius(st.myPos.accuracy || 20);
    }
  }

  function drawPartner(cur) {
    const loc = cur && cur.partner_location;
    if (!st.map || !loc || !cur.partner) {
      if (st.partnerMarker) { st.partnerMarker.remove(); st.partnerMarker = null; }
      return;
    }
    const ll = [loc.lat, loc.lng];
    const label = cur.my_role === 'requester' ? '동행자' : '동행 요구자';
    if (!st.partnerMarker || st.partnerFor !== cur.id) {
      if (st.partnerMarker) st.partnerMarker.remove();
      st.partnerMarker = L.marker(ll, {
        icon: L.divIcon({ className: 'partner-icon', html: `<img src="${M.avatarSrc(cur.partner.avatar)}" alt="">`, iconSize: [44, 58], iconAnchor: [22, 58] }),
        title: `${label} ${cur.partner.nickname || ''} 위치`, alt: `${label} 위치`, keyboard: true,
      }).bindTooltip(`${label} ${esc(cur.partner.nickname || '')}`).addTo(st.map);
      st.partnerFor = cur.id;
      st.map.panTo(ll);
    } else {
      st.partnerMarker.setLatLng(ll);
    }
  }

  // ------------------------------------------------------------ 위치 (동의한 경우만)
  const chk = $('#chk-location');
  try { st.consent = localStorage.getItem('moduro.locationConsent') === '1'; } catch { /* 저장소 막힘 */ }
  chk.checked = st.consent;

  function startWatch() {
    if (!('geolocation' in navigator)) { toast('이 브라우저는 위치 기능을 지원하지 않아요.', 'error'); return; }
    if (st.watchId != null) return;
    st.watchId = navigator.geolocation.watchPosition((p) => {
      st.myPos = { lat: p.coords.latitude, lng: p.coords.longitude, accuracy: p.coords.accuracy };
      drawMe();
      pushLocation(false);
    }, (err) => {
      toast(err.code === 1 ? '위치 권한이 꺼져 있어요. 브라우저 설정에서 허용해 주세요.' : '위치를 가져올 수 없어요.', 'error');
    }, { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 });
  }
  function stopWatch() {
    if (st.watchId != null) navigator.geolocation.clearWatch(st.watchId);
    st.watchId = null;
    st.myPos = null;
    if (st.meMarker) { st.meMarker.remove(); st.meCircle.remove(); st.meMarker = st.meCircle = null; }
  }
  chk.addEventListener('change', () => {
    st.consent = chk.checked;
    try { localStorage.setItem('moduro.locationConsent', st.consent ? '1' : '0'); } catch { /* 무시 */ }
    if (st.consent) startWatch(); else stopWatch();
    render();
  });
  $('#btn-locate').addEventListener('click', () => {
    if (!st.consent) { chk.focus(); toast('내 위치를 보려면 먼저 "위치 사용에 동의해요"를 체크해 주세요.'); return; }
    startWatch();
    if (st.myPos && st.map) st.map.setView([st.myPos.lat, st.myPos.lng], 18);
    else toast('위치를 찾는 중이에요…');
  });

  async function pushLocation(force) {
    const cur = st.poll && st.poll.current;
    if (!st.consent || !st.myPos || !cur) return;
    const wanted = ['confirmed', 'active'].includes(cur.status)
      || (cur.my_role === 'requester' && ['open', 'helper_accepted'].includes(cur.status));
    if (!wanted) return;
    if (!force && Date.now() - st.lastPush < LOCATION_PUSH_MS) return;
    st.lastPush = Date.now();
    try { await call('POST', '/api/location', st.myPos); } catch { /* 다음에 다시 */ }
  }

  // ------------------------------------------------------------ 폴링
  async function tick() {
    if (!st.running || st.inflight) return;
    st.inflight = true;
    try {
      const q = st.consent && st.myPos ? `?lat=${st.myPos.lat}&lng=${st.myPos.lng}` : '';
      const res = await call('GET', `/api/poll${q}`);
      st.offset = res.server_time - Date.now() / 1000;
      const prev = st.poll && st.poll.current;
      st.poll = res;
      document.dispatchEvent(new CustomEvent('moduro:poll', { detail: res }));     // sos.js 등이 같은 폴링을 재사용
      for (const n of res.notices) toast(n.message, n.type === 'expired' || n.type.endsWith('declined') || n.type.endsWith('cancelled') ? 'warn' : 'info');
      if (prev && (!res.current || prev.id !== res.current.id)) { st.formOpen = false; st.confirmShownFor = null; }
      render();
      syncDialogs();
      drawPartner(res.current);
      pushLocation(false);
    } catch (err) {
      if (err.status !== 401) $('#companion-body').dataset.offline = '1';
    } finally {
      st.inflight = false;
    }
  }

  function start() {
    if (st.running) return;
    st.running = true;
    if (st.consent) startWatch();
    tick();
    st.timer = setInterval(tick, POLL_MS);
    st.clock = setInterval(updateClock, 1000);
  }
  function stop() {
    st.running = false;
    clearInterval(st.timer);
    clearInterval(st.clock);
    stopWatch();
    st.poll = null;
    st.dismissed.clear();
    st.confirmShownFor = null;
    st.lastStatusKey = null;
    st.formOpen = false;
    setCard(false);
    $('#companion-body').innerHTML = '';
    delete $('#companion-body').dataset.key;
    ['#dlg-incoming', '#dlg-confirm'].forEach((s) => { if ($(s).open) $(s).close(); });
    if (st.partnerMarker) { st.partnerMarker.remove(); st.partnerMarker = null; }
  }

  // ------------------------------------------------------------ 동행 카드 (상태별 화면)
  function render() {
    const body = $('#companion-body');
    const user = M.user;
    if (!user) return;
    delete body.dataset.offline;
    const p = st.poll;
    const cur = p && p.current;
    const complete = p ? p.profile_complete : user.profile_complete;
    const isReq = user.role === 'requester';
    let html = '';

    if (!complete) {
      const labels = { nickname: '닉네임', department: '학과', student_id: '학번', birth_year: '출생연도', mbti: 'MBTI', avatar: '프로필 사진' };
      const prof = user.profile || {};
      const empty = Object.keys(labels).filter((k) => prof[k] == null || prof[k] === '').map((k) => labels[k]);
      html = `<p class="cc-msg">동행을 쓰려면 <strong>프로필부터 등록해 주세요.</strong></p>
              ${empty.length ? `<p class="help">비어 있는 항목: ${empty.join(', ')}</p>` : ''}
              <button type="button" class="btn btn-primary btn-block" data-act="profile">프로필 열기</button>`;
    } else if (!cur) {
      if (isReq) {
        html = st.formOpen ? `
          <form id="form-request" novalidate>
            <div class="field">
              <label for="req-note">필요한 도움</label>
              <textarea id="req-note" name="note" rows="3" maxlength="300" required
                placeholder="예: 본관에서 중앙도서관까지 이동하는 걸 도와주세요."></textarea>
            </div>
            <p class="help">${st.consent ? (st.myPos ? '✅ 내 현재 위치가 함께 저장돼요. 동행자에게는 거리만 보여요.' : '위치를 찾는 중이에요. 찾으면 함께 저장돼요.')
                : '위치 사용에 동의하지 않아서 위치 없이 요청돼요. 동행자에게는 "거리를 알 수 없어요"로 보여요.'}</p>
            <p class="form-error" role="alert"></p>
            <button type="submit" class="btn btn-primary btn-block">요청하기</button>
            <button type="button" class="btn btn-ghost btn-block" data-act="close-form">닫기</button>
          </form>`
          : `<p class="cc-msg">이동할 때 함께 가 줄 동행자를 찾아 드려요.</p>
             <button type="button" class="btn btn-primary btn-block btn-big" data-act="open-form">동행 요청하기</button>`;
      } else {
        const n = p ? p.incoming.length : 0;
        html = `<p class="cc-msg">🔔 새 동행 요청을 기다리고 있어요.</p>
                <p class="help">요청이 오면 화면 가운데에 알림이 떠요. ${n ? `지금 대기 중인 요청 ${n}건` : ''}</p>`;
      }
    } else {
      const partner = cur.partner;
      const who = partner ? esc(partner.nickname || '익명') : '';
      const mini = partner ? `<div class="cc-partner"><img class="avatar" src="${M.avatarSrc(partner.avatar)}" alt="">
          <span><strong>${who}</strong><br>${esc(partner.department || '')} · ${birthText(partner.birth_year)} · ${esc(partner.mbti || '')}</span></div>` : '';
      const note = `<blockquote class="help-note">${esc(cur.note)}</blockquote>`;
      const shareMsg = st.consent ? '' : '<p class="help">⚠️ 위치 사용에 동의하면 서로의 위치를 지도에서 볼 수 있어요.</p>';
      switch (cur.status) {
        case 'open':
          html = `<p class="cc-msg">🔎 동행자를 찾고 있어요. <span class="cc-left" data-expires="${cur.expires_at}"></span></p>${note}
                  <button type="button" class="btn btn-secondary btn-block" data-act="cancel">요청 취소</button>`;
          break;
        case 'helper_accepted':
          html = isReq
            ? `<p class="cc-msg">🙌 동행자가 수락했어요. 확인해 주세요.</p>${mini}
               <button type="button" class="btn btn-primary btn-block" data-act="show-confirm">확인하기</button>
               <button type="button" class="btn btn-ghost btn-block" data-act="cancel">요청 취소</button>`
            : `<p class="cc-msg">⏳ 동행 요구자의 최종 확인을 기다리고 있어요.</p>${mini}${note}
               <button type="button" class="btn btn-ghost btn-block" data-act="cancel">수락 취소</button>`;
          break;
        case 'confirmed':
          html = isReq
            ? `<p class="cc-msg">✅ 매칭이 확정됐어요! 만나면 동행자가 '동행 시작'을 눌러요.</p>${mini}${shareMsg}
               <button type="button" class="btn btn-ghost btn-block" data-act="cancel">매칭 취소</button>`
            : `<p class="cc-msg">✅ 매칭이 확정됐어요! 동행 요구자를 만나면 눌러 주세요.</p>${mini}${note}${shareMsg}
               <button type="button" class="btn btn-primary btn-block btn-big" data-act="start">동행 시작</button>
               <button type="button" class="btn btn-ghost btn-block" data-act="cancel">매칭 취소</button>`;
          break;
        case 'active':
          html = `<p class="cc-msg">🚶 동행 중이에요</p>${mini}
                  <p class="cc-timer" aria-label="지금까지 걸린 시간"><span class="cc-elapsed" data-started="${cur.started_at}">00:00:00</span></p>
                  ${shareMsg}
                  <button type="button" class="btn btn-primary btn-block btn-big" data-act="end">동행 종료</button>`;
          break;
        default:
          html = '';
      }
    }

    // 지도 오른쪽 아래 동행 버튼: 지금 상태를 글자로 보여 주고, 해야 할 일이 있으면 눈에 띄게 함
    const fab = $('#companion-fab');
    let label = '🤝 동행', attn = false, mode = '';
    // 프로필이 덜 채워졌어도 버튼 글자는 '동행' 그대로 (프로필 안내는 카드 안에서만, 다 채우면 사라짐)
    if (!complete) label = '🤝 동행';
    else if (!cur) label = isReq ? '동행 요청하기' : (p && p.incoming.length ? '🔔 새 요청 보기' : '동행 대기 중');
    else if (cur.status === 'open') label = '🔎 동행자 찾는 중';
    else if (cur.status === 'helper_accepted') { label = isReq ? '🙌 동행자 확인하기' : '⏳ 확인 기다리는 중'; attn = isReq; }
    else if (cur.status === 'confirmed') { label = isReq ? '✅ 매칭됨' : '🚶 동행 시작하기'; attn = !isReq; }
    else if (cur.status === 'active') { label = '🚶 동행 중'; mode = 'active'; }
    fab.dataset.mode = mode; fab.dataset.label = label;
    fab.textContent = label;
    fab.classList.toggle('fab-attn', attn);
    // 상태가 바뀌면(처음 열 때 이미 진행 중인 매칭이 있는 경우 포함) 카드를 자동으로 펼침
    const statusKey = cur ? `${cur.id}:${cur.status}` : 'none';
    if (statusKey !== st.lastStatusKey) {
      st.lastStatusKey = statusKey;
      if (cur) setCard(true);
    }

    // 입력 중인 폼은 3초마다 다시 그리지 않음 (입력값 보존)
    const key = `${complete}|${JSON.stringify(user.profile || {})}|${cur ? cur.id + cur.status + (cur.partner ? 1 : 0) : 'none'}|${st.formOpen}|${st.consent}|${!!st.myPos}|${p ? p.incoming.length : 0}`;
    if (body.dataset.key === key) { updateClock(); return; }
    const hadFocus = body.contains(document.activeElement);
    body.dataset.key = key;
    body.innerHTML = html;
    updateClock();
    if (hadFocus) { const f = body.querySelector('textarea, button'); if (f) f.focus(); }
    const form = $('#form-request');
    if (form) form.addEventListener('submit', submitRequest);
  }

  function updateClock() {
    const left = document.querySelector('.cc-left');
    if (left) {
      const s = Number(left.dataset.expires) - serverNow();
      left.textContent = s > 0 ? `(남은 시간 ${Math.floor(s / 60)}분 ${Math.floor(s % 60)}초)` : '';
    }
    const el = document.querySelector('.cc-elapsed');
    if (el) {
      el.textContent = clock(serverNow() - Number(el.dataset.started));   // 서버에 저장된 시작 시각 기준
      const fab = $('#companion-fab');
      if (fab.dataset.mode === 'active') fab.textContent = `🚶 동행 중 ${el.textContent}`;
    }
  }

  function setCard(open) {
    st.cardOpen = open;
    $('#companion').hidden = !open;
    $('#companion-fab').setAttribute('aria-expanded', String(open));
  }
  $('#companion-fab').addEventListener('click', () => {
    if (st.cardOpen) return setCard(false);
    const user = M.user;
    const complete = st.poll ? st.poll.profile_complete : user && user.profile_complete;
    const cur = st.poll && st.poll.current;
    if (user && user.role === 'requester' && complete && !cur) st.formOpen = true;   // 바로 요청 입력칸이 열림
    st.lastRenderKey = null;
    render();
    setCard(true);
    const f = $('#req-note') || $('#companion-body button');
    if (f) f.focus();
  });
  $('#btn-companion-close').addEventListener('click', () => { setCard(false); $('#companion-fab').focus(); });

  $('#companion-body').addEventListener('click', async (e) => {
    const btn = e.target.closest('[data-act]');
    if (!btn) return;
    const cur = st.poll && st.poll.current;
    const act = btn.dataset.act;
    if (act === 'profile') return M.openProfile(btn);
    if (act === 'open-form') { st.formOpen = true; render(); $('#req-note')?.focus(); return; }
    if (act === 'close-form') { st.formOpen = false; render(); return; }
    if (act === 'show-confirm') { st.confirmShownFor = null; syncDialogs(); return; }
    if (!cur) return;
    const urls = { cancel: '/api/companion/cancel', start: '/api/companion/start', end: '/api/companion/end' };
    if (act === 'end' && !confirm('동행을 종료할까요?')) return;
    if (act === 'cancel' && !confirm(cur.status === 'open' ? '요청을 취소할까요?' : '매칭을 취소할까요?')) return;
    btn.disabled = true;
    try {
      const res = await call('POST', urls[act], { request_id: cur.id });
      if (act === 'end') toast(`동행을 마쳤어요. 걸린 시간: ${durationText(res.request.duration_sec)}`);
      if (act === 'start') toast('동행을 시작했어요. 안전하게 이동하세요!');
      if (act === 'cancel') toast('취소했어요.');
    } catch (err) {
      toast(err.error, 'error');
    }
    await refreshNow();
  });

  async function submitRequest(e) {
    e.preventDefault();
    const form = e.currentTarget;
    const err = $('.form-error', form);
    err.textContent = '';
    const note = form.note.value.trim();
    if (note.length < 5) { err.textContent = '필요한 도움을 조금 더 자세히 적어 주세요. (5자 이상)'; form.note.focus(); return; }
    const body = { note };
    if (st.consent && st.myPos) { body.lat = st.myPos.lat; body.lng = st.myPos.lng; }
    const btn = $('button[type=submit]', form);
    btn.disabled = true;
    try {
      await call('POST', '/api/companion/request', body);
      st.formOpen = false;
      toast('요청을 올렸어요. 동행자를 찾는 중이에요.');
      await refreshNow();
    } catch (ex) {
      err.textContent = ex.error;
      btn.disabled = false;
    }
  }

  async function refreshNow() { st.inflight = false; await tick(); }

  // ------------------------------------------------------------ 80% 알림창
  const dIn = $('#dlg-incoming');
  const dCf = $('#dlg-confirm');
  let incomingItem = null;

  function fillPerson(prefix, p) {
    $(`#${prefix}-avatar`).src = M.avatarSrc(p.avatar);
    $(`#${prefix}-avatar`).alt = `${p.nickname || '익명'}의 프로필 사진`;
    $(`#${prefix}-nickname`).textContent = p.nickname || '익명';
    $(`#${prefix}-department`).textContent = p.department || '미입력';
    $(`#${prefix}-birth`).textContent = birthText(p.birth_year);
    $(`#${prefix}-mbti`).textContent = p.mbti || '미입력';
  }

  function syncDialogs() {
    const p = st.poll;
    if (!p || !M.user) return;
    // 동행자: 새 요청
    if (M.user.role === 'companion') {
      const items = p.current ? [] : p.incoming.filter((i) => !st.dismissed.has(i.id));
      if (dIn.open) {
        const still = items.find((i) => incomingItem && i.id === incomingItem.id);
        if (!still) { dIn.close(); incomingItem = null; }
        else $('#incoming-distance').textContent = distanceText(still.distance_m);   // 거리 갱신
      }
      if (!dIn.open && items.length && !dCf.open && !document.querySelector('#dlg-profile[open]')) {
        incomingItem = items[0];
        fillPerson('incoming', incomingItem.requester);
        $('#incoming-distance').textContent = distanceText(incomingItem.distance_m);
        $('#incoming-note').textContent = incomingItem.note;
        $('.form-error', dIn).textContent = '';
        dIn.showModal();
        $('#btn-incoming-accept').focus();
      }
    }
    // 요구자: 동행자가 수락함 → 최종 확인
    const cur = p.current;
    if (cur && cur.my_role === 'requester' && cur.status === 'helper_accepted' && cur.partner) {
      if (!dCf.open && st.confirmShownFor !== cur.id && !document.querySelector('#dlg-profile[open]')) {
        st.confirmShownFor = cur.id;
        fillPerson('confirm', cur.partner);
        $('.form-error', dCf).textContent = '';
        dCf.showModal();
        $('#btn-confirm-accept').focus();
      }
    } else if (dCf.open) {
      dCf.close();
    }
  }

  async function respond(accept) {
    if (!incomingItem) return;
    const id = incomingItem.id;
    const buttons = dIn.querySelectorAll('button');
    buttons.forEach((b) => { b.disabled = true; });
    try {
      await call('POST', '/api/companion/respond', { request_id: id, accept });
      st.dismissed.add(id);
      dIn.close();
      incomingItem = null;
      toast(accept ? '수락했어요. 동행 요구자의 최종 확인을 기다려요.' : '거절했어요. 이 요청은 다시 보이지 않아요.');
    } catch (err) {
      if (err.status === 409) { st.dismissed.add(id); dIn.close(); incomingItem = null; toast(err.error, 'warn'); }
      else $('.form-error', dIn).textContent = err.error;
    } finally {
      buttons.forEach((b) => { b.disabled = false; });
    }
    await refreshNow();
  }
  $('#btn-incoming-accept').addEventListener('click', () => respond(true));
  $('#btn-incoming-decline').addEventListener('click', () => respond(false));
  // Esc로 닫으면 응답 없이 넘어가지 않도록 막음 (수락/거절 중 골라야 함)
  dIn.addEventListener('cancel', (e) => e.preventDefault());

  async function confirmMatch(accept) {
    const cur = st.poll && st.poll.current;
    if (!cur) return;
    const buttons = dCf.querySelectorAll('button');
    buttons.forEach((b) => { b.disabled = true; });
    try {
      await call('POST', '/api/companion/confirm', { request_id: cur.id, accept });
      dCf.close();
      toast(accept ? '매칭이 확정됐어요! 동행자의 위치를 지도에서 볼 수 있어요.' : '거절했어요. 동행자에게 알렸어요.');
    } catch (err) {
      $('.form-error', dCf).textContent = err.error;
    } finally {
      buttons.forEach((b) => { b.disabled = false; });
    }
    await refreshNow();
  }
  $('#btn-confirm-accept').addEventListener('click', () => confirmMatch(true));
  $('#btn-confirm-decline').addEventListener('click', () => confirmMatch(false));
  dCf.addEventListener('cancel', (e) => e.preventDefault());

  // ------------------------------------------------------------ 프로필: 동행 횟수·누적 시간
  document.addEventListener('moduro:profile-open', async () => {
    const el = $('#profile-stats');
    el.textContent = '';
    try {
      const u = (await call('GET', '/api/me')).user;      // 누적 값은 서버가 계산한 것만 보여 줌
      el.textContent = u.companion_count
        ? `동행 ${u.companion_count}회 · 누적 동행시간 ${M.companionTime(u.total_companion_sec)}` : '아직 동행 기록이 없어요';
    } catch { /* 표시 생략 */ }
  });

  // ------------------------------------------------------------ 연결
  document.addEventListener('moduro:main', () => { start(); requestAnimationFrame(initMap); });
  document.addEventListener('moduro:logout', stop);
  document.addEventListener('moduro:user-updated', () => { if (st.poll) st.poll.profile_complete = M.user.profile_complete; render(); refreshNow(); });
  document.addEventListener('moduro:tab', (e) => { if (e.detail === 'map') requestAnimationFrame(initMap); });
  // app.js가 먼저 로그인 상태로 메인을 연 경우
  if (M.user && !$('#view-main').hidden) { start(); requestAnimationFrame(initMap); }
})();
