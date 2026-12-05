// Ayudas de DOM.
import { initials } from './lib/text.js';

export const $ = (id) => document.getElementById(id);

/** Crea un elemento con una clase y un texto opcionales. */
export function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

/** Iniciales de reserva; el logo (picon) se superpone cuando carga y se quita si falla. */
export function fillLogo(box, channel) {
  box.replaceChildren(el('span', '', initials(channel.name)));
  if (!channel.logo) return;
  const img = new Image();
  img.alt = '';
  img.loading = 'lazy';
  img.decoding = 'async';
  img.addEventListener('load', () => img.classList.add('ld'));
  img.addEventListener('error', () => img.remove());
  img.src = channel.logo.startsWith('/') ? channel.logo : '/logo?u=' + encodeURIComponent(channel.logo);
  box.append(img);
}
