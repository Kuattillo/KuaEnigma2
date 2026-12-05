// Estudio de aspecto: atmósferas, tipografía y efectos. Inspirado en el sistema de atmósferas de PulseCore.
// Todo vive en el navegador (localStorage): no toca los ajustes del servidor.

export const THEMES = [
  { id: 'auto', label: 'Automática', hint: 'Claro u oscuro según el sistema' },
  { id: 'aurora', label: 'Aurora', hint: 'Turquesa sobre azul profundo' },
  { id: 'cinema', label: 'Cine', hint: 'Ámbar de sala oscura' },
  { id: 'silk', label: 'Seda', hint: 'Claro cálido y suave' },
  { id: 'obsidian', label: 'Obsidiana', hint: 'Negro azulado' },
  { id: 'black', label: 'Negro', hint: 'OLED, sin distracciones' },
  { id: 'graphite', label: 'Grafito', hint: 'Gris de estudio' },
  { id: 'midnight', label: 'Medianoche', hint: 'Azul marino profundo' },
  { id: 'emerald', label: 'Esmeralda', hint: 'Verde de deco' },
  { id: 'violet', label: 'Violeta', hint: 'Púrpura de neón' },
  { id: 'daylight', label: 'Luz de día', hint: 'Claro neutro' },
];

export const FONTS = [
  { id: 'system', label: 'Sistema', stack: '"Bahnschrift", "DIN Alternate", "Roboto Condensed", "Segoe UI", system-ui, sans-serif' },
  { id: 'jakarta', label: 'Plus Jakarta Sans', stack: '"Plus Jakarta Sans", "Segoe UI", system-ui, sans-serif' },
  { id: 'grotesk', label: 'Space Grotesk', stack: '"Space Grotesk", "Trebuchet MS", system-ui, sans-serif' },
  { id: 'inter', label: 'Inter', stack: 'Inter, "Segoe UI", system-ui, sans-serif' },
  { id: 'plex', label: 'IBM Plex Sans', stack: '"IBM Plex Sans", "Segoe UI", system-ui, sans-serif' },
  { id: 'mono', label: 'Monoespaciada', stack: '"JetBrains Mono", "Cascadia Code", Consolas, monospace' },
];

const KEY = { atm: 'kua-atm', font: 'kua-font', fx: 'kua-fx', glass: 'kua-glass' };
const read = (key, fallback) => {
  try { const v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); } catch { return fallback; }
};
const write = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* sin almacenamiento */ } };

export function currentTheme() {
  const atm = read(KEY.atm, 'auto');
  const font = read(KEY.font, 'system');
  const fx = read(KEY.fx, { glow: true, ambient: true });
  const glass = Number(read(KEY.glass, 100));
  return {
    atmosphere: THEMES.some((t) => t.id === atm) ? atm : 'auto',
    font: FONTS.some((f) => f.id === font) ? font : 'system',
    glow: fx.glow !== false,
    ambient: fx.ambient !== false,
    glass: Number.isFinite(glass) ? Math.min(100, Math.max(25, glass)) : 100,
  };
}

export function applyTheme(theme) {
  const t = theme || currentTheme();
  const html = document.documentElement;
  if (t.atmosphere === 'auto') html.removeAttribute('data-atmosphere');
  else html.setAttribute('data-atmosphere', t.atmosphere);
  html.setAttribute('data-font', t.font);
  html.style.setProperty('--glass', t.glass + '%');
  html.classList.toggle('no-cursor', !t.glow);
  html.classList.toggle('no-ambient', !t.ambient);
}

export function setTheme(partial) {
  const next = { ...currentTheme(), ...partial };
  write(KEY.atm, next.atmosphere);
  write(KEY.font, next.font);
  write(KEY.fx, { glow: next.glow, ambient: next.ambient });
  write(KEY.glass, next.glass);
  applyTheme(next);
  return next;
}

/** Aplica lo guardado y enciende el halo que sigue al puntero (una escritura por frame como mucho). */
export function initTheme() {
  applyTheme();
  let pending = false;
  let x = 0;
  let y = 0;
  document.addEventListener('mousemove', (event) => {
    x = event.clientX;
    y = event.clientY;
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => {
      pending = false;
      const html = document.documentElement;
      html.style.setProperty('--ambient-x', x + 'px');
      html.style.setProperty('--ambient-y', y + 'px');
    });
  }, { passive: true });
}
