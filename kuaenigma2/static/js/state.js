// Estado compartido por los módulos de la página, con las preferencias guardadas en localStorage.
import { ROTATION_SECS } from './lib/commands.js';
import { epgLine } from './lib/epg.js';
import { store } from './store.js';

export const TILES = 4;

const vol = store.get('vol', null);
const secs = store.get('rotSecs', 20);
const kind = store.get('kind', 'tv') === 'rec' ? 'rec' : 'tv';
const cats = store.get('cats', {}); // tipo de lista -> última sección elegida

export const state = {
  channels: [], // los canales del deco
  view: [], // los que pasan los filtros, en el orden de la lista
  byId: new Map(),
  tiles: [],
  focus: 0,
  mode: 'single', // 'single' | 'multi'
  layout: store.get('layout', 'mosaic') === 'focus' ? 'focus' : 'mosaic',
  rot: { on: store.get('rotOn', false) === true, secs: ROTATION_SECS.includes(secs) ? secs : 20, hold: false },
  vol: { v: vol && typeof vol.v === 'number' ? vol.v : 1, m: !!(vol && vol.m) },
  meta: null,
  signature: '',
  kind,
  cats,
  cat: cats[kind] || '',
  favs: new Set(store.get('favs', [])),
  audio: store.get('audio', {}), // ref -> índice de la pista de audio elegida a mano
  epg: { now: {}, updated: null }, // id de guía -> [[inicio, fin, título], ...]
  recs: null, // grabaciones: {dir, dirs, movies} o null mientras carga
  recError: '',
  recLoading: false,
};

export const focusTile = () => state.tiles[state.focus];
export const cur = () => focusTile().c;
export const nowTs = () => Date.now() / 1000;

/** Próximos programas que el servidor mandó para un canal. */
export const epgEntries = (c) => (c && c.epg ? state.epg.now[c.epg] : undefined);

/** Resumen «ahora / después» de un canal en una línea. */
export const channelEpgLine = (c) => epgLine(epgEntries(c), nowTs());
