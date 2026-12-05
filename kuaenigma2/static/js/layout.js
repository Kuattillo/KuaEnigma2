// Asas para redimensionar al vuelo la lista lateral y la banda de información inferior.
// Solo cambian CSS (grid/flex): el <video> y su MSE siguen intactos, así que el stream no se corta.
import { $ } from './dom.js';

const KEY = 'kua.layout.v1';
const MIN_PANEL = 280;
const MIN_DECK = 64;
const STEP = 16;

/** @param {number} v @param {number} a @param {number} b */
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

function load() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '{}');
    return raw && typeof raw === 'object' ? raw : {};
  } catch { return {}; }
}

export function initLayout() {
  const app = $('app');
  const panel = $('panel');
  const deck = document.querySelector('.deck');
  const gripPanel = $('gripPanel');
  const gripDeck = $('gripDeck');
  const saved = load();

  const applyPanel = (width) => {
    if (width) app.style.setProperty('--panel-w', width + 'px');
    else app.style.removeProperty('--panel-w');
  };
  const applyDeck = (height) => {
    if (height) {
      deck.style.height = height + 'px';
      deck.style.overflow = 'auto';
    } else {
      deck.style.height = '';
      deck.style.overflow = '';
    }
  };
  if (saved.panel) applyPanel(saved.panel);
  if (saved.deck) applyDeck(saved.deck);

  const persist = () => {
    const data = {};
    if (app.style.getPropertyValue('--panel-w')) data.panel = parseInt(app.style.getPropertyValue('--panel-w'), 10);
    if (deck.style.height) data.deck = parseInt(deck.style.height, 10);
    try { localStorage.setItem(KEY, JSON.stringify(data)); } catch { /* modo privado */ }
  };

  const drag = (grip, axis, sizeAt, move) => {
    grip.addEventListener('pointerdown', (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      grip.setPointerCapture(event.pointerId);
      grip.classList.add('dragging');
      document.body.classList.add(axis === 'x' ? 'resizing-x' : 'resizing-y');
      const start = axis === 'x' ? event.clientX : event.clientY;
      const base = sizeAt();
      const onMove = (ev) => move(axis === 'x' ? ev.clientX - start : ev.clientY - start, base);
      const onUp = () => {
        grip.releasePointerCapture(event.pointerId);
        grip.classList.remove('dragging');
        document.body.classList.remove('resizing-x', 'resizing-y');
        grip.removeEventListener('pointermove', onMove);
        grip.removeEventListener('pointerup', onUp);
        grip.removeEventListener('pointercancel', onUp);
        persist();
      };
      grip.addEventListener('pointermove', onMove);
      grip.addEventListener('pointerup', onUp);
      grip.addEventListener('pointercancel', onUp);
    });
    grip.addEventListener('keydown', (event) => {
      const back = axis === 'x'
        ? (event.key === 'ArrowLeft' ? -STEP : event.key === 'ArrowRight' ? STEP : 0)
        : (event.key === 'ArrowUp' ? STEP : event.key === 'ArrowDown' ? -STEP : 0);
      if (!back) return;
      event.preventDefault();
      move(back, sizeAt());
      persist();
    });
  };

  const maxPanel = () => Math.max(MIN_PANEL + 40, Math.min(window.innerWidth * 0.45, window.innerWidth - 360));
  if (gripPanel) {
    const startWidth = () => panel.getBoundingClientRect().width;
    drag(gripPanel, 'x', startWidth, (delta, base) => {
      if (app.classList.contains('collapsed')) return;
      const left = document.documentElement.dataset.side === 'left';
      applyPanel(clamp(base + (left ? delta : -delta), MIN_PANEL, maxPanel()));
    });
    gripPanel.addEventListener('dblclick', () => { applyPanel(null); persist(); });
    gripPanel.title = 'Arrastra para cambiar el ancho de la lista · doble clic para restaurar';
  }

  if (gripDeck) {
    const startHeight = () => deck.getBoundingClientRect().height;
    drag(gripDeck, 'y', startHeight, (delta, base) => {
      applyDeck(clamp(base - delta, MIN_DECK, window.innerHeight * 0.6));
    });
    gripDeck.addEventListener('dblclick', () => { applyDeck(null); persist(); });
    gripDeck.title = 'Arrastra para cambiar el alto de la información · doble clic para restaurar';
  }

  window.addEventListener('resize', () => {
    if (app.style.getPropertyValue('--panel-w')) {
      applyPanel(clamp(parseInt(app.style.getPropertyValue('--panel-w'), 10), MIN_PANEL, maxPanel()));
    }
  });
}
