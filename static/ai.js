/* 모두로 4단계 — AI 안내 화면. 질문을 /api/ai/ask 로 보내고, 답변과 참고한 자료(출처)를 보여 준다. */
(() => {
  'use strict';
  const M = window.Moduro;
  if (!M) return;
  const root = document.querySelector('#ai-root');
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const EXAMPLES = ['수업도우미는 어떻게 신청하나요?', '시험 볼 때 받을 수 있는 지원이 있나요?', '장애인차별금지법은 어떤 법이에요?', '센터 전화번호와 위치를 알려 주세요.'];
  let built = false;
  let busy = false;

  function build() {
    root.innerHTML = `
      <h2>AI 안내</h2>
      <p class="lead">동국대학교 장애학생지원센터 자료와 장애인 관련 법령에서 찾아 답해요. 자료에 없는 내용은 지어내지 않고, 참고한 자료를 함께 보여 드려요.</p>
      <p class="help ai-privacy">이름, 학번, 연락처, 건강 정보 같은 개인정보는 입력하지 마세요. 질문은 AI 서비스(OpenRouter)로 전달될 수 있어요.</p>
      <p class="ai-mode" id="ai-mode" role="status"></p>
      <div class="ai-examples" role="group" aria-label="예시 질문">
        ${EXAMPLES.map((q) => `<button type="button" class="chip" data-example="${esc(q)}">${esc(q)}</button>`).join('')}
      </div>
      <div class="ai-log" id="ai-log" role="log" aria-live="polite" aria-label="대화 내용" tabindex="0"></div>
      <form class="ai-form" id="form-ai" novalidate>
        <label class="visually-hidden" for="ai-q">궁금한 내용</label>
        <textarea id="ai-q" rows="2" maxlength="300" placeholder="궁금한 내용을 적어 주세요. (Enter: 보내기, Shift+Enter: 줄바꿈)"></textarea>
        <button type="submit" class="btn btn-primary" id="btn-ai-send">보내기</button>
      </form>
      <p class="form-error" id="ai-error" role="alert"></p>
      <p class="help">이 안내는 참고용이에요. 중요한 내용은 장애학생지원센터에 한 번 더 확인해 주세요.</p>`;
    built = true;
  }

  async function loadStatus() {
    try {
      const s = await M.api('GET', '/api/ai/status');
      document.querySelector('#ai-mode').textContent = !s.available ? '지금은 안내 자료를 불러올 수 없어요.'
        : s.ai ? 'AI가 자료를 읽고 답해요.' : '지금은 AI 연결 없이, 질문과 관련된 자료를 찾아서 보여 드려요.';
    } catch (e) { if (e.status === 401) M.sessionExpired(); }
  }

  function add(kind, html) {
    const log = document.querySelector('#ai-log');
    const el = document.createElement('div');
    el.className = `ai-msg ai-${kind}`;
    el.innerHTML = html;
    log.appendChild(el);
    log.scrollTop = log.scrollHeight;
    return el;
  }

  function sourcesHtml(sources) {
    if (!sources.length) return '';
    return `<div class="ai-sources"><strong>참고한 자료</strong><ol>${sources.map((s) => `
      <li><span class="src-n">[${s.n}]</span>
        ${s.url ? `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title)}<span class="visually-hidden"> (새 창)</span></a>` : esc(s.title)}
        <p class="src-snippet">${esc(s.snippet)}</p></li>`).join('')}</ol></div>`;
  }

  async function ask(question) {
    if (busy) return;
    const err = document.querySelector('#ai-error');
    err.textContent = '';
    question = question.trim();
    if (!question) { err.textContent = '궁금한 내용을 입력해 주세요.'; document.querySelector('#ai-q').focus(); return; }
    busy = true;
    const btn = document.querySelector('#btn-ai-send');
    btn.disabled = true;
    add('user', `<p class="pre">${esc(question)}</p>`);
    const wait = add('bot', '<p>자료를 찾는 중이에요…</p>');
    try {
      const r = await M.api('POST', '/api/ai/ask', { question });
      const tag = r.mode === 'ai' ? '<span class="tag">AI 답변</span>' : r.mode === 'search' ? '<span class="tag">자료 검색 결과</span>' : '<span class="tag tag-none">자료에 없음</span>';
      wait.classList.toggle('ai-none', !r.found);
      wait.innerHTML = `${tag}<p class="pre">${esc(r.answer)}</p>${r.note ? `<p class="help">${esc(r.note)}</p>` : ''}${sourcesHtml(r.sources || [])}`;
      document.querySelector('#ai-q').value = '';
    } catch (e) {
      if (e.status === 401) { M.sessionExpired(); return; }
      wait.classList.add('ai-none');
      wait.innerHTML = `<p>${esc(e.error)}</p>`;
    } finally {
      busy = false;
      btn.disabled = false;
      const log = document.querySelector('#ai-log');
      log.scrollTop = log.scrollHeight;
      document.querySelector('#ai-q').focus();
    }
  }

  root.addEventListener('submit', (e) => { e.preventDefault(); ask(document.querySelector('#ai-q').value); });
  root.addEventListener('click', (e) => {
    const b = e.target.closest('[data-example]');
    if (b) ask(b.dataset.example);
  });
  root.addEventListener('keydown', (e) => {
    if (e.target.id === 'ai-q' && e.key === 'Enter' && !e.shiftKey && !e.isComposing) {   // 한글 조합 중 Enter는 보내지 않음
      e.preventDefault();
      ask(e.target.value);
    }
  });

  document.addEventListener('moduro:tab', (e) => {
    if (e.detail !== 'ai') return;
    if (!built) build();
    loadStatus();
    const h = root.querySelector('h2');
    h.tabIndex = -1;
    h.focus({ preventScroll: true });
  });
  document.addEventListener('moduro:logout', () => { root.innerHTML = ''; built = false; busy = false; });
})();
