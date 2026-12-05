// Guía de programación del canal activo (se abre con G). Cada programa se puede programar para grabarlo en el deco.
import { api, requestJson } from './api.js';
import { $, el } from './dom.js';
import { dayLabel, hhmm } from './lib/format.js';
import { cur, nowTs } from './state.js';

const guideEl = $('guide');
let guideFor = null; // id de guía que está en pantalla
let guideSeq = 0; // descarta respuestas que llegan cuando el usuario ya se movió
let timers = []; // temporizadores del deco para este canal ({ref, begin, end, ...})

export const isGuideOpen = () => !guideEl.hidden;

const epgIdOf = (c) => (c && c.epg ? c.epg : '');

const status = (text, bad = false) => {
  const n = $('guideStatus');
  if (!n) return;
  n.textContent = text || '';
  n.classList.toggle('bad', !!bad);
  clearTimeout(status.timer);
  if (text) status.timer = setTimeout(() => { n.textContent = ''; }, 5000);
};

const isScheduled = (ref, begin) => timers.some((t) => t.ref === ref && Math.abs(t.begin - begin) <= 90);

function recControl(ref, item) {
  const [begin, end, title, desc] = item;
  const state = { on: isScheduled(ref, begin), busy: false };

  const icon = el('button', 'g-rec');
  icon.type = 'button';
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'ic');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', '#i-rec');
  svg.append(use);
  icon.append(svg);

  const text = el('button', 'btn g-rec-text');
  text.type = 'button';

  const paint = () => {
    icon.classList.toggle('on', state.on);
    icon.setAttribute('aria-pressed', state.on ? 'true' : 'false');
    icon.title = state.on ? 'Quitar la grabación programada' : 'Programar grabación en el deco';
    icon.setAttribute('aria-label', (state.on ? 'Desprogramar: ' : 'Programar grabación: ') + title);
    text.classList.toggle('on', state.on);
    text.textContent = state.on ? 'Quitar grabación programada' : 'Programar grabación';
  };
  paint();

  const toggle = async (event) => {
    event.preventDefault();
    event.stopPropagation();
    if (state.busy) return;
    state.busy = true;
    icon.disabled = true;
    text.disabled = true;
    try {
      const response = await requestJson(state.on ? '/api/timers/delete' : '/api/timers', 'POST', {
        ref, begin, end, name: title, description: desc || '',
      });
      const data = response.data || {};
      if (!response.ok || !data.ok) {
        status(data.error || 'No se pudo cambiar la programación.', true);
        return;
      }
      state.on = !state.on;
      if (state.on) timers.push({ ref, begin, end, name: title });
      else timers = timers.filter((t) => !(t.ref === ref && Math.abs(t.begin - begin) <= 90));
      paint();
      status((state.on ? 'Grabación programada en el deco · «' : 'Grabación desprogramada · «') + title + '»');
    } catch {
      status('El servidor local no responde.', true);
    } finally {
      state.busy = false;
      icon.disabled = false;
      text.disabled = false;
    }
  };
  icon.addEventListener('click', toggle);
  text.addEventListener('click', toggle);
  return { icon, text };
}

async function loadGuide() {
  const c = cur();
  $('guideTitle').textContent = c ? 'Programación · ' + c.name : 'Programación';
  guideFor = epgIdOf(c);
  const body = $('guideBody');
  const say = (t) => body.replaceChildren(el('p', 'guide-empty', t));
  status('');
  if (!c) { say('Elige un canal.'); return; }
  if (!guideFor) { say('Este canal no tiene guía de programación.'); return; }
  const seq = ++guideSeq;
  say('Cargando…');
  let r = null;
  timers = [];
  try { r = await api('/api/epg?id=' + encodeURIComponent(guideFor)); } catch { /* sin servidor */ }
  if (seq !== guideSeq) return;
  const items = r && r.ok && r.data && r.data.programmes ? r.data.programmes : [];
  if (!items.length) { say('Sin programación disponible ahora mismo.'); return; }
  if (c.ref) {
    try {
      const t = await api('/api/timers?ref=' + encodeURIComponent(c.ref));
      if (seq !== guideSeq) return;
      timers = (t.ok && t.data && t.data.timers) || [];
    } catch { timers = []; }
  }
  const t = nowTs();
  let day = '';
  const nodes = [];
  for (const item of items) {
    const [s, e, title, desc, cat] = item;
    const dl = dayLabel(s);
    if (dl !== day) { day = dl; nodes.push(el('h4', 'guide-day', dl)); }
    const live = s <= t;
    const d = el('details', 'guide-item' + (live ? ' live' : ''));
    d.open = live;
    const sum = el('summary');
    sum.append(el('span', 'g-time', hhmm(s)), el('span', 'g-title', title));
    if (live) sum.append(el('span', 'g-live', 'Ahora'));
    const control = c.ref && s > t ? recControl(c.ref, item) : null;
    if (control) sum.append(control.icon);
    const det = el('div', 'g-detail');
    det.append(el('p', '', desc || 'Sin descripción.'),
      el('p', 'g-meta', hhmm(s) + '–' + hhmm(e) + (cat ? ' · ' + cat : '')));
    if (control) det.append(control.text);
    else if (c.ref && s <= t) det.append(el('p', 'g-meta', 'Ya ha empezado: no se puede programar la grabación.'));
    d.append(sum, det);
    nodes.push(d);
  }
  body.replaceChildren(...nodes);
  body.scrollTop = 0;
}

/** Con la guía abierta, sigue al canal activo (también cuando rota la multivisión). */
export function syncGuide() {
  if (guideEl.hidden) return;
  const c = cur();
  $('guideTitle').textContent = c ? 'Programación · ' + c.name : 'Programación';
  if (epgIdOf(c) !== guideFor) loadGuide();
}

export function toggleGuide() {
  guideEl.hidden = !guideEl.hidden;
  $('btnGuide').setAttribute('aria-pressed', guideEl.hidden ? 'false' : 'true');
  if (!guideEl.hidden) loadGuide();
}
