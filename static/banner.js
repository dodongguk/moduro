/* 모두로 — 지도 탭 위의 안내 배너(공지사항 / 종강). 2초 보여 주고 0.3초 동안 넘어간다(넘어가는 시간은 style.css의 .promo-slide transition).
   마우스를 올리거나 키보드 초점이 있는 동안 멈춤, '동작 줄이기' 설정이면 처음부터 멈춰 둔다. */
(() => {
  'use strict';
  const root = document.getElementById('promo');
  if (!root) return;
  const slides = [...root.querySelectorAll('.promo-slide')];
  const HOLD_MS = 2000, FADE_MS = 300;
  let idx = 0, timer = null, userPaused = false, hover = false;

  const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduce) userPaused = true;

  function show(i) {
    idx = (i + slides.length) % slides.length;
    slides.forEach((s, n) => {
      s.classList.toggle('is-on', n === idx);
      s.setAttribute('aria-hidden', String(n !== idx));
      if (s.tagName === 'BUTTON') s.tabIndex = n === idx ? 0 : -1;
    });
  }


  function schedule() {
    clearInterval(timer); timer = null;
    if (userPaused || hover || document.hidden) return;
    timer = setInterval(() => show(idx + 1), HOLD_MS + FADE_MS);     // 2초 머문 뒤 0.3초 동안 다음 장으로
  }

  root.addEventListener('mouseenter', () => { hover = true; schedule(); });
  root.addEventListener('mouseleave', () => { hover = false; schedule(); });
  root.addEventListener('focusin', () => { hover = true; schedule(); });
  root.addEventListener('focusout', () => { hover = false; schedule(); });
  document.addEventListener('visibilitychange', schedule);

  // 공지사항 장을 누르면 게시판의 공지사항으로 이동
  root.querySelector('[data-slide="0"]').addEventListener('click', () => {
    document.getElementById('tab-board').click();
    document.dispatchEvent(new CustomEvent('moduro:board-category', { detail: '공지사항' }));
  });

  show(0); schedule();
})();
