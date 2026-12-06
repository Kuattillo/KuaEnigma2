// KuaEnigma2: controlador de la página (lista de canales del deco, grabaciones, reproductor y multivisión).
import { api, requestJson } from './api.js';
import { initLayout } from './layout.js';
import { initAssistant, isAssistantOpen, toggleAssist } from './assistant.js';
import { onWake } from './audio.js';
import { $, el, fillLogo } from './dom.js';
import { isGuideOpen, syncGuide, toggleGuide } from './guide.js';
import { initMultiEpg, toggleMultiEpg } from './multiepg.js';
import { nearestSecs } from './lib/commands.js';
import { epgDetail, epgOf, progress } from './lib/epg.js';
import { categoriesOf, filterChannels } from './lib/filters.js';
import { ago } from './lib/format.js';
import { fillAssignments, nextRotation } from './lib/mosaic.js';
import { norm } from './lib/text.js';
import { initSettings } from './settings.js';
import { audioFx, initSound } from './sound.js';
import { TILES, channelEpgLine, cur, epgEntries, focusTile, nowTs, state } from './state.js';
import { store } from './store.js';
import { initTheme } from './theme.js';
import { Tile } from './tile.js';

const screenEl = $('screen');
const tilesEl = $('tiles');
const appEl = $('app');
const list = $('list');
const q = $('q');
const selCat = $('cat');
const onlyFav = $('onlyFav');

let rotTimer = null;
let parked = null;
const footMsg = (t) => { $('footMsg').textContent = t; };

/* ------------------------------------------------------------ OSD */
let osdTimer = null;
function osd(num, name) {
  $('osdNum').textContent = num;
  $('osdName').textContent = name || '';
  $('osd').classList.add('show');
  clearTimeout(osdTimer);
  osdTimer = setTimeout(() => $('osd').classList.remove('show'), 2600);
}

/* ------------------------------------------------------------ lista de canales */
const tvFilters = () => ({ kind: 'tv', cat: state.cat, onlyFav: onlyFav.checked, favs: state.favs, query: q.value, onlyStream: true, hideDown: false });

function renderFilters() {
  const base = state.channels.filter((c) => !onlyFav.checked || state.favs.has(c.id));
  const { cats } = categoriesOf(state.channels, 'tv', '');
  if (state.cat && !cats.includes(state.cat)) state.cat = '';
  const count = (cat) => base.filter((c) => c.category === cat).length;
  selCat.replaceChildren(new Option('Todas las secciones (' + base.length + ')', ''),
    ...cats.map((c) => new Option(c + ' (' + count(c) + ')', c)));
  selCat.value = state.cat;
}

function favGlyph(btn, on, name) {
  btn.textContent = on ? '★' : '☆';
  btn.setAttribute('aria-pressed', on ? 'true' : 'false');
  btn.setAttribute('aria-label', (on ? 'Quitar de favoritos: ' : 'Añadir a favoritos: ') + name);
}

function makeRow(c, i) {
  const li = el('li');
  const b = el('button', 'row');
  b.type = 'button';
  b.dataset.id = c.id;
  b.append(el('span', 'num', String(i + 1)));
  const logo = el('span', 'logo');
  fillLogo(logo, c);
  b.append(logo);
  const txt = el('span', 'txt');
  txt.append(el('span', 'name', c.name));
  const sub = state.cat ? '' : c.category;
  if (sub) txt.append(el('span', 'sub', sub));
  txt.append(el('span', 'epg', channelEpgLine(c)));
  b.append(txt);
  b.addEventListener('click', () => play(c));
  const f = el('button', 'fav');
  f.type = 'button';
  f.dataset.fav = c.id;
  favGlyph(f, state.favs.has(c.id), c.name);
  f.addEventListener('click', () => toggleFav(c));
  li.append(b, f);
  return li;
}

function renderChannels() {
  state.view = filterChannels(state.channels, tvFilters());
  const top = list.scrollTop;
  if (!state.view.length) {
    const li = el('li', 'empty');
    li.textContent = !state.channels.length
      ? 'Todavía no hay canales. Revisa la dirección del deco en Ajustes y pulsa «Actualizar».'
      : onlyFav.checked ? 'No tienes favoritos todavía.' : 'Ningún canal con estos filtros.';
    list.replaceChildren(li);
  } else {
    list.replaceChildren(...state.view.map(makeRow));
    list.scrollTop = top;
  }
  markCurrent(false);
  updateDeck();
}

/* ------------------------------------------------------------ grabaciones */
const prettyBytes = (n) => {
  let v = Number(n);
  if (!v) return '';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return v.toFixed(v < 10 && i > 0 ? 1 : 0) + ' ' + units[i];
};

const dateLabel = (ts) => (ts ? new Date(Number(ts) * 1000).toLocaleString('es-ES', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '');

function movieChannel(movie) {
  return {
    id: 'rec:' + movie.file,
    name: movie.title || movie.file.split('/').pop(),
    kind: 'rec',
    category: 'Grabaciones',
    group: movie.service || 'Deco',
    logo: '',
    epg: '',
    file: movie.file,
    sources: [{ u: movie.url, ok: null, f: 'ts' }],
  };
}

function movieRow(movie, i) {
  const li = el('li');
  const b = el('button', 'row rec');
  b.type = 'button';
  b.append(el('span', 'num', String(i + 1)));
  const logo = el('span', 'logo');
  logo.append(el('span', '', '▶'));
  b.append(logo);
  const txt = el('span', 'txt');
  txt.append(el('span', 'name', movie.title || movie.file.split('/').pop()));
  const sub = [dateLabel(movie.time), movie.length ? movie.length : '', prettyBytes(movie.size)].filter(Boolean).join(' · ');
  if (sub) txt.append(el('span', 'sub', sub));
  b.append(txt);
  b.addEventListener('click', () => play(movieChannel(movie)));
  li.append(b);
  return li;
}

function renderRecordings() {
  const head = el('li', 'u7d-head');
  const back = el('button', 'btn', '← Carpetas');
  back.type = 'button';
  back.addEventListener('click', () => loadRecordings(''));
  head.append(back, el('strong', '', state.recs && state.recs.dir ? state.recs.dir : 'Grabaciones del deco'));
  if (state.recLoading || !state.recs) {
    list.replaceChildren(head, el('li', 'empty', 'Leyendo el disco del deco…'));
    return;
  }
  if (state.recError) {
    const li = el('li', 'empty', state.recError + ' ');
    const retry = el('button', 'btn', 'Reintentar');
    retry.type = 'button';
    retry.addEventListener('click', () => loadRecordings(state.recs.dir));
    li.append(retry);
    list.replaceChildren(head, li);
    return;
  }
  state.view = state.recs.movies.map(movieChannel);
  const nodes = [];
  for (const dir of state.recs.dirs) {
    const li = el('li');
    const b = el('button', 'row dir');
    b.type = 'button';
    b.append(el('span', 'num', '📁'));
    const txt = el('span', 'txt');
    txt.append(el('span', 'name', dir.split('/').filter(Boolean).pop() || dir));
    b.append(txt);
    b.addEventListener('click', () => loadRecordings(dir));
    li.append(b);
    nodes.push(li);
  }
  nodes.push(...state.recs.movies.map(movieRow));
  if (!nodes.length) nodes.push(el('li', 'empty', 'No hay grabaciones en esta carpeta.'));
  list.replaceChildren(head, ...nodes);
  markCurrent(false);
  updateDeck();
}

async function loadRecordings(dir) {
  state.recLoading = true;
  state.recError = '';
  if (!state.recs) state.recs = { dir, dirs: [], movies: [] };
  else state.recs.dir = dir;
  renderRecordings();
  try {
    const r = await api('/api/recordings?dir=' + encodeURIComponent(dir));
    if (!r.ok || !r.data) throw new Error((r.data && r.data.error) || 'el deco no respondió');
    state.recs = r.data;
  } catch (err) {
    state.recError = 'No se pudieron leer las grabaciones: ' + ((err && err.message) || err) + '.';
    state.recs = { dir, dirs: [], movies: [] };
  } finally {
    state.recLoading = false;
    renderRecordings();
  }
}

function renderList() {
  const rec = state.kind === 'rec';
  $('kinds').querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', b.dataset.kind === state.kind ? 'true' : 'false'));
  selCat.hidden = rec;
  document.querySelector('.toggles').hidden = rec;
  q.placeholder = rec ? 'Buscar grabación' : 'Buscar canal';
  if (rec) {
    renderRecordings();
    return;
  }
  renderChannels();
}

/* ------------------------------------------------------------ casilla activa */
function markCurrent(scroll) {
  list.querySelectorAll('.row[aria-current], .row[data-shown]').forEach((n) => {
    n.removeAttribute('aria-current');
    n.removeAttribute('data-shown');
  });
  const f = focusTile();
  for (const t of (state.mode === 'multi' ? state.tiles : [f])) {
    if (!t.c) continue;
    const n = list.querySelector('.row[data-id="' + CSS.escape(t.c.id) + '"]');
    if (!n) continue;
    if (t === f) {
      n.setAttribute('aria-current', 'true');
      if (scroll) n.scrollIntoView({ block: 'nearest' });
    } else n.setAttribute('data-shown', 'true');
  }
}

const numOf = (c) => {
  const i = state.view.findIndex((x) => x.id === c.id);
  return i < 0 ? 0 : i + 1;
};

function updateDeck() {
  const t = focusTile();
  const c = t.c;
  state.tiles.forEach((x) => x.draw());
  const logo = $('nowLogo');
  if (c && c.logo) {
    if (logo.dataset.for !== c.id) { logo.dataset.for = c.id; fillLogo(logo, c); }
  } else if (logo.dataset.for) {
    logo.replaceChildren(); delete logo.dataset.for;
  }
  $('nowNum').textContent = c && numOf(c) ? String(numOf(c)) : (c ? '▶' : '--');
  $('nowName').textContent = c ? c.name : (state.mode === 'multi' ? 'Casilla vacía' : 'Sin canal');
  $('nowInfo').textContent = t.info || (c ? '' : 'Elige un canal de la lista.');
  document.title = c ? c.name + ' · KuaEnigma2' : 'KuaEnigma2';
  const entries = epgEntries(c);
  const e = epgOf(entries, nowTs());
  $('nowEpg').textContent = epgDetail(entries, nowTs()).join('\n');
  const bar = $('epgBar');
  bar.hidden = !(e && e.cur);
  if (e && e.cur && bar.firstElementChild) bar.firstElementChild.style.width = progress(e.cur, nowTs()) + '%';
  syncGuide();
  $('btnPip').disabled = !c;
  $('btnStop').disabled = !(c && c.ref);
  $('btnShot').disabled = !c;
  const fav = $('btnFav');
  fav.disabled = !c || c.kind === 'rec';
  const on = !!(c && state.favs.has(c.id));
  fav.setAttribute('aria-pressed', on ? 'true' : 'false');
  const star = fav.querySelector('use');
  if (star) star.setAttribute('href', on ? '#i-star-on' : '#i-star');
}

/* ------------------------------------------------------------ parar el stream en el deco */
async function stopDeco() {
  const c = cur();
  if (!c || !c.ref) return;
  const button = $('btnStop');
  button.disabled = true;
  try {
    const r = await api('/api/stop?ref=' + encodeURIComponent(c.ref), 'POST');
    if (!r.ok) {
      footMsg('No se pudo parar el stream: ' + ((r.data && r.data.error) || 'error'));
      return;
    }
    focusTile().stop();
    updateDeck();
    markCurrent(false);
    osd('⏹', 'Stream detenido en el deco');
    footMsg('El deco ha cortado «' + c.name + '» (' + ((r.data && r.data.stopped) || 0) + ' conexiones).');
  } catch {
    footMsg('El servidor local no responde.');
  } finally {
    button.disabled = !(cur() && cur().ref);
  }
}

function toggleFav(c) {
  if (!c || c.kind === 'rec') return;
  if (state.favs.has(c.id)) state.favs.delete(c.id); else state.favs.add(c.id);
  store.set('favs', [...state.favs]);
  if (onlyFav.checked) { renderList(); return; }
  const f = list.querySelector('.fav[data-fav="' + CSS.escape(c.id) + '"]');
  if (f) favGlyph(f, state.favs.has(c.id), c.name);
  updateDeck();
}

/* ------------------------------------------------------------ reproducción */
function play(c) {
  const audio = c && c.ref ? state.audio[c.ref] : undefined;
  focusTile().play(c, undefined, audio);
  if (state.mode === 'single') osd(numOf(c) || '▶', c.name);
  if (!c.id.startsWith('rec:')) store.set('last', c.id);
  saveMulti();
  markCurrent(true);
  updateDeck();
}

/** Vuelve a poner el canal activo con otra pista de audio (la eligió el usuario). */
function playWithAudio(c, index) {
  if (!c || !c.ref) return;
  if (index === null || index === undefined) delete state.audio[c.ref];
  else state.audio[c.ref] = index;
  store.set('audio', state.audio);
  const tile = state.tiles.find((t) => t.c && t.c.ref === c.ref) || focusTile();
  tile.play(c, undefined, state.audio[c.ref]);
  updateDeck();
  const label = index === null || index === undefined ? 'la pista por defecto (español)' : 'la pista ' + (index + 1);
  osd('🔊', c.name + ' · ' + label);
}

function step(delta) {
  if (!state.view.length) return;
  const c = cur();
  const i = state.view.findIndex((x) => c && x.id === c.id);
  const n = i < 0 ? (delta > 0 ? 0 : state.view.length - 1) : (i + delta + state.view.length) % state.view.length;
  play(state.view[n]);
}

/* ------------------------------------------------------------ multivisión */
const saveMulti = () => store.set('multi', { ids: state.tiles.map((t) => (t.c ? t.c.id : null)) });

function applyLayout() {
  tilesEl.className = 'tiles ' + (state.mode === 'multi' ? 'multi ' + state.layout : 'single');
  state.tiles.forEach((t) => {
    t.root.classList.toggle('main', t.i === state.focus);
    t.root.classList.toggle('parked', t === parked);
  });
}

function applyAudio() { state.tiles.forEach((t) => t.syncAudio()); }

/** Guarda el fotograma que hay ahora mismo en la casilla activa (el vídeo es del mismo origen: no hay CORS). */
function captureFrame() {
  const tile = focusTile();
  const video = tile && tile.video;
  if (!video || !video.videoWidth || video.readyState < 2) {
    footMsg('Todavía no hay imagen en pantalla que capturar.');
    return;
  }
  const canvas = document.createElement('canvas');
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  try {
    canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
  } catch {
    footMsg('El navegador no permite capturar este vídeo.');
    return;
  }
  canvas.toBlob((blob) => {
    if (!blob) {
      footMsg('No se pudo crear la captura.');
      return;
    }
    const name = ((tile.c && tile.c.name) || 'canal').replace(/[\\/:*?"<>|]+/g, ' ').trim();
    const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `${name} ${stamp}.png`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    footMsg(`Captura guardada · ${canvas.width}×${canvas.height}`);
  }, 'image/png');
}

function syncMultiUi() {
  const on = (b, v) => $(b).setAttribute('aria-pressed', v ? 'true' : 'false');
  on('btnMulti', state.mode === 'multi');
  on('lyMosaic', state.layout === 'mosaic');
  on('lyFocus', state.layout === 'focus');
  on('btnRot', state.rot.on);
  $('multiCtl').hidden = state.mode !== 'multi';
  $('rotSecs').value = String(state.rot.secs);
}

function scheduleRotation() {
  clearTimeout(rotTimer);
  state.tiles.forEach((t) => t.root.classList.remove('rotating'));
  if (state.mode !== 'multi' || !state.rot.on || state.rot.hold || document.hidden) return;
  const root = focusTile().root;
  root.style.setProperty('--rot', state.rot.secs + 's');
  void root.offsetWidth;
  root.classList.add('rotating');
  rotTimer = setTimeout(rotate, state.rot.secs * 1000);
}

function rotate() {
  const next = nextRotation(state.tiles, state.focus);
  if (next >= 0) setFocus(next);
  else scheduleRotation();
}

function setFocus(i) {
  if (i !== state.focus && state.tiles[i]) {
    state.focus = i;
    applyLayout();
    applyAudio();
    if (cur() && !cur().id.startsWith('rec:')) store.set('last', cur().id);
    updateDeck();
    markCurrent(true);
  }
  scheduleRotation();
}

const moveFocus = (d) => setFocus((state.focus + d + state.tiles.length) % state.tiles.length);

function fillTiles() {
  const saved = store.get('multi', null);
  const filled = fillAssignments(state.tiles.map((t) => t.c), {
    savedIds: saved && Array.isArray(saved.ids) ? saved.ids : [],
    view: state.view, channels: state.channels, focusId: cur() ? cur().id : null,
  });
  state.tiles.forEach((t, i) => { if (!t.c && filled[i]) t.c = filled[i]; });
}

function setMode(m) {
  if (state.mode === m) return;
  state.mode = m;
  applyLayout();
  if (m === 'multi') {
    fillTiles();
    for (const t of state.tiles) {
      t.video.controls = false;
      if (!t.c) t.showEmpty();
      else t.play(t.c); // se reinicia con la calidad del mosaico
    }
    saveMulti();
  } else {
    for (const t of state.tiles) {
      t.video.controls = true;
      if (t.i !== state.focus) t.stop();
    }
  }
  applyAudio();
  syncMultiUi();
  updateDeck();
  markCurrent(true);
  scheduleRotation();
}

function setLayout(l) {
  state.layout = l;
  store.set('layout', l);
  applyLayout();
  syncMultiUi();
}

function toggleRot() {
  state.rot.on = !state.rot.on;
  store.set('rotOn', state.rot.on);
  syncMultiUi();
  scheduleRotation();
}

/* ------------------------------------------------------------ lado de la lista */
function applySide(side) {
  const left = side === 'left';
  document.documentElement.dataset.side = left ? 'left' : 'right';
  const button = $('btnSide');
  const where = left ? 'derecha' : 'izquierda';
  button.title = 'Mover la lista al lado ' + where;
  button.setAttribute('aria-label', 'Mover la lista al lado ' + where);
}

function initSide() {
  let side = store.get('panelSide', 'right') === 'left' ? 'left' : 'right';
  applySide(side);
  $('btnSide').addEventListener('click', () => {
    side = side === 'right' ? 'left' : 'right';
    applySide(side);
    store.set('panelSide', side);
    osd('↔', 'Lista a la ' + (side === 'left' ? 'izquierda' : 'derecha'));
  });
}

function setPanel(open) {
  appEl.classList.toggle('collapsed', !open);
  const b = $('btnPanel');
  b.setAttribute('aria-expanded', open ? 'true' : 'false');
  const label = b.querySelector('span');
  if (label) label.textContent = open ? 'Ocultar lista' : 'Mostrar lista';
  store.set('panel', open);
  state.rot.hold = false;
  scheduleRotation();
}

function multiWith(chs, rotate) {
  if (!chs.length) return;
  chs.slice(0, TILES).forEach((c, i) => {
    const t = state.tiles[i];
    if (state.mode === 'multi') t.play(c); else { t.stop(); t.c = c; }
  });
  state.tiles.slice(chs.length).forEach((t) => { if (t.c && chs.some((c) => c.id === t.c.id)) t.clear(); });
  if (state.mode !== 'multi') setMode('multi');
  if (rotate) {
    state.rot.secs = nearestSecs(rotate);
    state.rot.on = true;
    store.set('rotSecs', state.rot.secs);
    store.set('rotOn', true);
  }
  setFocus(0);
  saveMulti(); syncMultiUi(); applyAudio(); updateDeck(); markCurrent(false); scheduleRotation();
}

function toMosaic(c) {
  if (state.mode !== 'multi') { multiWith([cur(), c].filter(Boolean)); return; }
  const t = state.tiles.find((x) => !x.c) || state.tiles[(state.focus + 1) % TILES];
  t.play(c);
  saveMulti(); updateDeck(); markCurrent(false);
}

/* ------------------------------------------------------------ guía */
function paintEpg() {
  for (const n of list.querySelectorAll('.row')) {
    const e = n.querySelector('.epg');
    if (e) { const c = state.byId.get(n.dataset.id); if (c) e.textContent = channelEpgLine(c); }
  }
  updateDeck();
}

async function loadEpg() {
  let r = null;
  try { r = await api('/api/epg'); } catch { return; }
  if (!r.ok || !r.data || !r.data.now) return;
  state.epg = { now: r.data.now, updated: r.data.updated };
  paintEpg();
}

/* ------------------------------------------------------------ datos */
async function load(force) {
  let res;
  try { res = await api('/api/channels'); } catch { footMsg('El servidor local no responde.'); return; }
  if (!res.ok || !res.data) { footMsg('El servidor local devolvió un error.'); return; }
  const d = res.data;
  state.meta = d.meta;
  const sig = [d.meta.checked, d.meta.updated, d.channels.length, d.meta.epg && d.meta.epg.channels].join('|');
  const n = d.channels.length;
  const deco = d.meta.deco || {};
  $('meta').textContent = n + (n === 1 ? ' canal' : ' canales')
    + (deco.bouquet ? ' · ' + deco.bouquet : '')
    + ' · ' + (d.meta.checked ? ago(d.meta.checked) : 'sin leer');
  $('meta').title = deco.name ? 'Deco: ' + deco.name + ' (' + deco.host + ')' : '';
  $('btnAsk').hidden = !d.meta.ai;
  $('btnQuit').hidden = !d.meta.quit;
  if (d.meta.version) {
    $('aboutVersion').textContent = 'KuaEnigma2 v' + d.meta.version;
    $('brandVersion').textContent = 'v' + d.meta.version;
  }
  if (d.meta.error) footMsg('Última lectura del deco fallida: ' + d.meta.error);
  if (sig === state.signature && !force) return;
  state.signature = sig;
  state.channels = d.channels;
  state.byId = new Map(state.channels.map((c) => [c.id, c]));
  for (const t of state.tiles) if (t.c && !t.c.id.startsWith('rec:')) t.c = state.byId.get(t.c.id) || t.c;
  renderFilters();
  renderList();
}

/* ------------------------------------------------------------ teclado y eventos */
function toggleFull() {
  if (document.fullscreenElement) document.exitFullscreen();
  else if (screenEl.requestFullscreen) screenEl.requestFullscreen();
}

function togglePip() {
  if (!document.pictureInPictureEnabled) return;
  if (document.pictureInPictureElement) document.exitPictureInPicture();
  else focusTile().video.requestPictureInPicture().catch(() => {});
}

let digits = '';
let digitTimer = null;
function jump() {
  clearTimeout(digitTimer);
  const n = parseInt(digits, 10);
  digits = '';
  const c = state.view[n - 1];
  if (c) play(c); else osd('--', 'No existe ese canal');
}

function onKey(e) {
  if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === 'k' && !$('btnAsk').hidden) {
    e.preventDefault();
    toggleAssist(true);
    return;
  }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const t = e.target;
  const typing = t.matches && t.matches('input[type="search"], input[type="text"], input[type="password"], input[type="number"], textarea, select');
  if (e.key === 'Escape') {
    if (ctxMenu) { closeContext(); return; }
    if (isAssistantOpen()) toggleAssist(false);
    else if (typing) t.blur();
    else if (isGuideOpen()) toggleGuide();
    digits = '';
    return;
  }
  if (typing) return;
  if (e.key === '/') {
    e.preventDefault();
    if (appEl.classList.contains('collapsed')) setPanel(true);
    q.focus();
    q.select();
    return;
  }
  if (/^[0-9]$/.test(e.key) && state.kind === 'tv') {
    digits = (digits + e.key).slice(0, 4);
    osd(digits, '');
    clearTimeout(digitTimer);
    digitTimer = setTimeout(jump, 1300);
    return;
  }
  if (e.key === 'Enter' && digits) { e.preventDefault(); jump(); return; }
  const multi = state.mode === 'multi';
  switch (e.key) {
    case 'PageDown': e.preventDefault(); step(1); break;
    case 'PageUp': e.preventDefault(); step(-1); break;
    case 'ArrowDown': if (t.tagName !== 'VIDEO') { e.preventDefault(); step(1); } break;
    case 'ArrowUp': if (t.tagName !== 'VIDEO') { e.preventDefault(); step(-1); } break;
    case 'ArrowRight': if (multi) { e.preventDefault(); moveFocus(1); } break;
    case 'ArrowLeft': if (multi) { e.preventDefault(); moveFocus(-1); } break;
    case 'f': case 'F': toggleFull(); break;
    case 'm': case 'M':
      state.vol.m = !state.vol.m;
      store.set('vol', state.vol);
      applyAudio();
      break;
    case 'p': case 'P': togglePip(); break;
    case 's': case 'S': toggleFav(cur()); break;
    case 'v': case 'V': setMode(multi ? 'single' : 'multi'); break;
    case 'g': case 'G': toggleGuide(); break;
    case 'c': case 'C': setPanel(appEl.classList.contains('collapsed')); break;
    case 'r': case 'R': if (multi) toggleRot(); break;
    default:
  }
}

function bindEvents() {
  q.addEventListener('input', () => { if (state.kind === 'rec') renderRecordings(); else renderList(); });
  selCat.addEventListener('change', () => {
    state.cat = selCat.value;
    state.cats[state.kind] = state.cat;
    store.set('cats', state.cats);
    renderList();
  });
  onlyFav.checked = store.get('onlyFav', false);
  onlyFav.addEventListener('change', () => { store.set('onlyFav', onlyFav.checked); renderList(); });
  $('kinds').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
    if (state.kind === b.dataset.kind) return;
    state.cats[state.kind] = state.cat;
    store.set('cats', state.cats);
    state.kind = b.dataset.kind;
    store.set('kind', state.kind);
    state.cat = state.cats[state.kind] || '';
    state.view = [];
    if (state.kind === 'rec') loadRecordings(state.recs ? state.recs.dir : '');
    renderFilters();
    renderList();
  }));

  $('btnFav').addEventListener('click', () => toggleFav(cur()));
  $('btnFull').addEventListener('click', toggleFull);
  $('btnStop').addEventListener('click', stopDeco);
  $('btnShot').addEventListener('click', captureFrame);
  if (!document.pictureInPictureEnabled) $('btnPip').hidden = true;
  $('btnPip').addEventListener('click', togglePip);
  $('btnMulti').addEventListener('click', () => setMode(state.mode === 'multi' ? 'single' : 'multi'));
  $('lyMosaic').addEventListener('click', () => setLayout('mosaic'));
  $('lyFocus').addEventListener('click', () => setLayout('focus'));
  $('btnRot').addEventListener('click', toggleRot);
  $('rotSecs').addEventListener('change', () => {
    state.rot.secs = Number($('rotSecs').value) || 20;
    store.set('rotSecs', state.rot.secs);
    scheduleRotation();
  });
  $('btnPanel').addEventListener('click', () => setPanel(appEl.classList.contains('collapsed')));
  $('btnGuide').addEventListener('click', () => toggleGuide());
  $('guideClose').addEventListener('click', () => toggleGuide());
  $('btnMultiEpg').addEventListener('click', () => {
    if (isGuideOpen()) toggleGuide();
    toggleMultiEpg();
  });
  $('btnQuit').addEventListener('click', async () => {
    if (!window.confirm('¿Cerrar KuaEnigma2? Se parará la reproducción.')) return;
    try { await api('/api/quit', 'POST'); } catch { /* puede cerrarse antes de contestar */ }
    state.tiles.forEach((t) => t.stop());
    document.body.replaceChildren(el('p', 'closed', 'KuaEnigma2 se ha cerrado. Ya puedes cerrar esta pestaña.'));
  });
  $('btnRefresh').addEventListener('click', async () => {
    const b = $('btnRefresh');
    b.disabled = true;
    footMsg(state.kind === 'rec' ? 'Leyendo grabaciones…' : 'Leyendo los canales del deco…');
    try {
      if (state.kind === 'rec') {
        await loadRecordings(state.recs ? state.recs.dir : '');
        footMsg('Grabaciones actualizadas.');
      } else {
        const r = await api('/api/refresh', 'POST');
        if (r.ok && r.data.ok) {
          const epg = r.data.epg || {};
          footMsg((r.data.changed ? 'Lista actualizada: ' + r.data.count + ' canales.' : 'Sin cambios: ' + r.data.count + ' canales.')
            + ' Guía: ' + (epg.channels || 0) + ' canales' + (epg.error ? ' (' + epg.error + ')' : '') + '.');
        } else footMsg('No se pudo actualizar: ' + ((r.data && r.data.error) || 'error desconocido'));
        await load(true);
        await loadEpg();
      }
    } catch { footMsg('El servidor local no responde.'); }
    b.disabled = false;
  });

  $('panel').addEventListener('pointerenter', () => { state.rot.hold = true; scheduleRotation(); });
  $('panel').addEventListener('pointerleave', () => { state.rot.hold = false; scheduleRotation(); });
  document.addEventListener('visibilitychange', scheduleRotation);
  document.addEventListener('keydown', onKey);
}

/* ------------------------------------------------------------ menú contextual (audio) */
let ctxMenu = null;

function closeContext() {
  if (ctxMenu) ctxMenu.remove();
  ctxMenu = null;
}

function placeMenu(menu, x, y) {
  const rect = menu.getBoundingClientRect();
  const left = Math.min(x, window.innerWidth - rect.width - 8);
  const top = Math.min(y, window.innerHeight - rect.height - 8);
  menu.style.left = Math.max(8, left) + 'px';
  menu.style.top = Math.max(8, top) + 'px';
}

function videoChoice(c, name, value, label, values) {
  const on = String(values[name] === undefined ? '' : values[name]) === value;
  const b = el('button', 'ctx-item' + (on ? ' on' : ''));
  b.type = 'button';
  b.append(el('span', 'ctx-label', label), el('span', 'ctx-tag', on ? '✓' : ''));
  b.addEventListener('click', async () => {
    closeContext();
    let r;
    try { r = await requestJson('/api/settings', 'POST', { changes: { [name]: value } }); }
    catch { footMsg('El servidor local no responde.'); return; }
    if (!r.ok) {
      footMsg('No se pudo cambiar la imagen: ' + Object.values((r.data && r.data.errors) || {}).join(' · '));
      return;
    }
    values[name] = value;
    playWithAudio(c, state.audio[c.ref]);
    footMsg((name === 'video_deinterlace' ? 'Desentrelazado: ' : 'Escalado: ') + label + ' (recargando el canal…)');
  });
  return b;
}

async function openContext(c, x, y) {
  closeContext();
  if (!c || !c.ref) return;
  const menu = el('div', 'ctx');
  menu.setAttribute('role', 'menu');
  const head = el('div', 'ctx-head');
  head.append(el('strong', '', c.name), el('span', '', 'Audio e imagen'));
  const body = el('div', 'ctx-list');
  body.append(el('p', 'ctx-hint', 'Leyendo las pistas del deco…'));
  menu.append(head, body);
  document.body.append(menu);
  placeMenu(menu, x, y);
  ctxMenu = menu;

  let data = { tracks: [], default: 0 };
  try {
    const r = await api('/api/tracks?ref=' + encodeURIComponent(c.ref));
    if (r.ok && r.data) data = r.data;
  } catch { /* el menú se queda con lo que haya */ }
  if (ctxMenu !== menu) return;

  const chosen = state.audio[c.ref];
  const rows = [];
  let values = {};
  try {
    const rs = await api('/api/settings');
    if (rs.ok && rs.data) values = rs.data.values || {};
  } catch { /* se queda con los valores por defecto */ }

  const DEINT = [
    ['auto', 'Automático (como VLC)'],
    ['yadif', 'Yadif (suave)'],
    ['bwdif', 'Bwdif (más calidad)'],
    ['off', 'Desactivado'],
  ];
  const SCALER = [['lanczos', 'Lanczos (nítido)'], ['bicubic', 'Bicúbica'], ['bilinear', 'Bilineal (suave)']];
  rows.push(el('p', 'ctx-title', 'Imagen · desentrelazado'));
  for (const [value, label] of DEINT) rows.push(videoChoice(c, 'video_deinterlace', value, label, values));
  rows.push(el('p', 'ctx-title', 'Imagen · escalado'));
  for (const [value, label] of SCALER) rows.push(videoChoice(c, 'video_scaler', value, label, values));
  rows.push(el('div', 'ctx-sep'), el('p', 'ctx-title', 'Pista de audio'));

  const auto = el('button', 'ctx-item' + (chosen === undefined ? ' on' : ''));
  auto.type = 'button';
  auto.append(el('span', 'ctx-label', 'Automática (español)'));
  auto.append(el('span', 'ctx-tag', chosen === undefined ? '✓' : ''));
  auto.addEventListener('click', () => { closeContext(); playWithAudio(c, null); });
  rows.push(auto);
  for (const track of data.tracks) {
    const b = el('button', 'ctx-item' + (chosen === track.index ? ' on' : ''));
    b.type = 'button';
    const label = el('span', 'ctx-label', track.label);
    label.append(el('span', 'ctx-codec', track.codec.toUpperCase()));
    b.append(label, el('span', 'ctx-tag', chosen === track.index ? '✓' : String(track.index + 1)));
    b.addEventListener('click', () => { closeContext(); playWithAudio(c, track.index); });
    rows.push(b);
  }
  if (!data.tracks.length) rows.push(el('p', 'ctx-hint', 'El deco aún no ha dicho qué pistas tiene: dale al play un momento y vuelve a abrir el menú.'));

  body.replaceChildren(...rows);
  placeMenu(menu, x, y);
}

function contextAt(event) {
  const tile = event.target.closest && event.target.closest('.tile');
  if (tile) {
    const t = state.tiles.find((x) => x.root === tile);
    if (t && t.c) return t.c;
  }
  const row = event.target.closest && event.target.closest('.row');
  if (row && row.dataset.id) {
    const c = state.byId.get(row.dataset.id);
    if (c && c.ref) return c;
  }
  return null;
}

function installContextMenu() {
  for (const target of [tilesEl, list]) {
    target.addEventListener('contextmenu', (e) => {
      const c = contextAt(e);
      if (!c) return;
      e.preventDefault();
      openContext(c, e.clientX, e.clientY);
    });
  }
  document.addEventListener('pointerdown', (e) => { if (ctxMenu && !ctxMenu.contains(e.target)) closeContext(); }, true);
  window.addEventListener('blur', closeContext);
  window.addEventListener('resize', closeContext);
}

/* ------------------------------------------------------------ arranque */
const host = {
  mode: () => state.mode,
  focus: () => state.focus,
  volume: () => state.vol,
  setVolume(v) { state.vol = v; store.set('vol', v); },
  requestFocus: setFocus,
  toggleFull,
  numOf,
  epgLine: channelEpgLine,
  deckChanged: updateDeck,
  cleared() { saveMulti(); markCurrent(false); updateDeck(); },
  audioFx,
};

for (let i = 0; i < TILES; i++) state.tiles.push(new Tile(i, host));
tilesEl.replaceChildren(...state.tiles.map((t) => t.root));
initTheme();
initSide();
initLayout();
bindEvents();
installContextMenu();
initAssistant({ play, multiWith, toMosaic });
initMultiEpg();
initSound({ apply: applyAudio });
initSettings({ reload: () => load(true), footMsg });
onWake(applyAudio);
applyLayout();
syncMultiUi();
setPanel(store.get('panel', true) !== false);

(async () => {
  await load(true);
  if (state.kind === 'rec') loadRecordings(state.recs ? state.recs.dir : '');
  const last = store.get('last', null);
  const c = last && state.byId.get(last);
  const t = focusTile();
  if (c) {
    t.c = c;
    markCurrent(true);
    t.setInfo('Último canal visto');
    t.showNotice('Último canal visto: «' + c.name + '».', [{ label: 'Ver ahora', primary: true, fn: () => play(c) }]);
  } else {
    t.showNotice('Elige un canal de la lista o escribe su número.');
  }
  setInterval(() => load(false), 5 * 60 * 1000);
  loadEpg();
  setInterval(loadEpg, 5 * 60 * 1000);
  setInterval(paintEpg, 30 * 1000);
})();
