/* 모두로(MODURO) — 3D 지도.
   '3D 지도' 버튼을 켜면 경사로·승강기·주의 구간 겹을 끄고, 실내 3D 장면(SuperSplat) 핀을 지도에 보여 준다.
   핀이나 목록 버튼을 누르면 지도 위에 창을 열고 /static/3d/<파일>을 iframe으로 보여 준다.
   장면 목록은 GET /api/scenes3d (data/scenes3d.json). 지도와 시설 겹은 companion.js가 M.getMap / M.getLayers 로 내어 준다. */
(() => {
  'use strict';
  const M = window.Moduro;
  if (!M) return;
  const $ = (s, r = document) => r.querySelector(s);
  const SVGNS = 'http://www.w3.org/2000/svg';

  // 장면 종류별 로고: 승강기(위아래 화살표가 든 문), 계단, 화장실(휠체어), 일반 공간(건물)
  const ICONS = {
    elevator: [{ r: [4, 2, 16, 20, 2] }, 'M12 2v20', 'M7 9l2-2.5L11 9', 'M13 15l2 2.5L17 15'],
    stair: ['M3 21h5v-5h5v-5h5V6h3', 'M3 21V3'],
    restroom: [{ c: [12, 4, 1.7] }, 'M12 7.5v6h4l2 6.5', { c: [8.5, 17.5, 4.2] }, 'M12 10h4'],
    place: ['M3 21h18', 'M5 21V8l7-5 7 5v13', 'M10 21v-6h4v6'],
  };
  function icon(kind) {
    const svg = document.createElementNS(SVGNS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true'); svg.setAttribute('class', 'scene-ico');
    for (const p of ICONS[kind in ICONS ? kind : 'place']) {
      let el;
      if (typeof p === 'string') { el = document.createElementNS(SVGNS, 'path'); el.setAttribute('d', p); }
      else if (p.c) { el = document.createElementNS(SVGNS, 'circle'); el.setAttribute('cx', p.c[0]); el.setAttribute('cy', p.c[1]); el.setAttribute('r', p.c[2]); }
      else { el = document.createElementNS(SVGNS, 'rect'); ['x', 'y', 'width', 'height', 'rx'].forEach((k, i) => el.setAttribute(k, p.r[i])); }
      svg.appendChild(el);
    }
    return svg;
  }
  function el(tag, attrs = {}, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) { if (k === 'class') e.className = v; else if (k === 'onclick') e.addEventListener('click', v); else e.setAttribute(k, v); }
    for (const kid of kids.flat()) if (kid != null && kid !== false) e.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
    return e;
  }

  const btn = $('#btn-3d'), help = $('#map3d-help'), listBox = $('#scene-list'), listBtns = $('#scene-buttons'), viewer = $('#map3d-slot');
  if (!btn || !viewer) return;

  let on = false, saved = {}, group = null, loaded = false, loading = false;

  const layerButtons = () => [...document.querySelectorAll('.layer-toggle')];

  function closeViewer() { viewer.hidden = true; viewer.replaceChildren(); }

  function openScene(s, kinds) {
    const frame = el('iframe', {
      title: '3D 장면: ' + s.title, sandbox: 'allow-scripts allow-same-origin', allow: 'fullscreen',
      src: '/static/3d/' + encodeURIComponent(s.file),
    });
    const wait = el('p', { class: 'scene-wait', role: 'status' }, '불러오는 중이에요… (파일이 커서 몇 초 걸려요)');
    frame.addEventListener('load', () => wait.remove());
    const close = el('button', { type: 'button', class: 'secondary scene-close', onclick: () => { closeViewer(); btn.focus(); } }, '닫기');
    viewer.replaceChildren(el('div', { class: 'scene-bar' }, icon(s.kind), el('strong', {}, s.title), el('span', { class: 'scene-kind' }, (kinds && kinds[s.kind]) || '공간'), close), wait, frame);
    viewer.hidden = false;
    close.focus();
  }

  async function loadScenes() {
    if (loaded || loading) return;
    loading = true;
    const map = M.getMap && M.getMap();
    let data;
    try { data = await M.api('GET', '/api/scenes3d'); } catch { data = null; }
    loading = false;
    if (!data) { help.textContent = '3D 장면 목록을 불러오지 못했어요. 잠시 뒤 다시 눌러 주세요.'; return; }
    const scenes = data.scenes || [];
    if (!scenes.length) { help.textContent = '등록된 3D 장면이 아직 없어요.'; loaded = true; return; }
    loaded = true;
    group = window.L ? L.layerGroup() : null;
    listBtns.replaceChildren();
    for (const s of scenes) {
      listBtns.append(el('button', { type: 'button', class: 'secondary scene-btn', onclick: () => { openScene(s, data.kinds); if (map && s.lat != null) map.panTo([s.lat, s.lng]); } },
        icon(s.kind), el('span', {}, s.title, el('small', {}, (data.kinds && data.kinds[s.kind]) || '공간'))));
      if (group && s.lat != null && s.lng != null) {
        const pin = L.divIcon({ className: '', iconSize: [44, 44], iconAnchor: [22, 22],
          html: `<div class="scene-pin scene-pin-${/^[a-z]+$/.test(s.kind) ? s.kind : 'place'}"></div>` });
        const mk = L.marker([s.lat, s.lng], { icon: pin, title: s.title + ' (3D)', alt: s.title + ' 3D 장면 열기', keyboard: true });
        mk.on('add', () => { const d = mk.getElement()?.querySelector('.scene-pin'); if (d && !d.firstChild) d.append(icon(s.kind)); });
        mk.on('click', () => openScene(s, data.kinds));
        mk.addTo(group);
      }
    }
    if (on && map && group) group.addTo(map);
    help.textContent = `3D 장면 ${scenes.length}개 · 핀이나 목록을 눌러 보세요`;
  }

  function enter() {
    const map = M.getMap && M.getMap();
    on = true;
    saved = {};
    for (const b of layerButtons()) {            // 켜져 있던 겹을 기억해 두고 모두 끈다
      saved[b.dataset.layer] = b.getAttribute('aria-pressed') === 'true';
      b.setAttribute('aria-pressed', 'false');
      const g = (M.getLayers && M.getLayers())[b.dataset.layer];
      if (g && map) g.remove();
    }
    btn.setAttribute('aria-pressed', 'true');
    listBox.hidden = false;
    if (group && map) group.addTo(map);
    help.textContent = loaded ? help.textContent : '3D 장면을 불러오는 중이에요…';
    loadScenes();
  }

  // 3D를 끄고 겹을 되돌린다. keepLayer: 방금 눌러서 켜진 겹은 그대로 켜 둔다.
  function leave(keepLayer) {
    const map = M.getMap && M.getMap();
    on = false;
    btn.setAttribute('aria-pressed', 'false');
    listBox.hidden = true; closeViewer();
    if (group && map) map.removeLayer(group);
    for (const b of layerButtons()) {
      const id = b.dataset.layer, want = id === keepLayer ? true : !!saved[id];
      b.setAttribute('aria-pressed', String(want));
      const g = (M.getLayers && M.getLayers())[id];
      if (g && map) { if (want) g.addTo(map); else g.remove(); }
    }
    help.textContent = '누르면 실내 3D 장면 위치가 지도에 나와요';
  }

  btn.addEventListener('click', () => { if (!M.getMap || !M.getMap()) { help.textContent = '지도가 아직 준비되지 않았어요.'; return; } on ? leave() : enter(); });
  // 3D가 켜진 동안 다른 겹 버튼을 누르면 지도로 돌아와서 그 겹이 켜진다
  layerButtons().forEach((b) => b.addEventListener('click', () => { if (on) leave(b.dataset.layer); }));
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !viewer.hidden) { closeViewer(); btn.focus(); } });
})();
