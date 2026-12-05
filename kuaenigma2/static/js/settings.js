// El diálogo de ajustes: los campos los describe el servidor (/api/settings) y él los valida y guarda.
import { requestJson } from './api.js';
import { $, el } from './dom.js';
import { FONTS, THEMES, currentTheme, setTheme } from './theme.js';

let hooks = null;
let snapshot = null;
const inputs = new Map(); // nombre del ajuste -> su control

const CHOICE_LABELS = {
  auto: 'Automático (recomendado)',
  yadif: 'Yadif (suave)',
  bwdif: 'Bwdif (más calidad)',
  off: 'Desactivado',
  lanczos: 'Lanczos (nítido)',
  bicubic: 'Bicúbica (equilibrada)',
  bilinear: 'Bilineal (suave)',
};

const dlg = () => $('setDlg');
const say = (text, bad = false) => {
  const n = $('setMsg');
  n.textContent = text;
  n.classList.toggle('ok', !!text && !bad);
};

function fieldNode(f) {
  const wrap = el('div', 'field');
  let input;
  if (f.type === 'bool') {
    input = el('input');
    input.type = 'checkbox';
    const label = el('label', 'chk');
    label.append(input, document.createTextNode(' ' + f.label));
    wrap.append(label);
  } else {
    const label = el('label');
    label.append(el('span', '', f.label));
    if (f.type === 'choice') {
      input = el('select');
      for (const value of f.options || []) input.append(new Option(CHOICE_LABELS[value] || value, value));
    } else if (f.type === 'int' || f.type === 'float') {
      input = el('input');
      input.type = 'number';
      input.step = f.type === 'float' ? '0.1' : '1';
      if (f.min !== null) input.min = String(f.min);
      if (f.max !== null) input.max = String(f.max);
    } else {
      input = el('input');
      input.type = f.type === 'secret' ? 'password' : 'text';
      input.spellcheck = false;
      if (f.type === 'secret') input.autocomplete = 'new-password';
      if (f.name === 'e2_bouquet') input.setAttribute('list', 'bouquetList');
    }
    label.append(input);
    wrap.append(label);
  }
  input.id = 'set_' + f.name;
  if (f.locked) input.disabled = true;
  inputs.set(f.name, input);
  if (f.hint) wrap.append(el('p', 'dlg-hint', f.hint));
  if (f.type === 'secret' && f.has_value) wrap.append(el('p', 'dlg-hint', 'Hay una guardada. Déjalo vacío para no cambiarla.'));
  wrap.append(el('p', 'field-error'));
  return wrap;
}

function decoTools() {
  const box = el('div', 'test');
  const row = el('div', 'hdr-tools');
  const probe = el('button', 'btn', 'Probar conexión');
  probe.type = 'button';
  const load = el('button', 'btn', 'Ver bouquets');
  load.type = 'button';
  const result = el('div', 'test-result');
  result.setAttribute('role', 'status');
  const datalist = el('datalist');
  datalist.id = 'bouquetList';
  box.append(row, result, datalist);
  row.append(probe, load);
  const values = () => ({
    e2_host: inputs.get('e2_host').value,
    e2_port: Number(inputs.get('e2_port').value),
    e2_stream_port: Number(inputs.get('e2_stream_port').value),
    e2_user: inputs.get('e2_user').value,
    e2_password: inputs.get('e2_password').value,
  });
  probe.addEventListener('click', async () => {
    probe.disabled = true;
    result.textContent = 'Conectando con el deco…';
    try {
      const r = await requestJson('/api/settings/test/deco', 'POST', values());
      const d = r.data || {};
      if (!d.ok) result.textContent = 'No se pudo: ' + (d.error || 'sin respuesta');
      else {
        const a = d.about || {};
        result.textContent = 'Conectado: ' + [a.model, a.image, a.image_version, a.webif].filter(Boolean).join(' · ')
          + ' · ' + (d.bouquets || []).length + ' bouquets.';
      }
    } catch {
      result.textContent = 'El servidor local no responde.';
    } finally {
      probe.disabled = false;
    }
  });
  load.addEventListener('click', async () => {
    load.disabled = true;
    try {
      const r = await requestJson('/api/bouquets');
      const list = (r.data && r.data.bouquets) || [];
      datalist.replaceChildren(...list.map((b) => new Option(b.name + ' (' + b.channels + ')', b.name)));
      result.textContent = list.length ? 'Bouquets: ' + list.map((b) => b.name).join(', ') : 'El deco no dio ningún bouquet.';
    } catch {
      result.textContent = 'El servidor local no responde.';
    } finally {
      load.disabled = false;
    }
  });
  return box;
}

function aiTools() {
  const box = el('div', 'test');
  const probe = el('button', 'btn', 'Probar conexión y listar modelos');
  probe.type = 'button';
  const result = el('div', 'test-result');
  result.setAttribute('role', 'status');
  box.append(probe, result);
  probe.addEventListener('click', async () => {
    probe.disabled = true;
    result.textContent = 'Preguntando al servidor…';
    try {
      const r = await requestJson('/api/settings/test/ai', 'POST', {
        url: inputs.get('llm_url').value,
        api_key: inputs.get('llm_api_key').value,
      });
      const d = r.data || {};
      result.textContent = d.ok ? 'Responde. Modelos: ' + ((d.models || []).join(', ') || '(ninguno)') : 'No se pudo: ' + d.error;
    } catch {
      result.textContent = 'El servidor local no responde.';
    } finally {
      probe.disabled = false;
    }
  });
  return box;
}

function build() {
  const tabs = $('setTabs');
  const panels = $('setPanels');
  tabs.replaceChildren();
  panels.replaceChildren();
  const sections = snapshot.sections || {};
  const ids = Object.keys(sections);
  for (const id of ids) {
    const b = el('button', 'tab', sections[id]);
    b.type = 'button';
    b.setAttribute('role', 'tab');
    b.dataset.section = id;
    b.addEventListener('click', () => show(id));
    tabs.append(b);
    const panel = el('section', 'tab-panel');
    panel.dataset.section = id;
    for (const f of snapshot.fields.filter((x) => x.section === id)) {
      panel.append(fieldNode(f));
      const value = snapshot.values[f.name];
      const input = inputs.get(f.name);
      if (f.type === 'bool') input.checked = !!value;
      else input.value = value === null || value === undefined ? '' : String(value);
    }
    if (id === 'deco') panel.append(decoTools());
    if (id === 'ai') panel.append(aiTools());
    panels.append(panel);
  }
  show(ids[0]);
}

function show(id) {
  for (const b of $('setTabs').querySelectorAll('.tab')) b.setAttribute('aria-selected', b.dataset.section === id ? 'true' : 'false');
  for (const p of $('setPanels').querySelectorAll('.tab-panel')) p.hidden = p.dataset.section !== id;
}

/* ------------------------------------------------------------ estudio de aspecto */
const SWATCH = {
  auto: ['#e4e6df', '#0d5662', '#151817'],
  aurora: ['#0b1416', '#3fd0c9', '#e7f4f3'],
  cinema: ['#17120e', '#e2a45f', '#f3e9dc'],
  silk: ['#f8f4ec', '#b06a3c', '#2a2620'],
  obsidian: ['#0a0d10', '#5ea8ff', '#dfe7ee'],
  black: ['#000000', '#3fd0c9', '#ececec'],
  graphite: ['#14161a', '#9db4c0', '#e6e8ec'],
  midnight: ['#0a1024', '#7c9cff', '#e4ecff'],
  emerald: ['#0b1512', '#48d597', '#e2f5ec'],
  violet: ['#120e1c', '#b48cff', '#efe9ff'],
  daylight: ['#f6f7f8', '#0f7c86', '#1d2329'],
};

function themePanel() {
  const panel = el('section', 'tab-panel');
  panel.dataset.section = 'theme';
  panel.append(el('p', 'dlg-hint', 'Se guarda en este navegador, no en el servidor. La tematización está inspirada en el proyecto PulseCore.'));

  panel.append(el('h4', '', 'Atmósfera'));
  const grid = el('div', 'theme-grid');
  panel.append(grid);
  const paint = () => {
    const now = currentTheme();
    grid.replaceChildren(...THEMES.map((theme) => {
      const b = el('button', 'theme-swatch');
      b.type = 'button';
      b.setAttribute('aria-pressed', now.atmosphere === theme.id ? 'true' : 'false');
      const dots = el('span', 'dots');
      for (const color of SWATCH[theme.id] || SWATCH.auto) {
        const dot = el('i');
        dot.style.background = color;
        dots.append(dot);
      }
      b.append(dots, el('b', '', theme.label), el('small', '', theme.hint));
      b.addEventListener('click', () => { setTheme({ atmosphere: theme.id }); paint(); });
      return b;
    }));
  };
  paint();

  panel.append(el('h4', '', 'Tipografía'));
  const fontLabel = el('label');
  fontLabel.append(el('span', '', 'Tipo de letra'));
  const select = el('select');
  for (const font of FONTS) select.append(new Option(font.label, font.id));
  select.value = currentTheme().font;
  select.addEventListener('change', () => setTheme({ font: select.value }));
  fontLabel.append(select);
  panel.append(fontLabel);

  panel.append(el('h4', '', 'Efectos'));
  for (const [key, label] of [['glow', 'Halo que sigue al puntero'], ['ambient', 'Luz de fondo que acompaña']]) {
    const row = el('label', 'chk');
    const box = el('input');
    box.type = 'checkbox';
    box.checked = currentTheme()[key];
    box.addEventListener('change', () => setTheme({ [key]: box.checked }));
    row.append(box, document.createTextNode(' ' + label));
    panel.append(row);
  }

  panel.append(el('h4', '', 'Transparencia'));
  const glassRow = el('label');
  glassRow.append(el('span', '', 'Transparencia de la interfaz'));
  const range = el('input');
  range.type = 'range';
  range.min = '25';
  range.max = '100';
  range.step = '1';
  const out = el('output');
  range.value = String(currentTheme().glass);
  out.textContent = range.value + ' %';
  range.addEventListener('input', () => {
    out.textContent = range.value + ' %';
    setTheme({ glass: Number(range.value) });
  });
  glassRow.append(range, out);
  panel.append(glassRow);

  const presets = el('div', 'hdr-tools');
  for (const [value, label] of [[100, 'Sólida'], [75, 'Cristal'], [50, 'Muy transparente']]) {
    const b = el('button', 'btn', label);
    b.type = 'button';
    b.addEventListener('click', () => {
      range.value = String(value);
      out.textContent = value + ' %';
      setTheme({ glass: value });
    });
    presets.append(b);
  }
  panel.append(presets);
  panel.append(el('p', 'glass-note', 'Se aplica al panel de canales, la franja de mandos, los diálogos y el menú contextual. La pantalla del stream y sus avisos se quedan siempre opacos.'));

  const preview = el('div', 'theme-preview');
  const pvLogo = el('span', 'pv-logo');
  const pvText = el('span');
  pvText.append(el('strong', '', 'KuaEnigma2'), el('span', '', 'Vista previa del reproductor y de la lista'));
  preview.append(pvLogo, pvText);
  panel.append(preview);
  panel.append(el('p', 'dlg-hint', 'La vista previa usa la atmósfera elegida al momento.'));
  return panel;
}

async function open() {
  say('');
  inputs.clear();
  let r;
  try { r = await requestJson('/api/settings'); } catch { say('El servidor local no responde.', true); return; }
  if (!r.ok || !r.data) { say('No se pudieron leer los ajustes.', true); return; }
  snapshot = r.data;
  build();
  addThemeTab();
  if (!dlg().open) dlg().showModal();
}

function addThemeTab() {
  const b = el('button', 'tab', 'Estudio de aspecto');
  b.type = 'button';
  b.setAttribute('role', 'tab');
  b.dataset.section = 'theme';
  b.addEventListener('click', () => show('theme'));
  $('setTabs').append(b);
  $('setPanels').append(themePanel());
}

function collect() {
  const changes = {};
  for (const f of snapshot.fields) {
    if (f.locked) continue;
    const input = inputs.get(f.name);
    const now = f.type === 'bool' ? input.checked : input.value;
    if (f.type === 'secret') {
      if (input.value) changes[f.name] = input.value;
      continue;
    }
    const before = snapshot.values[f.name];
    if (String(now) !== String(before === null || before === undefined ? '' : before)) changes[f.name] = now;
  }
  return changes;
}

/** @param {{reload: () => Promise<void>|void, footMsg: (t: string) => void}} appHooks */
export function initSettings(appHooks) {
  hooks = appHooks;
  $('btnSettings').addEventListener('click', open);
  $('setClose').addEventListener('click', () => dlg().close());
  $('setForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const changes = collect();
    if (!Object.keys(changes).length) { say('Nada que guardar.'); return; }
    say('Guardando…');
    let r;
    try { r = await requestJson('/api/settings', 'POST', { changes }); } catch { say('El servidor local no responde.', true); return; }
    if (!r.ok) {
      const errors = (r.data && r.data.errors) || {};
      const text = Object.values(errors).join(' · ') || 'No se pudo guardar.';
      say(text, true);
      for (const [name, message] of Object.entries(errors)) {
        const box = inputs.get(name) && inputs.get(name).closest('.field');
        if (box) box.querySelector('.field-error').textContent = message;
      }
      return;
    }
    say('Guardado.', false);
    hooks.footMsg('Ajustes guardados. ' + (changes.e2_host || changes.e2_bouquet ? 'Leyendo el deco…' : ''));
    if (changes.e2_host || changes.e2_port || changes.e2_bouquet || changes.e2_user) {
      try { await requestJson('/api/refresh', 'POST'); } catch { /* el hilo lo reintenta */ }
    }
    await hooks.reload();
    setTimeout(() => dlg().close(), 600);
  });
}
