// EPG múltiple: todos los canales de la guía en una rejilla horaria, con programación de grabaciones.
import { api, requestJson } from './api.js';
import { $, el } from './dom.js';
import { dayLabel, hhmm } from './lib/format.js';
import { nowTs, state } from './state.js';

const root = $('multiEpg');
const body = $('mepgBody');
const statusEl = $('mepgStatus');
const searchEl = $('mepgSearch');

let timers = [];
let data = null;
let seq = 0;
let filter = 'all';
let query = '';
let selected = null; // { c, item, btn }

export const isMultiEpgOpen = () => !root.hidden;

const say = (text, bad = false) => {
  statusEl.textContent = text || '';
  statusEl.classList.toggle('bad', !!bad);
  clearTimeout(say.timer);
  if (text) say.timer = setTimeout(() => { statusEl.textContent = ''; }, 6000);
};

const isScheduled = (ref, begin) => timers.some((t) => t.ref === ref && Math.abs(t.begin - begin) <= 90);

function block(c, item, start, end, now) {
  const [begin, stop, title, desc, cat] = item;
  const left = Math.max(0, ((begin - start) / (end - start)) * 100);
  const width = ((Math.min(stop, end) - Math.max(begin, start)) / (end - start)) * 100;
  if (width <= 0.15) return null;
  const live = begin <= now && stop > now;
  const past = stop <= now;
  const b = el('div', 'mepg-prog' + (live ? ' live' : '') + (past ? ' past' : ''));
  b.style.left = left.toFixed(3) + '%';
  b.style.width = width.toFixed(3) + '%';
  b.dataset.key = c.ref + '|' + begin;
  b.dataset.b = String(begin);
  b.dataset.e = String(stop);
  b.dataset.t = title;
  b.dataset.d = desc || '';
  b.dataset.c = cat || '';
  b.dataset.ch = c.name;
  b.append(el('span', 'mepg-t', title));
  if (begin > now && c.ref) {
    const rec = el('button', 'mepg-rec');
    rec.type = 'button';
    rec.title = 'Programar grabación en el deco';
    rec.setAttribute('aria-label', 'Programar grabación: ' + title);
    rec.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      toggleTimer(c, item, rec);
    });
    b.append(rec);
  }
  b.addEventListener('click', () => select(c, item, b));
  return b;
}

function select(c, item, node) {
  if (selected && selected.node) selected.node.classList.remove('sel');
  node.classList.add('sel');
  selected = { c, item, node };
  const [begin, stop, title, desc, cat] = item;
  $('mepgDTitle').textContent = title;
  $('mepgDMeta').textContent = c.name + ' · ' + hhmm(begin) + '–' + hhmm(stop) + (cat ? ' · ' + cat : '');
  $('mepgDDesc').textContent = desc || 'Sin descripción en la guía para este programa.';
  const b = $('mepgDRec');
  b.hidden = begin <= nowTs();
  paintDetail();
  $('mepgDetail').hidden = false;
}

function paintDetail() {
  if (!selected) return;
  const { c, item } = selected;
  const on = isScheduled(c.ref, item[0]);
  const b = $('mepgDRec');
  b.classList.toggle('on', on);
  $('mepgDRecT').textContent = on ? 'Quitar grabación programada' : 'Programar grabación';
}

async function toggleTimer(c, item, node) {
  const [begin, stop, title, desc] = item;
  const on = isScheduled(c.ref, begin);
  node.disabled = true;
  try {
    const r = await requestJson(on ? '/api/timers/delete' : '/api/timers', 'POST', {
      ref: c.ref, begin, end: stop, name: title, description: desc || '',
    });
    const d = r.data || {};
    if (!r.ok || !d.ok) {
      say(d.error || 'No se pudo cambiar la grabación.', true);
      return;
    }
    if (on) timers = timers.filter((t) => !(t.ref === c.ref && Math.abs(t.begin - begin) <= 90));
    else timers.push({ ref: c.ref, begin, end: stop, name: title });
    say((on ? 'Grabación desprogramada · «' : 'Grabación programada · «') + title + '»');
    paintAll();
  } catch {
    say('El servidor local no responde.', true);
  } finally {
    node.disabled = false;
  }
}

function paintAll() {
  for (const node of body.querySelectorAll('.mepg-rec')) {
    const [ref, begin] = (node.closest('.mepg-prog').dataset.key || '').split('|');
    const on = isScheduled(ref, Number(begin));
    node.classList.toggle('on', on);
    node.title = on ? 'Quitar la grabación programada' : 'Programar grabación en el deco';
  }
  paintDetail();
}

function matches(c) {
  if (filter === 'fav' && !state.favs.has(c.id)) return false;
  if (filter === 'sport' && !/DEPORT/i.test(c.category || '')) return false;
  if (filter === 'cine' && !/CINE/i.test(c.category || '')) return false;
  if (!query) return true;
  if (c.name.toLowerCase().includes(query)) return true;
  const events = (data && data.channels[c.epg]) || [];
  return events.some((e) => String(e[2]).toLowerCase().includes(query));
}

function applyFilter() {
  for (const row of body.querySelectorAll('.mepg-row')) {
    row.hidden = !matches(row._channel);
  }
}

function render() {
  if (!data) return;
  const start = data.start;
  const end = data.end;
  const now = data.now || nowTs();
  const frag = document.createDocumentFragment();

  const ruler = el('div', 'mepg-ruler');
  ruler.append(el('div', 'mepg-who mepg-head', 'Canal'));
  const lane = el('div', 'mepg-lane');
  const span = end - start;
  const step = window.innerWidth <= 860 ? 3600 : 1800;
  for (let t = start; t < end; t += step) {
    const tick = el('span', 'mepg-tick', hhmm(t));
    tick.style.left = (((t - start) / span) * 100).toFixed(3) + '%';
    lane.append(tick);
  }
  ruler.append(lane);
  frag.append(ruler);

  const rows = el('div', 'mepg-rows');
  let count = 0;
  state.channels.forEach((c, i) => {
    if (!c.epg || !c.ref) return;
    const events = data.channels[c.epg];
    if (!events || !events.length) return;
    const row = el('div', 'mepg-row');
    row._channel = c;
    row.dataset.name = c.name.toLowerCase();
    const who = el('div', 'mepg-who');
    who.append(el('span', 'mepg-num', String(i + 1)), el('img'), el('span', 'mepg-name', c.name));
    const img = who.querySelector('img');
    img.src = c.logo || '';
    img.alt = '';
    img.loading = 'lazy';
    const track = el('div', 'mepg-track');
    for (const item of events) {
      const b = block(c, item, start, end, now);
      if (b) track.append(b);
    }
    if (now >= start && now <= end) {
      const line = el('i', 'mepg-now');
      line.style.left = (((now - start) / span) * 100).toFixed(3) + '%';
      track.append(line);
    }
    row.append(who, track);
    rows.append(row);
    count++;
  });
  frag.append(rows);
  body.replaceChildren(frag);
  $('mepgRange').textContent = dayLabel(start) + ' · ' + hhmm(start) + '–' + hhmm(end);
  if (!count) body.append(el('p', 'mepg-empty', 'La guía no tiene programación en esta franja.'));
  body.scrollTop = 0;
  applyFilter();
  paintAll();
}

async function load() {
  const s = ++seq;
  body.replaceChildren(el('p', 'mepg-empty', 'Cargando la guía de todos los canales…'));
  let r = null;
  try { r = await api('/api/epg/multi?h=4'); } catch { /* sin servidor */ }
  if (s !== seq) return;
  if (!r || !r.ok || !r.data) {
    body.replaceChildren(el('p', 'mepg-empty', 'No se pudo leer la guía.'));
    return;
  }
  data = r.data;
  try {
    const t = await api('/api/timers');
    if (s !== seq) return;
    timers = (t.ok && t.data && t.data.timers) || [];
  } catch { timers = []; }
  render();
}

export function toggleMultiEpg(force) {
  const show = force === undefined ? root.hidden : force;
  root.hidden = !show;
  $('btnMultiEpg').setAttribute('aria-pressed', show ? 'true' : 'false');
  if (show) load();
  else if (selected) {
    selected.node.classList.remove('sel');
    selected = null;
    $('mepgDetail').hidden = true;
  }
}

export function initMultiEpg() {
  $('mepgClose').addEventListener('click', () => toggleMultiEpg(false));
  $('mepgDClose').addEventListener('click', () => {
    $('mepgDetail').hidden = true;
    if (selected) selected.node.classList.remove('sel');
    selected = null;
  });
  $('mepgDRec').addEventListener('click', () => {
    if (selected) toggleTimer(selected.c, selected.item, $('mepgDRec'));
  });
  searchEl.addEventListener('input', () => { query = searchEl.value.trim().toLowerCase(); applyFilter(); });
  for (const chip of document.querySelectorAll('#mepgFilters .chip')) {
    chip.addEventListener('click', () => {
      filter = chip.dataset.filter;
      for (const x of document.querySelectorAll('#mepgFilters .chip')) x.classList.toggle('on', x === chip);
      applyFilter();
    });
  }
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && isMultiEpgOpen()) { e.preventDefault(); toggleMultiEpg(false); }
  });
}
