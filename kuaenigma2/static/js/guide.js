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

function recButton(ref, item) {
  const [begin, end, title, desc] = item;
  const button = el('button', 'g-rec');
  button.type = 'button';
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('class', 'ic');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', '#i-rec');
  svg.append(use);
  button.append(svg);

  const paint = (on) => {
    button.classList.toggle('on', on);
    button.setAttribute('aria-pressed', on ? 'true' : 'false');
    button.title = on ? 'Quitar la grabación programada' : 'Grabar este programa en el deco';
    button.setAttribute('aria-label', (on ? 'Desprogramar: ' : 'Programar grabación: ') + title);
  };
  paint(isScheduled(ref, begin));

  if (begin <= nowTs()) {
    button.disabled = true;
    button.title = 'El programa ya ha empezado';
    return button;
  }

  button.addEventListener('click', async (event) => {
    // el botón vive dentro del <summary>: no debe abrir ni cerrar la ficha del programa
    event.preventDefault();
    event.stopPropagation();
    const on = button.classList.contains('on');
    button.disabled = true;
    try {
      const response = await requestJson(on ? '/api/timers/delete' : '/api/timers', 'POST', {
        ref, begin, end, name: title, description: desc || '',
      });
      const data = response.data || {};
      if (!response.ok || !data.ok) {
        status(data.error || 'No se pudo cambiar la programación.', true);
        return;
      }
      if (on) {
        timers = timers.filter((t) => !(t.ref === ref && Math.abs(t.begin - begin) <= 90));
        paint(false);
        status('Grabación desprogramada · «' + title + '»');
      } else {
        timers.push({ ref, begin, end, name: title });
        paint(true);
        status('Grabación programada en el deco · «' + title + '»');
      }
    } catch {
      status('El servidor local no responde.', true);
    } finally {
      button.disabled = false;
    }
  });
  return button;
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
    if (c.ref) sum.append(recButton(c.ref, item));
    const det = el('div', 'g-detail');
    det.append(el('p', '', desc || 'Sin descripción.'),
      el('p', 'g-meta', hhmm(s) + '–' + hhmm(e) + (cat ? ' · ' + cat : '')));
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
