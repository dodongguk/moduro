/* 모두로 — 관리자 탭의 '사용자 관리': 관리자 지정·해제 (권한 확인은 서버가 직접 한다) */
(() => {
  'use strict';
  const M = window.Moduro;
  if (!M) return;
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const root = $('#user-admin-root');
  const ROLE = { requester: '도움 요청', companion: '동행자' };
  let q = '';

  async function load(keepFocus) {
    let res;
    try { res = await M.api('GET', `/api/admin/users?q=${encodeURIComponent(q)}`); } catch (e) {
      if (e.status === 401) return M.sessionExpired();
      if (M.toast) M.toast(e.error || '사용자 목록을 불러오지 못했어요.', 'error');
      return;
    }
    const me = M.user && M.user.id;
    root.innerHTML = `
      <section class="user-admin" aria-labelledby="ua-title">
        <h2 id="ua-title">사용자 관리</h2>
        <form class="user-admin-search" role="search">
          <label for="ua-q" class="visually-hidden">닉네임 또는 아이디 검색</label>
          <input id="ua-q" type="search" maxlength="50" placeholder="닉네임 또는 아이디로 검색" value="${esc(q)}">
          <button type="submit" class="btn btn-primary">검색</button>
        </form>
        ${res.users.length ? '' : '<p class="empty">조건에 맞는 사용자가 없어요.</p>'}
        ${res.users.length ? `<div class="user-admin-wrap"><table class="user-admin-table">
          <caption class="visually-hidden">사용자별 누적 동행 기록과 관리자 권한</caption>
          <thead><tr><th scope="col">사용자</th><th scope="col">역할</th><th scope="col" class="num">동행횟수</th><th scope="col" class="num">동행시간</th><th scope="col">권한</th></tr></thead>
          <tbody>${res.users.map((u) => `
            <tr>
              <th scope="row"><strong>${esc(u.nickname || '(닉네임 없음)')}</strong> <span class="help">@${esc(u.username)}</span>
                ${u.is_admin ? '<span class="user-admin-badge">관리자</span>' : ''}</th>
              <td>${esc(ROLE[u.role] || '역할 미정')}</td>
              <td class="num">${u.companion_count ? `${u.companion_count}회` : '-'}</td>
              <td class="num">${u.companion_count ? esc(M.companionTime(u.total_companion_sec)) : '-'}</td>
              <td>${u.is_admin
    ? `<button type="button" class="btn btn-danger" data-uid="${u.id}" data-to="0" data-name="${esc(u.nickname || u.username)}" ${u.id === me ? 'disabled aria-describedby="ua-self"' : ''}>관리자 해제</button>`
    : `<button type="button" class="btn btn-ghost" data-uid="${u.id}" data-to="1" data-name="${esc(u.nickname || u.username)}">관리자로 지정</button>`}</td>
            </tr>`).join('')}</tbody></table></div>` : ''}
        <p class="help" id="ua-self">자기 자신의 관리자 권한은 해제할 수 없고, 관리자는 항상 1명 이상이어야 해요.</p>
      </section>`;
    if (keepFocus) { const i = $('#ua-q'); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }
  }

  root.addEventListener('submit', (e) => {
    e.preventDefault();
    q = $('#ua-q').value.trim();
    load(true);
  });

  root.addEventListener('click', async (e) => {
    const b = e.target.closest('[data-uid]');
    if (!b) return;
    const grant = b.dataset.to === '1';
    const ok = window.confirm(grant
      ? `"${b.dataset.name}" 님을 관리자로 지정할까요?\n관리자는 제보 답변, 긴급 요청 처리, 사용자 관리를 할 수 있어요.`
      : `"${b.dataset.name}" 님의 관리자 권한을 해제할까요?`);
    if (!ok) return;
    b.disabled = true;
    try {
      await M.api('POST', `/api/admin/users/${b.dataset.uid}/admin`, { admin: grant });
      if (M.toast) M.toast(grant ? '관리자로 지정했어요.' : '관리자 권한을 해제했어요.');
    } catch (ex) {
      if (ex.status === 401) return M.sessionExpired();
      if (M.toast) M.toast(ex.error || '바꾸지 못했어요.', 'error');
    }
    load(false);
  });

  document.addEventListener('moduro:tab', (e) => { if (e.detail === 'admin' && M.user && M.user.is_admin) load(false); });
  document.addEventListener('moduro:logout', () => { root.innerHTML = ''; q = ''; });
})();
