// Una casilla = un <video> con su reproductor MPEG-TS (mpegts.js) y sus avisos.
// En vista simple solo se ve la casilla activa; en multivisión hay cuatro y solo la activa tiene sonido.
import { chainFor } from './audio.js';
import { el, fillLogo } from './dom.js';

const START_TIMEOUT_MS = 9000;
const MAX_RETRIES = 2;

/**
 * Lo que una casilla necesita de la aplicación.
 * @typedef {object} TileHost
 * @property {() => ('single'|'multi')} mode
 * @property {() => number} focus
 * @property {() => {v: number, m: boolean}} volume
 * @property {(v: {v: number, m: boolean}) => void} setVolume
 * @property {(i: number) => void} requestFocus
 * @property {() => void} toggleFull
 * @property {(c: object) => number} numOf
 * @property {(c: object) => string} epgLine
 * @property {() => void} deckChanged
 * @property {() => void} cleared
 * @property {(c: object|null) => ({level: object, eq: object}|null)} audioFx
 */

export class Tile {
  /** @param {number} i @param {TileHost} host */
  constructor(i, host) {
    this.i = i;
    this.host = host;
    this.c = null;
    this.running = false;
    this.failed = false;
    this.info = '';
    this.token = 0;
    this.player = null; // mpegts.js
    this.timer = null;
    this.session = null;
    this.retries = 0;
    this.chain = null; // cadena Web Audio (igualador de volumen, ecualizador)
    this.coverFor = null;

    const root = (this.root = el('div', 'tile'));
    root.tabIndex = 0;
    root.setAttribute('role', 'group');
    root.setAttribute('aria-label', 'Casilla ' + (i + 1));
    const video = (this.video = el('video'));
    video.playsInline = true;
    video.controls = true;
    video.preload = 'none';

    const bar = el('div', 'tile-bar');
    this.numEl = el('span', 'tile-num');
    this.nameEl = el('span', 'tile-name');
    this.epgEl = el('span', 'tile-epg');
    const x = el('button', 'tile-clear', '✕');
    x.type = 'button';
    x.title = 'Vaciar casilla';
    x.setAttribute('aria-label', 'Vaciar casilla ' + (i + 1));
    x.addEventListener('click', (e) => {
      e.stopPropagation();
      this.clear();
      host.cleared();
    });
    bar.append(this.numEl, this.nameEl, this.epgEl, x);

    this.noticeEl = el('div', 'notice');
    this.noticeEl.hidden = true;
    this.noticeText = el('p');
    this.noticeActions = el('div', 'notice-actions');
    this.noticeEl.append(this.noticeText, this.noticeActions);

    // mientras no hay imagen (o si el canal no tiene logo) se ve su picon
    const cover = (this.cover = el('div', 'tile-cover'));
    this.coverLogo = el('span', 'tile-cover-logo');
    this.coverName = el('span', 'tile-cover-name');
    cover.append(this.coverLogo, this.coverName);

    this.subEl = null; // sin subtítulos en este fork
    root.append(video, cover, el('div', 'tile-hit'), bar, this.noticeEl, el('div', 'tile-prog'));

    root.addEventListener('click', (e) => {
      if (host.mode() === 'multi' && !e.target.closest('button, a')) host.requestFocus(i);
    });
    root.addEventListener('keydown', (e) => {
      if (host.mode() === 'multi' && e.target === root && (e.key === 'Enter' || e.key === ' ')) {
        e.preventDefault();
        host.requestFocus(i);
      }
    });
    video.addEventListener('dblclick', () => host.toggleFull());
    video.addEventListener('volumechange', () => {
      if (host.mode() !== 'single' || this.i !== host.focus()) return;
      host.setVolume({ v: video.volume, m: video.muted });
    });
  }

  /** Nada que refrescar: sin capas de plugins. */
  refreshOverlays() {}

  syncAudio() {
    const focus = this.i === this.host.focus();
    const { v, m } = this.host.volume();
    this.video.volume = v;
    this.video.muted = !focus || m;
    this.syncFx();
  }

  syncFx() {
    const fx = this.host.audioFx(this.c);
    if (!this.chain && fx && (fx.level.on || fx.eq.on)) this.chain = chainFor(this.video);
    if (this.chain && fx) this.chain.configure(fx);
  }

  setInfo(text) {
    this.info = text;
    if (this.i === this.host.focus()) this.host.deckChanged();
  }

  showNotice(text, actions) {
    this.noticeText.textContent = text;
    this.noticeActions.replaceChildren(...(actions || []).map((a) => {
      const n = el('button', 'btn' + (a.primary ? ' primary' : ''), a.label);
      n.type = 'button';
      n.addEventListener('click', a.fn);
      return n;
    }));
    this.noticeEl.hidden = false;
  }

  hideNotice() { this.noticeEl.hidden = true; }

  showEmpty() {
    this.info = '';
    this.draw();
    this.showNotice('Casilla vacía. Elige un canal de la lista para verlo aquí.');
  }

  draw() {
    const c = this.c;
    this.numEl.textContent = c ? String(this.host.numOf(c) || '') : '';
    this.nameEl.textContent = c ? c.name : 'Casilla vacía';
    this.epgEl.textContent = c ? this.host.epgLine(c) : '';
    if (c && this.coverFor !== c.id) {
      this.coverFor = c.id;
      fillLogo(this.coverLogo, c);
      this.coverName.textContent = c.name;
    }
    this.root.classList.toggle('empty', !c);
    this.root.classList.toggle('rec', !!c && c.kind === 'rec');
  }

  // ---- ciclo de vida
  teardown() {
    clearTimeout(this.timer);
    if (this.player) {
      try { this.player.pause(); this.player.unload(); this.player.detachMediaElement(); this.player.destroy(); } catch { /* ya estaba */ }
      this.player = null;
    }
    this.video.removeAttribute('src');
    this.video.load();
    this.cover.hidden = false;
  }

  stop() {
    this.token++;
    this.teardown();
    this.session = null;
    this.running = false;
    this.failed = false;
    this.info = '';
    this.hideNotice();
  }

  clear() {
    this.stop();
    this.c = null;
    this.showEmpty();
  }

  play(c, onlyUrl, audio) {
    const token = ++this.token;
    this.teardown();
    this.hideNotice();
    this.c = c;
    this.audio = audio;
    this.session = null;
    this.running = true;
    this.failed = false;
    this.info = '';
    this.retries = 0;
    this.draw();
    this.syncAudio();
    if (!c || !c.sources.length) {
      this.failed = true;
      this.setInfo('Sin señal');
      this.showNotice('«' + (c ? c.name : '') + '» no tiene un enlace de vídeo.');
      return;
    }
    this.attempt(c, onlyUrl || c.sources[0].u, token, audio);
  }

  retryAction(c) {
    return [{ label: 'Reintentar', primary: true, fn: () => this.play(c, undefined, this.audio) }];
  }

  attempt(c, url, token, audio) {
    if (token !== this.token) return;
    const params = [];
    if (this.host.mode() === 'multi') params.push('q=low');
    if (audio !== undefined && audio !== null) params.push('a=' + audio);
    const suffix = params.length ? (url.includes('?') ? '&' : '?') + params.join('&') : '';
    const proxied = url.startsWith('/')
      ? new URL(url + suffix, location.href).href
      : new URL('/proxy?u=' + encodeURIComponent(url), location.href).href;
    const live = c.kind !== 'rec';
    const s = { u: url, ok: false };
    this.session = s;
    this.setInfo((live ? 'Conectando' : 'Abriendo grabación') + ' · ' + (c.group || 'deco'));
    this.timer = setTimeout(() => this.fail(c, token, 'El deco no empezó a enviar vídeo'), START_TIMEOUT_MS);

    const success = () => {
      if (s.ok || token !== this.token) return;
      s.ok = true;
      this.failed = false;
      clearTimeout(this.timer);
      this.hideNotice();
      this.cover.hidden = true;
      this.setInfo((live ? 'En directo' : 'Grabación') + ' · ' + (c.group || 'deco'));
    };
    const lost = () => {
      if (token !== this.token) return;
      this.failed = true;
      this.setInfo('Señal perdida');
      this.cover.hidden = false;
      this.showNotice('Se perdió la señal de «' + c.name + '».', this.retryAction(c));
    };

    this.video.addEventListener('loadeddata', success, { once: true });
    this.video.addEventListener('error', () => this.fail(c, token, 'El navegador no puede con este vídeo'), { once: true });
    this.video.addEventListener('ended', () => { if (live) lost(); });

    if (typeof mpegts !== 'undefined' && mpegts.isSupported()) {
      const player = mpegts.createPlayer(
        { type: 'mse', isLive: live, url: proxied, cors: false },
        {
          enableWorker: true,
          lazyLoad: false,
          stashInitialSize: 384,
          liveBufferLatencyChasing: live,
          liveBufferLatencyMaxLatency: 4,
          liveBufferLatencyMinRemain: 1,
          autoCleanupSourceBuffer: true,
          seekType: 'range',
          accurateSeek: false,
        },
      );
      this.player = player;
      player.on(mpegts.Events.ERROR, () => {
        if (!s.ok) this.fail(c, token, 'El deco no responde o el canal está cifrado');
        else lost();
      });
      player.on(mpegts.Events.MEDIA_INFO, success);
      player.attachMediaElement(this.video);
      player.load();
      const p = player.play();
      if (p && p.catch) {
        p.catch((err) => {
          if (token !== this.token || (err && err.name === 'AbortError')) return;
          this.showNotice('El navegador pide una pulsación para reproducir.',
            [{ label: 'Reproducir', primary: true, fn: () => { this.hideNotice(); player.play(); } }]);
        });
      }
    } else {
      this.fail(c, token, 'Este navegador no soporta MPEG-TS en vivo (mpegts.js)');
    }
  }

  fail(c, token, why) {
    if (token !== this.token) return;
    clearTimeout(this.timer);
    if (this.retries < MAX_RETRIES) {
      this.retries++;
      this.setInfo('Reintentando · ' + this.retries + ' de ' + MAX_RETRIES);
      const retryToken = this.token;
      setTimeout(() => {
        if (retryToken !== this.token) return;
        const keep = this.retries;
        this.play(c, undefined, this.audio);
        this.retries = keep; // play() los pone a cero: el reintento no debe reiniciar la cuenta
      }, 800 * this.retries);
      return;
    }
    this.session = null;
    this.failed = true;
    this.cover.hidden = false;
    this.setInfo('Sin señal');
    this.showNotice('No se pudo ver «' + c.name + '». ' + why + '.', this.retryAction(c));
  }
}
