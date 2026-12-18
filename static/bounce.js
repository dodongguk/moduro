/* 모두로(MODURO) — 버튼을 누르면 살짝 눌렸다가 통통 튀어 오르는 효과.
   '동작 줄이기' 설정을 켠 기기에서는 효과를 쓰지 않는다. 마우스, 터치, 키보드(Enter/Space) 모두 같다. */
(() => {
  'use strict';
  const mq = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  const SELECTOR = 'button, [role="button"], [role="tab"], summary, .chip, label.avatar-option';
  document.addEventListener('click', (e) => {
    if (mq && mq.matches) return;
    const el = e.target.closest && e.target.closest(SELECTOR);
    if (!el || el.disabled || el.getAttribute('aria-disabled') === 'true') return;
    el.classList.remove('bounce');
    void el.offsetWidth;                       // 연속으로 눌러도 처음부터 다시 재생
    el.classList.add('bounce');
    el.addEventListener('animationend', () => el.classList.remove('bounce'), { once: true });
  }, true);
})();