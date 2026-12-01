// SwiftRecs interface. Hash-routed single page: #/home/<tab>, #/discover, #/history, #/taste, #/admin, #/title/<type>/<id>.
const IMG = 'https://image.tmdb.org/t/p/';
const $app = document.getElementById('app');
const $modal = document.getElementById('modal');
const $toast = document.getElementById('toast');
let CFG = { name: 'SwiftRecs', languages: {}, configured: true };
let ME = null;
const GENRES = { 28: 'Action', 12: 'Adventure', 16: 'Animation', 35: 'Comedy', 80: 'Crime', 99: 'Documentary', 18: 'Drama', 10751: 'Family',
  14: 'Fantasy', 36: 'History', 27: 'Horror', 10402: 'Music', 9648: 'Mystery', 10749: 'Romance', 878: 'Sci-Fi', 53: 'Thriller', 10752: 'War', 37: 'Western' };

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(3)) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(kid));
  return el;
}
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (r.status === 401 && path !== '/api/login') { ME = null; viewLogin(); throw new Error('Signed out'); }
  const data = await r.json().catch(() => ({}));
  // The server explains failures in `detail`: a sentence, or (for invalid input) a list of problems.
  const detail = typeof data.detail === 'string' ? data.detail : Array.isArray(data.detail) && data.detail[0]?.msg ? `Invalid request: ${data.detail[0].msg}` : '';
  if (!r.ok) throw new Error(detail || 'Something went wrong');
  return data;
}
function toast(msg, ms = 3200, action) {
  $toast.replaceChildren(msg, ...(action ? [h('button', { onclick: () => { $toast.hidden = true; action[1](); } }, action[0])] : []));
  $toast.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => ($toast.hidden = true), ms);
}
// Like replaceChildren, but accepts nested lists and skips empty values (plain replaceChildren prints them as text).
const put = (el, ...kids) => el.replaceChildren(...kids.flat(3).filter((k) => k != null && k !== false));
const spinner = () => h('div', { class: 'spinner' });
const empty = (title, text) => h('div', { class: 'empty' }, h('b', {}, title), text ? h('div', {}, text) : null);
const logo = () => { const m = CFG.name.match(/^(.*?)([A-Z][a-z]+)$/) || [0, CFG.name, '']; const mark = h('img', { class: 'mark', src: '/static/mark.png', alt: '' });
  // The drawn wordmark says "SwiftRecs"; an install that renamed the app keeps the text version.
  return CFG.name === 'SwiftRecs' ? h('span', { class: 'logo' }, mark, h('img', { class: 'wordmark', src: '/static/wordmark.png', alt: 'SwiftRecs' }))
    : h('span', { class: 'logo' }, mark, m[1], h('em', {}, m[2])); };
const go = (hash) => { location.hash = hash; };
const day = (ts) => (typeof ts === 'number' && ts < 100000) ? 'date not recorded' : new Date(typeof ts === 'number' ? ts * 1000 : ts).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
const monthYear = (ts) => (typeof ts === 'number' && ts < 100000) ? 'date not recorded' : new Date(ts * 1000).toLocaleDateString(undefined, { month: 'short', year: 'numeric' });
// The same date as day(), with the time of day: for "last read from Remux" lines.
const dayTime = (ts) => new Date(ts * 1000).toLocaleString(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' });
const langName = (c) => CFG.languages[c] || (c || '').toUpperCase();
const icon = (d) => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true');
  s.innerHTML = `<path d="${d}" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>`; return s; };
const IC = { check: 'M5 12.5l4.5 4.5L19 7.5', x: 'M6 6l12 12M18 6L6 18', play: 'M8 5.5v13l11-6.5z', search: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-4.3-4.3',
  chevron: 'M6 9l6 6 6-6', filter: 'M4 6h16M7 12h10M10 18h4' };
// A chip or segment that is one of a set of choices: chosen state for the eye and for screen readers.
const pressed = (b, on) => { b.classList.toggle(b.classList.contains('chip') ? 's2' : 'on', !!on); b.setAttribute('aria-pressed', String(!!on)); };
// Posters and trailer thumbnails are clickable areas, not buttons: this makes them reachable and usable by keyboard too.
const clickable = (el, label) => {
  el.tabIndex = 0; el.setAttribute('role', 'button'); el.setAttribute('aria-label', label);
  el.addEventListener('keydown', (e) => { if (e.target === el && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); el.click(); } });
  return el;
};
// A row of mutually exclusive buttons (not links): [[key, label]], the chosen key, and what to do on a change.
const segmented = (label, opts, chosen, onPick) => {
  const box = h('div', { class: 'segmented', role: 'group', 'aria-label': label });
  put(box, opts.map(([k, text]) => { const b = h('button', { type: 'button', onclick: () => { [...box.children].forEach((c) => pressed(c, c === b)); onPick(k); } }, text);
    pressed(b, k === chosen); return b; }));
  return box;
};
// One card style for every page: a heading, an optional line of help, then the content.
const cardBox = (title, text, ...kids) => h('section', { class: 'statcard' }, h('header', {}, h('h3', {}, title)), text ? h('p', { class: 'hint' }, text) : null, kids);
// The on/off switch used everywhere instead of a bare checkbox.
const switchEl = (input, label, text) => h('label', { class: 'switch' }, input, h('i', {}), h('span', {}, h('b', {}, label), text ? h('small', {}, text) : null));

// ------------------------------------------------------------------ universe symbols
// Each universe gets its own drawn symbol and colour. These are original glyphs, not official logos.
const UNI = {
  'mcu': ['M12 2l8.5 5v10L12 22l-8.5-5V7zM12 7l4.3 2.5v5L12 17l-4.3-2.5v-5z', 'linear-gradient(135deg,#ff5a52,#a3121a)', '#fff'],
  'dceu': ['M13 2L4 14h7l-1 8 9-12h-7z', 'linear-gradient(135deg,#4d8dff,#0b2f8a)', '#fff'],
  'dcu': ['M12 3l2.6 5.6 6.1.7-4.5 4.2 1.2 6L12 16.5 6.6 19.5l1.2-6L3.300 9.300l6.100-.7z', 'linear-gradient(135deg,#6fb2ff,#1746b8)', '#fff'],
  'star-wars': ['M4 20L18 6M20 20L6 6M3 21l2-2M21 21l-2-2M12 2v3M10.500 3.500h3', 'linear-gradient(135deg,#ffe36b,#c99700)', '#1a1400'],
  'wizarding-world': ['M4 20L15 9M17 3l1 3 3 1-3 1-1 3-1-3-3-1 3-1z', 'linear-gradient(135deg,#b58cff,#4a1f9c)', '#fff'],
  'middle-earth': ['M12 5a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z', 'linear-gradient(135deg,#ffd978,#b27a12)', '#2b1a00'],
  'x-men': ['M5 4c2 5 3 11 3 16M11 3c1.500 5 2 12 2 18M17 4c0 5-.5 11-1 16', 'linear-gradient(135deg,#ffd84d,#1f4fbf)', '#101010'],
  'monsterverse': ['M3 20l4-9 3 5 3-11 3 9 2-4 3 10z', 'linear-gradient(135deg,#62d68a,#0d6b3a)', '#04210f'],
  'cop-universe': ['M12 2l7 3v6c0 5-3 9-7 11-4-2-7-6-7-11V5zM12 8l1.200 2.500 2.800.3-2 1.900.5 2.800-2.500-1.400-2.500 1.400.5-2.800-2-1.900 2.800-.3z', 'linear-gradient(135deg,#f0b429,#7a4a05)', '#221400'],
  'lcu': ['M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 2v5M12 17v5M2 12h5M17 12h5', 'linear-gradient(135deg,#ff6b6b,#5e0b12)', '#fff'],
  'yrf-spy': ['M12 5a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM12 9.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5zM12 2v3M12 19v3M2 12h3M19 12h3', 'linear-gradient(135deg,#ff9a3d,#8a2a05)', '#fff'],
  'mhcu': ['M5 21V11a7 7 0 0 1 14 0v10l-2.300-2-2.300 2-2.400-2-2.300 2-2.400-2zM9.500 11v1M14.500 11v1', 'linear-gradient(135deg,#c084fc,#3b0d63)', '#fff'],
  'spider-man': ['M12 2v20M3 7l18 10M21 7L3 17M12 6l5 3v6l-5 3-5-3V9z', 'linear-gradient(135deg,#ff4d4d,#1b3fa8)', '#fff'],
  'batman': ['M2 9c3 0 4.500 1.500 5 4 1-2 2-2.500 3-2.500L10.500 7l1.500 1.500L13.500 7l.5 3.500c1 0 2 .5 3 2.500.5-2.500 2-4 5-4-1 5-4.500 9-10 9S3 14 2 9z', 'linear-gradient(135deg,#ffd84d,#3a3a3a)', '#111'],
  'conjuring': ['M12 2v20M7 7h10M6 21h12', 'linear-gradient(135deg,#8b8b8b,#1c1c1c)', '#fff'],
  'alien-predator': ['M12 3c4 0 6 3.500 6 8s-2.500 10-6 10-6-5.500-6-10 2-8 6-8zM8.500 11l3 2M15.500 11l-3 2M12 16v2', 'linear-gradient(135deg,#7ee787,#0b3d1c)', '#04210f'],
  'star-trek': ['M12 2c3.500 6 5.500 12 6 19-2-3-4-4.500-6-5-2 .5-4 2-6 5 .5-7 2.500-13 6-19z', 'linear-gradient(135deg,#ffd978,#1f4fbf)', '#101010'],
  'planet-of-the-apes': ['M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM3 12c3-2 15-2 18 0M6.500 6.500c3 2 8 2 11 0M6.500 17.500c3-2 8-2 11 0', 'linear-gradient(135deg,#d6a25e,#5a3410)', '#1f1000'],
  'john-wick': ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 1v6M12 17v6M1 12h6M17 12h6', 'linear-gradient(135deg,#9aa0a6,#151515)', '#fff'],
  'rocky': ['M7 11V7a3 3 0 0 1 6 0v1h2a3 3 0 0 1 3 3v3a5 5 0 0 1-5 5H9a4 4 0 0 1-4-4v-2a2 2 0 0 1 2-2zM9 19v2h6v-2', 'linear-gradient(135deg,#ff5a52,#7a0d12)', '#fff'],
  'karate-kid': ['M3 12h18M3 12l3-3M3 12l3 3M21 12l-3-3M21 12l-3 3M12 8v8', 'linear-gradient(135deg,#ffe36b,#b3261e)', '#1a1400'],
  'hunger-games': ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM6 16c2-1 3-3 4-6l2 3 2-3c1 3 2 5 4 6', 'linear-gradient(135deg,#ffb347,#8a3b00)', '#201000'],
  'fast': ['M3 15l2-5h10l4 3 2 .5V16h-2M3 15v1h2M9 16h6M7 18a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM17 18a2 2 0 1 0 0-4 2 2 0 0 0 0 4z', 'linear-gradient(135deg,#6fb2ff,#0b2f8a)', '#fff'],
  'transformers': ['M4 4h16l-2 7 2 2-3 7h-10l-3-7 2-2zM9 9h6M10 14h4', 'linear-gradient(135deg,#b3b9c4,#b3261e)', '#111'],
  'bond': ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10zM12 11v2', 'linear-gradient(135deg,#f2f2f2,#6b6b6b)', '#111'],
  'jurassic': ['M3 18c3 0 4-2 5-5s3-6 7-6c2 0 4 1 6 1-1 2-3 2-5 2l1 2-3-1c-1 2-1 5-1 7M8 13l-2 5', 'linear-gradient(135deg,#ffd84d,#a3121a)', '#1a1400'],
  'mission-impossible': ['M12 21a6 6 0 1 0 0-12 6 6 0 0 0 0 12zM12 9V6c0-2 2-3 4-2M17 3l1 1M19 5.500l1.500-.5M17.500 7l1 1', 'linear-gradient(135deg,#ff6b6b,#2b2b2b)', '#fff'],
  'despicable-me': ['M8 3h8a3 3 0 0 1 3 3v12a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3zM12 7.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5zM5 10h4.500M14.500 10H19M9.500 16.500h5', 'linear-gradient(135deg,#ffe36b,#1f4fbf)', '#1a1400'],
  'shrek': ['M6 6L3 3M18 6l3-3M12 5a7 8 0 1 0 0 16 7 8 0 0 0 0-16zM9 12v1M15 12v1M9 16.500c2 1 4 1 6 0', 'linear-gradient(135deg,#b5e36b,#3d6b0d)', '#132400'],
  'westeros': ['M12 2l1.500 5h-3zM12 7v15M7 10h10M8 10c0 2-1 3-2 3M16 10c0 2 1 3 2 3', 'linear-gradient(135deg,#cfd6dd,#2b3440)', '#111'],
  'breaking-bad': ['M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.800 3h10.400a2 2 0 0 0 1.800-3l-5-9V3M7.500 15h9', 'linear-gradient(135deg,#7ee787,#14532d)', '#04210f'],
  'the-boys': ['M12 2l2.500 6.500L21 9l-5 4.500L17.500 21 12 17l-5.500 4L8 13.500 3 9l6.500-.5z', 'linear-gradient(135deg,#ff4d4d,#12203f)', '#fff'],
  'walking-dead': ['M12 3a7 7 0 0 0-4 12.700V19h8v-3.300A7 7 0 0 0 12 3zM9.500 10.500v1M14.500 10.500v1M10 19v2M14 19v2', 'linear-gradient(135deg,#b7a98a,#3f2f1a)', '#1a1206'],
  'arrowverse': ['M4 20L20 4M20 4h-6M20 4v6M4 20l1-5M4 20l5-1', 'linear-gradient(135deg,#62d68a,#0d6b3a)', '#04210f'],
};
const GENERIC_UNI = ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c2.8 2.6 2.8 15.400 0 18M12 3c-2.800 2.600-2.800 15.400 0 18', 'var(--gold-shine)', '#2b1a00'];
const SERIES_GLYPH = ['M4 6h12v12H4zM8 3h12v12', 'var(--gold-shine)', '#2b1a00'];
function glyph(kind, id, cls = '') {
  const [d, bg, ink] = kind === 'universe' ? (UNI[id] || GENERIC_UNI) : SERIES_GLYPH;
  return h('span', { class: 'glyph ' + cls, style: `background:${bg};color:${ink}` }, icon(d));
}

// ------------------------------------------------------------------ ratings on posters
const STAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#f0b429" d="M12 2.6l2.9 6 6.5.9-4.7 4.600 1.100 6.500L12 17.500l-5.800 3.100 1.100-6.500L2.600 9.500l6.500-.9z"/></svg>';
const TOMATO = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="14" r="8" fill="#e5352b"/><path fill="#3f9c35" d="M11.300 3h1.400v4h-1.400zM12 8c-1-2.400-3-3.200-5-2.800 1.200.8 2 1.800 2.400 3zM12 8c1-2.400 3-3.200 5-2.800-1.200.8-2 1.800-2.400 3z"/></svg>';
const SPLAT = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#6aa84f" d="M12 4c2 0 3 2 5 2.500 2.500.6 4 2.500 4 5 0 2-1.500 3-1.500 5 0 2.500-2 4-4.500 4-1.500 0-2-1-3-1s-1.500 1-3 1c-2.500 0-4.500-1.500-4.500-4 0-2-1.500-3-1.500-5 0-2.500 1.500-4.400 4-5C9 6 10 4 12 4z"/></svg>';
const POPCORN = '<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#f6c443" d="M5 10a3 3 0 0 1 3.600-2.900A3.400 3.400 0 0 1 12 4.500a3.400 3.400 0 0 1 3.400 2.600A3 3 0 0 1 19 10z"/><path fill="#e5352b" d="M5.200 10h13.600L17.300 21H6.700z"/><path fill="#fff" d="M8.600 10h2.100l.4 11H9.400zM13.300 10h2.100l-.8 11h-1.700z"/></svg>';
const POPCORN_SPILL = '<svg viewBox="0 0 24 24" aria-hidden="true"><g transform="rotate(-62 12 14)"><path fill="#6aa84f" d="M6 9h12l-1.400 11H7.400z"/><path fill="#d9ead3" d="M9.200 9h1.900l.3 11H9.900zM13 9h1.900l-.7 11h-1.500z"/></g><circle cx="18.500" cy="18.500" r="1.900" fill="#c9b458"/><circle cx="21" cy="14.500" r="1.500" fill="#c9b458"/><circle cx="15" cy="21" r="1.500" fill="#c9b458"/></svg>';
const popcorn = (score) => pic(parseInt(score, 10) >= 60 ? POPCORN : POPCORN_SPILL);
const pic = (markup) => { const s = document.createElement('span'); s.className = 'pic'; s.innerHTML = markup; return s; };
const tomato = (rt) => pic(parseInt(rt, 10) >= 60 ? TOMATO : SPLAT);
// Rotten Tomatoes scores are fetched only for posters that scroll into view, in small batches.
const RATE = { pending: new Set(), els: new Map(), cache: {}, timer: null };
const rateObserver = 'IntersectionObserver' in window ? new IntersectionObserver((entries) => {
  for (const e of entries) if (e.isIntersecting) { rateObserver.unobserve(e.target); wantScore(e.target); }
}, { rootMargin: '250px' }) : null;
function fillScore(el, sc) {
  if (!sc || el.querySelector('.rt')) return;
  if (sc.rt) el.append(h('span', { class: 'rt', title: 'Rotten Tomatoes critics' }, tomato(sc.rt), sc.rt));
  if (sc.rt_audience) el.append(h('span', { class: 'rt', title: 'Rotten Tomatoes audience' }, popcorn(sc.rt_audience), sc.rt_audience));
}
function wantScore(el) {
  const k = el.dataset.rate;
  if (k in RATE.cache) return fillScore(el, RATE.cache[k]);
  if (!RATE.els.has(k)) RATE.els.set(k, []);
  RATE.els.get(k).push(el); RATE.pending.add(k);
  clearTimeout(RATE.timer); RATE.timer = setTimeout(flushScores, 350);
}
async function flushScores() {
  const keys = [...RATE.pending].slice(0, 40);
  keys.forEach((k) => RATE.pending.delete(k));
  if (!keys.length || !ME) return;
  try {
    const { scores } = await api('/api/scores', { items: keys });
    for (const k of keys) { RATE.cache[k] = scores[k] || null; (RATE.els.get(k) || []).forEach((el) => fillScore(el, RATE.cache[k])); RATE.els.delete(k); }
  } catch { keys.forEach((k) => RATE.els.delete(k)); }
  if (RATE.pending.size) RATE.timer = setTimeout(flushScores, 200);
}
// The rating badge for a poster or banner: star and TMDB score now, tomato and score when it arrives.
function rateEl(it, cls = '') {
  if (!(it.vote > 0) || !it.id || (it.votes !== undefined && it.votes < 5)) return null;
  const el = h('span', { class: 'rate ' + cls, 'data-rate': `${it.type}:${it.id}` }, h('span', { class: 'st', title: 'TMDB rating' }, pic(STAR), it.vote.toFixed(1)));
  if (CFG.rt && rateObserver) rateObserver.observe(el);
  return el;
}

// ------------------------------------------------------------------ cards
async function rate(it, value, source = 'thumb') { await api('/api/rate', { type: it.type, id: it.id, value, source }); }

const TODAY = (() => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; })();   // local date, not UTC
const unreleased = (it) => !!it.date && it.date > TODAY;
function card(it, opts = {}) {
  const el = h('article', { class: 'card' });
  if (unreleased(it)) opts = { ...opts, badge: 'Coming ' + new Date(it.date + 'T00:00').toLocaleDateString(undefined, { day: 'numeric', month: 'short' }), badgeCls: 'b-soon', quick: false };
  const putBack = (parent, next) => () => { (next && next.parentNode === parent) ? parent.insertBefore(el, next) : parent.append(el); };
  const quick = opts.quick === false ? null : h('div', { class: 'quick' },
    h('button', { class: opts.wanted ? 'on' : '', title: 'Watchlist', 'aria-label': 'Add to or remove from your watchlist', onclick: async (e) => {
      e.stopPropagation(); const b = e.currentTarget; const now = !b.classList.contains('on');
      await rate(it, now ? 'want' : 'unwant'); b.classList.toggle('on', now);
      const back = !now && opts.wanted ? putBack(el.parentNode, el.nextSibling) : null; if (back) el.remove();
      toast(now ? `"${it.title}" added to your watchlist` : `"${it.title}" removed from your watchlist`, 6000,
        ['Undo', async () => { await rate(it, now ? 'unwant' : 'want'); b.classList.toggle('on', !now); if (back) back(); }]); } }, icon('M6 3h12v18l-6-4-6 4z')),
    h('button', { title: 'I have already watched this', 'aria-label': 'Mark as watched', onclick: async (e) => {
      e.stopPropagation(); await rate(it, 'seen');
      if (opts.onSeen) { opts.onSeen(el);
        return toast(`"${it.title}" marked as watched`, 7000, ['Undo', async () => { await rate(it, 'unseen'); if (opts.onUnseen) opts.onUnseen(el); }]); }
      const back = putBack(el.parentNode, el.nextSibling); el.remove();
      toast(`"${it.title}" marked as watched`, 7000, ['Undo', async () => { await rate(it, 'unseen'); back(); }]); } }, icon(IC.check)),
    h('button', { title: 'Not for me', 'aria-label': 'Not for me', onclick: async (e) => {
      e.stopPropagation(); await rate(it, 'no');
      const back = putBack(el.parentNode, el.nextSibling); el.remove();
      toast(`Fewer like "${it.title}"`, 7000, ['Undo', async () => { await rate(it, 'clear'); back(); }]); } }, icon(IC.x)));
  el.append(clickable(h('div', { class: 'art', onclick: opts.onclick || (() => go(`#/title/${it.type}/${it.id}`)) },
      it.poster ? h('img', { src: IMG + 'w342' + it.poster, alt: '', loading: 'lazy' }) : h('div', { class: 'noart' }, it.title),
      opts.badge ? h('span', { class: 'badge ' + (opts.badgeCls || '') }, opts.badge) : null, quick, rateEl(it),
      opts.progress ? h('span', { class: 'prog' }, h('i', { style: `width:${Math.max(4, Math.round(opts.progress * 100))}%` })) : null), opts.label || `Open ${it.title}`),
    h('div', { class: 'name', title: it.title }, it.title),
    h('div', { class: 'sub', title: it.audio_note || null }, opts.note || [it.year, it.audio_note || (it.type === 'tv' ? 'Series' : 'Movie')].filter(Boolean).join(' · ')));
  return el;
}
const RATED = { love: 'Loved', like: 'Liked', ok: 'Fine', no: 'No' };
function rateCard(it, onChange, initial = null, note = null) {
  let state = null;
  const set = async (value, quiet) => {
    votes.remove();
    const was = state; state = value === 'clear' ? null : value;
    if (!quiet && was !== state) toast(state ? `"${it.title}": ${RATED[state]}` : `"${it.title}": rating removed`, 5000, ['Undo', () => set(was || 'clear', true)]);
    if (onChange) onChange(was, state);
    el.className = 'card ' + (state ? 'rated-' + state : '');
    art.querySelector('.badge')?.remove();
    if (state) art.append(h('span', { class: 'badge b-' + state }, RATED[state]));
    await rate(it, value, 'onboard');
  };
  const btn = (label, v) => h('button', { onclick: (e) => { e.stopPropagation(); set(v); } }, label);
  // Opening the title page from the setup wizard uses a new tab, so the wizard is not lost.
  const open = h('button', { class: 'ghost open', onclick: (e) => { e.stopPropagation();
    const hash = `#/title/${it.type}/${it.id}`;
    document.querySelector('header.top') ? go(hash) : window.open(location.pathname + hash, '_blank'); } }, 'Open page');
  const votes = h('div', { class: 'votes' }, btn('Loved it', 'love'), btn('Liked it', 'like'), btn('It was fine', 'ok'), btn('Not for me', 'no'), btn("Haven't seen", 'clear'), open);
  // Here the poster is for rating, not for opening the title: tap on touch screens, hover with a mouse.
  const el = card(it, { quick: false, note, label: `Rate ${it.title}`, onclick: () => { if (!art.querySelector('.votes')) art.append(votes); } });
  const art = el.querySelector('.art');
  if (initial && RATED[initial]) { state = initial; el.className = 'card rated-' + initial; art.append(h('span', { class: 'badge b-' + initial }, RATED[initial])); }
  if (matchMedia('(hover: hover)').matches) {
    art.addEventListener('mouseenter', () => art.append(votes));
    art.addEventListener('mouseleave', () => votes.remove());
  }
  return el;
}
const rowEl = (row, opts) => h('section', { class: 'row', 'data-row': row.id || '' },
  h('div', { class: 'rowhead' }, h('h2', {}, row.title), row.subtitle ? h('span', {}, row.subtitle) : null),
  h('div', { class: 'strip' }, row.items.map((it) => card(it, typeof opts === 'function' ? opts(it) : opts))));
const gridEl = (items, opts) => h('div', { class: 'grid' }, items.map((it) => card(it, typeof opts === 'function' ? opts(it) : opts)));

// ------------------------------------------------------------------ shell
// Main destinations: across the top on wide screens, as a bottom tab bar on phones. [href, label, section, icon]
const NAV = [['#/home', 'Home', 'home', 'M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z'],
  ['#/discover', 'Discover', 'discover', 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-4.3-4.3'],
  ['#/releases', 'Releases', 'releases', 'M4 6h16v14H4zM4 10h16M8 3v5M16 3v5'],
  ['#/catalogs', 'Catalogs', 'catalogs', 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z'],
  ['#/watchlist', 'Watchlist', 'watchlist', 'M6 3h12v18l-6-4-6 4z']];
// The bottom bar has room for five: Watchlist moves under "Me" there.
const TABBAR = [...NAV.slice(0, 4), ['#/profile', 'Me', 'me', 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0']];
// Everything personal lives in the profile menu (the avatar), so the top bar never runs out of room.
const MENU = [['#/profile', 'Profile'], ['#/taste', 'My taste'], ['#/history', 'History'], ['#/preferences', 'Preferences'], ['#/import', 'Imported titles']];
// Which top-level section a page belongs to. Title, person and search pages belong to none, everywhere.
function navSection(cur) {
  const p = cur.split('/')[1] || 'home';
  if (['home', 'discover', 'releases', 'catalogs', 'watchlist'].includes(p)) return p;
  if (p === 'franchise') return 'catalogs';
  if (['profile', 'taste', 'history', 'preferences', 'import', 'admin'].includes(p)) return 'me';
  return '';
}
let HEAD = null;
let SEARCHSEQ = 0;
function buildHeader() {
  // Built once and kept, so typing in the search box is never interrupted by a page change.
  const search = h('input', { type: 'search', class: 'search', placeholder: 'Search movies and series', 'aria-label': 'Search movies and series' });
  let timer;
  const run = () => {
    const q = search.value.trim();
    if (!q) return;
    history.replaceState(null, '', '#/search/' + encodeURIComponent(q));
    viewSearch(q);
  };
  search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(run, 500); });   // waits for a pause in typing
  search.addEventListener('keydown', (e) => { if (e.key === 'Enter') { clearTimeout(timer); run(); } if (e.key === 'Escape') search.blur(); });
  // On mid-size screens the search box folds into an icon and opens in place of the navigation.
  search.addEventListener('blur', () => { if (!search.value.trim()) head.classList.remove('searching'); });
  const searchBtn = h('button', { class: 'ghost iconbtn searchbtn', 'aria-label': 'Search', title: 'Search', onclick: () => { head.classList.add('searching'); search.focus(); } }, icon(IC.search));
  const nav = h('nav', { 'aria-label': 'Main' });
  const back = h('button', { class: 'back ghost iconbtn', 'aria-label': 'Back', title: 'Back', onclick: () => (history.length > 1 ? history.back() : go('#/home')) }, icon('M15 5l-7 7 7 7'));
  const menu = h('div', { class: 'menu', role: 'menu', hidden: true });
  const setMenu = (open) => { menu.hidden = !open; user.setAttribute('aria-expanded', String(open)); if (open) menu.querySelector('a')?.focus(); };
  const user = h('button', { class: 'user', 'aria-haspopup': 'menu', 'aria-expanded': 'false', title: 'Your profile and settings', onclick: (e) => { e.stopPropagation(); setMenu(menu.hidden); } },
    h('span', { class: 'avatar sm' }, (ME?.name || '?')[0].toUpperCase()), h('span', { class: 'uname' }, ME?.name || ''), icon(IC.chevron));
  const usermenu = h('div', { class: 'usermenu' }, user, menu);
  menu.addEventListener('click', (e) => { if (e.target.closest('a, button')) setMenu(false); });
  menu.addEventListener('keydown', (e) => {
    const items = [...menu.querySelectorAll('a, button')]; const i = items.indexOf(document.activeElement);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); items[(i + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length].focus(); }
    if (e.key === 'Escape') { setMenu(false); user.focus(); }
  });
  document.addEventListener('click', (e) => { if (!usermenu.contains(e.target)) setMenu(false); });
  const head = h('header', { class: 'top' }, back, h('a', { href: '#/home', class: 'brand', title: 'Home' }, logo()), nav, search, searchBtn, usermenu);
  return { head, nav, search, back, user, menu, setMenu, tabbar: h('nav', { class: 'tabbar', 'aria-label': 'Main' }) };
}
function shell(...content) {
  HEAD = HEAD || buildHeader();
  const cur = location.hash || '#/home';
  const sec = navSection(cur);
  const here = (key) => (key === sec ? { class: 'on', 'aria-current': 'page' } : {});
  put(HEAD.nav, NAV.map(([href, label, key]) => h('a', { href, ...here(key) }, label)));
  put(HEAD.tabbar, TABBAR.map(([href, label, key, d]) => h('a', { href, ...here(key === 'me' && sec === 'watchlist' ? 'watchlist' : key) }, icon(d), h('span', {}, label))));
  HEAD.user.classList.toggle('on', sec === 'me');
  HEAD.setMenu(false);
  const page = '#/' + (cur.split('/')[1] || '');
  put(HEAD.menu, [...MENU, ...(ME?.is_admin ? [['#/admin', 'Admin']] : [])].map(([href, label]) =>
    h('a', { href, role: 'menuitem', class: page === href ? 'on' : '', 'aria-current': page === href ? 'page' : null }, label)),
    h('hr', {}), h('button', { type: 'button', role: 'menuitem', class: 'ghost', onclick: signOut }, 'Sign out'));
  HEAD.back.hidden = cur === '#/home' || cur.startsWith('#/home/') || cur === '#/';   // nothing to go back to from the start page
  if (document.activeElement !== HEAD.search) {   // a search link fills the box; any other page empties it
    let q = '';
    if (cur.startsWith('#/search/')) { try { q = decodeURIComponent(cur.slice(9)); } catch { q = cur.slice(9); } }
    HEAD.search.value = q;
    HEAD.head.classList.toggle('searching', !!q);
  }
  const main = h('main', {}, content);
  if (HEAD.head.parentNode === $app) { while (HEAD.head.nextSibling) HEAD.head.nextSibling.remove(); $app.append(main, HEAD.tabbar); }
  else $app.replaceChildren(HEAD.head, main, HEAD.tabbar);
  window.scrollTo(0, 0);
  return main;
}

// ------------------------------------------------------------------ setup + sign in
async function viewSetup(editing = false) {
  const cur = editing ? await api('/api/settings') : {};
  const f = (ph, val = '', type = 'text') => h('input', { type, placeholder: ph, 'aria-label': ph, value: val, autocomplete: 'off' });
  const url = f('Remux address, e.g. http://192.168.1.10:3020', cur.remux_url);
  const key = f(cur.has_remux_api_key ? 'Remux API key (saved, leave blank to keep)' : 'Remux API key', '', 'password');
  const tm = f(cur.has_tmdb_api_key ? 'TMDB API key (saved, leave blank to keep)' : 'TMDB API key (free)', '', 'password');
  const omdb = f(cur.has_omdb_api_key ? 'OMDb API key (saved, leave blank to keep)' : 'Optional: OMDb API key', '', 'password');
  const ext = f('Optional: Remux address from outside your home', cur.remux_external_url !== cur.remux_url ? cur.remux_external_url : '');
  const err = h('div', { class: 'err', role: 'alert' });
  const btn = h('button', { class: 'primary', type: 'submit' }, 'Test and save');
  const form = h('form', { class: 'statcard form', onsubmit: async (e) => {
    e.preventDefault(); btn.disabled = true; err.textContent = ''; btn.textContent = 'Checking…';
    try {
      const r = await api('/api/setup', { remux_url: url.value, remux_api_key: key.value, tmdb_api_key: tm.value, omdb_api_key: omdb.value, remux_external_url: ext.value });
      CFG.configured = true; toast(`Connected. Found ${r.users} Remux users.`);
      editing ? go('#/admin') : viewLogin();
    } catch (ex) { err.textContent = ex.message; }
    btn.disabled = false; btn.textContent = 'Test and save';
  } }, h('h1', {}, logo()), h('p', { class: 'dim' }, editing ? 'Connection settings' : 'Connect SwiftRecs to your Remux server to get started.'),
    url, h('p', { class: 'hint' }, 'Create the API key in the Remux dashboard under API keys. It lets SwiftRecs read watch history for every user.'), key,
    h('p', { class: 'hint' }, 'A free TMDB key supplies posters, details and discovery.'), tm,
    h('p', { class: 'hint' }, 'A free OMDb key (omdbapi.com) adds Rotten Tomatoes, IMDb and Metacritic scores to title pages. Leave blank to skip.'), omdb, ext, err, btn,
    editing ? h('button', { class: 'ghost', type: 'button', onclick: () => go('#/admin') }, 'Cancel') : null);
  $app.replaceChildren(h('div', { class: 'center' }, form));
}
function viewLogin() {
  HEAD = null;
  const user = h('input', { type: 'text', id: 'login-user', placeholder: 'Username', autocomplete: 'username' });
  const pass = h('input', { type: 'password', id: 'login-pass', placeholder: 'Password', autocomplete: 'current-password' });
  const err = h('div', { class: 'err', role: 'alert' });
  const btn = h('button', { class: 'primary', type: 'submit' }, 'Sign in');
  $app.replaceChildren(h('div', { class: 'center' }, h('form', { class: 'statcard form', onsubmit: async (e) => {
    e.preventDefault(); btn.disabled = true; err.textContent = '';
    try { await api('/api/login', { username: user.value, password: pass.value }); await start(); }
    catch (ex) { err.textContent = ex.message; btn.disabled = false; }
  } }, h('h1', {}, logo()), h('p', { class: 'dim' }, 'Sign in with your Remux account.'),
    h('label', { class: 'sr', for: 'login-user' }, 'Username'), user, h('label', { class: 'sr', for: 'login-pass' }, 'Password'), pass, err, btn)));
  user.focus();
}

// ------------------------------------------------------------------ taste setup (3 steps)
function chipSet(options, state, cycle) {
  return h('div', { class: 'chips' }, options.map(([code, name]) => {
    const chip = h('button', { type: 'button', class: 'chip', onclick: () => { state[code] = cycle(state[code]); paint(); } });
    const paint = () => { const v = state[code] || 0; chip.className = 'chip' + (v >= 1 ? ' s2' : v ? ' s1' : '');
      chip.setAttribute('aria-pressed', v >= 1 ? 'true' : v ? 'mixed' : 'false');
      put(chip, name, v && cycle(0) === 0.5 ? h('small', {}, v >= 1 ? 'a lot' : 'sometimes') : null); };
    paint(); return chip;
  }));
}
// "Dubbed into": one switch per language the person watches in. Examples name where dubs into it usually come from.
const DUB_EXAMPLES = { hi: ['te', 'ta', 'ko', 'ja'], en: ['ko', 'ja', 'es', 'hi'], ta: ['te', 'ml', 'hi', 'en'], te: ['ta', 'kn', 'hi', 'en'],
  ml: ['ta', 'te', 'hi', 'en'], kn: ['te', 'ta', 'hi', 'en'] };
function dubExample(l) {
  const src = (DUB_EXAMPLES[l] || ['en', 'ko', 'ja', 'hi']).filter((x) => x !== l).slice(0, 4).map(langName);
  return `${src.slice(0, -1).join(', ')} or ${src[src.length - 1]} titles with ${langName(l)} audio`;
}
function dubSwitches(all, langs, dub, onChange) {
  const box = h('div', { class: 'switches' });
  box.repaint = () => {
    const chosen = all.map(([code]) => code).filter((l) => langs[l] > 0);
    put(box, chosen.length ? chosen.map((l) => {
      const input = h('input', { type: 'checkbox', checked: !!dub[l], onchange: () => { dub[l] = input.checked ? 1 : 0; if (onChange) onChange(); } });
      return h('label', { class: 'switch' }, input, h('i', {}), h('span', {}, h('b', {}, `${langName(l)} — also show titles dubbed into ${langName(l)}`), h('small', {}, dubExample(l))));
    }) : h('p', { class: 'hint' }, 'Choose the languages you watch in first.'));
  };
  box.repaint();
  return box;
}
// The dub languages to save: switched on, and still one of the languages they watch in.
const dubChosen = (langs, dub) => Object.keys(dub).filter((l) => dub[l] && langs[l] > 0).sort();

// The two language cards, identical in the setup and in Preferences: what they watch in, and which of those they also watch dubbed.
function languageCards(langs, dub, onChange) {
  const all = Object.entries(CFG.languages);
  const switches = dubSwitches(all, langs, dub, onChange);
  const chips = chipSet(all, langs, (v) => (v >= 1 ? 0 : v ? 1 : 0.5));
  chips.addEventListener('click', () => setTimeout(() => { switches.repaint(); if (onChange) onChange(); }, 0));
  return [cardBox('Languages you watch in', 'Tap once for "sometimes", twice for "a lot", a third time to remove. This sets the language mix of your rows.', chips),
    cardBox('Dubbed titles', 'For each language you watch in, choose whether to also get titles made in other languages that are available dubbed into it. Which audio track plays is chosen by Remux: set your preferred audio language in your Remux user settings.', switches)];
}
// Posters to rate, a search for favourites that are not shown, and "Show me more". Used by the setup and by "Rate more titles".
function ratingPicker(paintCount) {
  let count = 0;
  const grid = h('div', { class: 'grid' }, spinner());
  const search = h('input', { type: 'search', placeholder: 'Search for any movie or series you love…', 'aria-label': 'Search for a movie or series to rate' });
  const more = h('button', { onclick: () => load() }, 'Show me more');
  const ratable = (it) => rateCard(it, (was, now) => { if (!was && now) count++; if (was && !now) count--; paintCount(count); });
  const load = async () => {
    more.disabled = true;
    try { const { items, rated } = await api('/api/onboarding/titles'); count = rated; paintCount(count); put(grid, items.map(ratable)); }
    catch (ex) { put(grid, empty('Could not load titles', ex.message)); }
    more.disabled = false;
  };
  let timer;
  search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(async () => {
    const q = search.value.trim();
    if (!q) return load();
    const { items } = await api('/api/search?q=' + encodeURIComponent(q));
    if (search.value.trim() !== q) return;
    const group = (label, list) => (list.length ? [h('h2', { class: 'section span' }, label), ...list.map(ratable)] : []);
    put(grid, items.length ? [...group('Movies', items.filter((i) => i.type === 'movie')), ...group('Series', items.filter((i) => i.type === 'tv'))]
      : empty('Nothing found', 'Try another spelling.'));
  }, 500); });
  load();
  return [h('div', { class: 'searchbox' }, h('b', {}, 'A favourite not shown here?'), search), grid, h('div', { class: 'centerline' }, more)];
}
// The setup's bottom bar: Back (except on the first step), where they are, and the way forward.
function wizardBar(bar, back, middle, next) {
  put(bar, back ? h('button', { class: 'ghost', onclick: back }, 'Back') : h('span', {}), middle, next);
}
const wizardSteps = (step) => h('div', { class: 'steps', 'aria-hidden': 'true' }, [1, 2, 3].map((i) => h('i', { class: i <= step ? 'on' : '' })));
let ONBOARD_IMPORT = null;   // what was found on the server during setup, so Back from step 3 returns there

async function viewOnboarding(step = 1) {
  const wrap = h('div', { class: 'wizard' });
  const bar = h('div', { class: 'bar' });
  const steps = wizardSteps(step);
  const where = (extra) => h('span', { class: 'dim' }, `Step ${step} of 3` + (extra ? ` · ${extra}` : ''));
  $app.replaceChildren(wrap, bar);
  window.scrollTo(0, 0);

  if (step === 1) {
    const langs = { ...(ME.langs || {}) };
    const dubLangs = Object.fromEntries((ME.dub?.langs || []).map((l) => [l, 1]));
    wrap.append(h('h1', {}, `Hi ${ME.name}. What languages do you watch in?`), steps, ...languageCards(langs, dubLangs));
    wizardBar(bar, null, where(), h('button', { class: 'primary', onclick: async () => {
      const picked = Object.fromEntries(Object.entries(langs).filter(([, v]) => v > 0));
      if (!Object.keys(picked).length) return toast('Pick at least one language');
      const chosen = dubChosen(picked, dubLangs);
      const dub = { enabled: chosen.length > 0, langs: chosen };
      await api('/api/profile/languages', { langs: picked }); await api('/api/profile/dub', { langs: chosen });
      ME.langs = picked; ME.dub = dub; viewOnboarding(2);
    } }, 'Next'));
  }

  if (step === 2) {
    const picked = new Set(ME.groups || []);
    const box = h('div', { class: 'groups' }, spinner());
    wrap.append(h('h1', {}, 'What are you usually in the mood for?'), steps, h('p', { class: 'dim' }, 'Pick as many as you like.'), box);
    wizardBar(bar, () => viewOnboarding(1), where(), h('button', { class: 'primary', onclick: async () => {
      await api('/api/profile/groups', { groups: [...picked] }); ME.groups = [...picked];
      const imp = await api('/api/import').catch(() => null);
      ONBOARD_IMPORT = imp && imp.groups.some((g) => g.items.length) ? imp : null;
      ONBOARD_IMPORT ? viewImport(true, ONBOARD_IMPORT) : viewOnboarding(3); } }, 'Next'));
    const { groups } = await api('/api/onboarding/groups');
    put(box, groups.map((g) => {
      const el = h('button', { type: 'button', class: 'group', onclick: () => {
        picked.has(g.key) ? picked.delete(g.key) : picked.add(g.key); pressed(el, picked.has(g.key)); } },
        h('div', { class: 'ex' }, g.examples.map((e) => h('img', { src: IMG + 'w185' + e.poster, alt: '', loading: 'lazy' }))), h('b', {}, g.label));
      pressed(el, picked.has(g.key));
      return el;
    }));
  }

  if (step === 3) {
    const counter = where();
    const paintCount = (n) => (counter.textContent = `Step 3 of 3 · ${n ? `${n} rated` : 'Rate a few you have seen'}`);
    paintCount(0);
    wrap.append(h('h1', {}, 'Tell us what you have seen'), steps,
      h('p', { class: 'dim' }, 'Tap a poster and say how you felt. More ratings mean better picks.'), ...ratingPicker(paintCount));
    wizardBar(bar, () => (ONBOARD_IMPORT ? viewImport(true, ONBOARD_IMPORT) : viewOnboarding(2)), counter,
      h('button', { class: 'primary', onclick: async () => { await api('/api/onboarding/done', {}); ME.onboarded = true; location.hash = '#/home'; route(true); } }, 'See my picks'));
  }
}
// "Rate more titles", opened again later from My taste or Preferences: a normal page with the header and a way back.
function viewRateMore() {
  const count = h('p', { class: 'dim' });
  const paintCount = (n) => (count.textContent = (n ? `${n} titles rated so far. ` : '') + 'Tap a poster and say how you felt. More ratings mean better picks.');
  paintCount(0);
  shell(h('div', { class: 'pad' }, h('h1', { class: 'pagetitle' }, 'Rate more titles'), count,
    h('div', { class: 'actions' }, h('button', { onclick: () => go('#/taste') }, 'Back to my taste')), ...ratingPicker(paintCount)));
}

// ------------------------------------------------------------------ home (tabs)
// Releases is a main section of its own (top bar and phone tab bar), so it is not repeated here.
const TABS = [['foryou', 'For you'], ['new', "What's new"], ['following', 'Your stuff'], ['trailers', 'Trailers'], ['stats', 'Stats']];
async function viewHome(tab = 'foryou', refresh = false) {
  const body = h('div', {}, spinner());
  shell(h('div', { class: 'tabs' }, TABS.map(([k, label]) => h('a', { href: '#/home/' + k, class: k === tab ? 'on' : '', 'aria-current': k === tab ? 'page' : null }, label))), body);
  try {
    if (tab === 'foryou') {
      const { rows } = await api('/api/recs' + (refresh ? '?refresh=1' : ''));
      if (!rows.length) return body.replaceChildren(empty('No picks yet', 'Open My taste and rate a few titles.'));
      const hero = rows[0].items.find((i) => i.backdrop) || rows[0].items[0];
      body.replaceChildren(h('section', { class: 'hero', style: hero.backdrop ? `background-image:url(${IMG}w1280${hero.backdrop})` : '' },
        h('div', { class: 'heroin' }, h('span', { class: 'kicker' }, 'Top pick for you'), h('h1', {}, hero.title), rateEl(hero, 'inline'),
          h('p', {}, (hero.overview || '').slice(0, 210) + ((hero.overview || '').length > 210 ? '…' : '')),
          h('div', { class: 'actions' }, h('button', { class: 'primary', onclick: () => go(`#/title/${hero.type}/${hero.id}`) }, 'View details'),
            h('span', { class: 'why' }, hero.why || '')))),
        ...rows.map((r) => rowEl(r, r.id === 'rewatch' ? (it) => ({ quick: false, note: it.why }) : undefined)));
      // Continue watching always comes first, read live from Remux.
      api('/api/continue').then(({ items }) => {
        if (!items.length || !body.isConnected) return;
        body.querySelector('.hero').after(rowEl({ id: 'continue', title: 'Continue watching', items },
          (it) => ({ quick: false, note: it.note, progress: it.progress })));
      }).catch(() => {});
      api('/api/watchlist').then(({ items }) => {
        if (!items.length || !body.isConnected) return;
        (body.querySelector('[data-row="continue"]') || body.querySelector('.hero')).after(
          rowEl({ id: 'watchlist', title: 'Your watchlist', subtitle: 'Saved for later', items: items.slice(0, 30) }, { wanted: true }));
      }).catch(() => {});
      api('/api/onboarding/titles').then(({ items }) => {
        if (items.length < 6 || !body.isConnected) return;
        const strip = h('div', { class: 'strip' }, items.slice(0, 24).map((it) => rateCard(it)));
        const section = h('section', { class: 'row' }, h('div', { class: 'rowhead' }, h('h2', {}, 'Seen any of these?'),
          h('span', {}, 'Tap a poster to rate it. Every rating sharpens your picks.')), strip);
        (body.querySelector('[data-row="top-tv"]') || body.querySelector('[data-row="top-movies"]') || body.lastChild).after(section);
      }).catch(() => {});
    } else if (tab === 'new') {
      const { rows } = await api('/api/new');
      body.replaceChildren(...(rows.length ? rows.map((r) => rowEl(r, (it) => (r.id === 'coming' ? { note: day(it.date), quick: false } : {})))
        : [empty('Nothing new found', 'Check your languages in My taste.')]));
    } else if (tab === 'following') {
      const t = await api('/api/tracking');
      const rows = t.rows.map((r) => rowEl(r, (it) => ({ quick: r.quick,
        note: [it.note, ['upcoming', 'new-eps'].includes(r.id) && it.date ? day(it.date) : (r.id === 'revisit' ? '' : it.year)].filter(Boolean).join(' · ') })));
      const mine = t.franchise_list.length ? h('section', { class: 'pad' }, h('h2', { class: 'section' }, 'Your franchises'),
        h('div', { class: 'chips small' }, t.franchise_list.map((f) => h('a', { class: 'chip withglyph', href: `#/franchise/${f.kind}/${f.id}` },
          glyph(f.kind, f.id, 'tiny'), f.name, f.total ? h('small', {}, `${f.seen} of ${f.total}`) : null)))) : null;
      put(body, mine, rows.length ? rows : empty('Nothing here yet',
        'Once you have watched or rated a few movies and series, this page fills with new episodes, the latest movies from franchises you follow, and older favourites worth revisiting.'));
    } else if (tab === 'trailers') {
      const { items } = await api('/api/trailers');
      body.replaceChildren(items.length ? h('div', { class: 'trailers pad' }, items.map((it) => h('article', { class: 'trailer' },
        clickable(h('div', { class: 'thumb', style: `background-image:url(${it.backdrop ? IMG + 'w780' + it.backdrop : 'https://i.ytimg.com/vi/' + it.youtube + '/hqdefault.jpg'})`,
          onclick: () => playTrailer(it.youtube, it.title) }, h('span', { class: 'playbtn' }, icon(IC.play))), `Play the trailer for ${it.title}`),
        h('a', { class: 'name', href: `#/title/${it.type}/${it.id}` }, it.title),
        h('div', { class: 'sub' }, [it.year, it.type === 'tv' ? 'Series' : 'Movie', langName(it.lang)].filter(Boolean).join(' · ')))))
        : empty('No trailers found'));
    } else if (tab === 'stats') {
      await renderStats(body);
    }
  } catch (ex) { body.replaceChildren(empty('Could not load this', ex.message)); }
}
// ------------------------------------------------------------------ stats
async function renderStats(body) {
  const s = await api('/api/stats');
  const DAY = 86400000, now = new Date();
  const dayKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const RANGES = [['all', 'All time'], ['year', String(now.getFullYear())], ['90', 'Last 90 days'], ['30', 'Last 30 days']];
  let range = 'all';
  const out = h('div', {});
  const plural = (n, w) => `${n.toLocaleString()} ${w}${n === 1 ? '' : (w.endsWith('s') ? 'es' : 's')}`;
  // One vertical bar chart: thin rounded bars on a shared baseline, value on hover and above the tallest.
  const columns = (data, opts = {}) => {
    const max = Math.max(1, ...data.map((d) => d.v));
    return h('div', { class: 'cols-chart' + (opts.dense ? ' dense' : '') }, data.map((d) => h('div', { class: 'col', title: `${d.full || d.label}: ${opts.fmt ? opts.fmt(d.v) : d.v}` },
      h('span', { class: 'val' + (d.v === max && d.v ? ' peak' : '') }, d.v ? (opts.fmt ? opts.fmt(d.v) : d.v) : ''),
      h('i', { style: `height:${d.v ? Math.max(3, Math.round(d.v / max * 100)) : 0}%` }), h('span', { class: 'lab' }, d.label))));
  };
  const hbars = (list) => { const max = Math.max(1, ...list.map((x) => x.n)); const total = list.reduce((a, x) => a + x.n, 0) || 1;
    return h('div', { class: 'hbars' }, list.map((x) => h('div', { class: 'hbar', title: `${x.name}: ${x.n}` }, h('span', { class: 'nm' }, x.name),
      h('span', { class: 'track' }, h('i', { style: `width:${Math.max(2, Math.round(x.n / max * 100))}%` })), h('span', { class: 'n' }, String(x.n)),
      h('span', { class: 'pc' }, Math.round(x.n / total * 100) + '%')))); };
  const card = (title, sub, ...kids) => h('section', { class: 'statcard' }, h('header', {}, h('h3', {}, title), sub ? h('span', {}, sub) : null), kids);
  const people = (list) => h('div', { class: 'faces' }, list.map((p) => h('a', { class: 'face', href: `#/person/${p.id}`, title: `${p.name}: ${p.n} titles` },
    p.photo ? h('img', { src: IMG + 'w185' + p.photo, alt: '', loading: 'lazy' }) : h('span', { class: 'ph' }, p.name[0]), h('b', {}, p.name), h('small', {}, `${p.n} titles`))));

  const paint = () => {
    const since = range === 'all' ? 0 : range === 'year' ? new Date(now.getFullYear(), 0, 1).getTime() : Date.now() - (+range) * DAY;
    const plays = s.plays.filter((p) => p[0] * 1000 >= since);
    const minutes = plays.reduce((a, p) => a + (p[3] || 0), 0);
    const days = new Set(plays.map((p) => dayKey(new Date(p[0] * 1000))));
    // streaks: runs of consecutive days with at least one viewing
    const sorted = [...days].sort(); let best = 0, run = 0, prev = null;
    for (const k of sorted) { const d = new Date(k + 'T12:00:00').getTime(); run = prev !== null && Math.round((d - prev) / DAY) === 1 ? run + 1 : 1; best = Math.max(best, run); prev = d; }
    let current = 0; for (let d = new Date(now); days.has(dayKey(d)) || (current === 0 && dayKey(d) === dayKey(now) && days.has(dayKey(new Date(d.getTime() - DAY)))); d = new Date(d.getTime() - DAY)) { if (days.has(dayKey(d))) current++; }
    const tile = (big, label, sub) => h('div', { class: 'stat' }, h('b', {}, big), h('span', {}, label), sub ? h('small', {}, sub) : null);
    const hrs = minutes / 60;
    // activity over time: months for long ranges, days for the last 30
    let series;
    if (range === '30') {
      series = Array.from({ length: 30 }, (_, i) => { const d = new Date(Date.now() - (29 - i) * DAY); const k = dayKey(d);
        return { label: d.getDate() === 1 || i === 0 || i === 29 ? `${d.getDate()}/${d.getMonth() + 1}` : '', full: d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' }), v: plays.filter((p) => dayKey(new Date(p[0] * 1000)) === k).length }; });
    } else {
      const first = plays.length ? new Date(Math.min(...plays.map((p) => p[0])) * 1000) : now;
      const span = range === 'all' ? Math.min(24, Math.max(12, (now.getFullYear() - first.getFullYear()) * 12 + now.getMonth() - first.getMonth() + 1)) : range === 'year' ? now.getMonth() + 1 : 3;
      series = Array.from({ length: span }, (_, i) => { const d = new Date(now.getFullYear(), now.getMonth() - (span - 1 - i), 1);
        return { label: d.toLocaleDateString(undefined, { month: 'short' }) + (d.getMonth() === 0 || i === 0 ? ` ${String(d.getFullYear()).slice(2)}` : ''), full: d.toLocaleDateString(undefined, { month: 'long', year: 'numeric' }),
          v: plays.filter((p) => { const q = new Date(p[0] * 1000); return q.getFullYear() === d.getFullYear() && q.getMonth() === d.getMonth(); }).length }; });
    }
    const WD = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    const weekdays = WD.map((label, i) => ({ label, v: plays.filter((p) => (new Date(p[0] * 1000).getDay() + 6) % 7 === i).length }));
    const hours = Array.from({ length: 24 }, (_, i) => ({ label: i % 6 === 0 ? `${i}:00` : '', full: `${i}:00-${i}:59`, v: plays.filter((p) => new Date(p[0] * 1000).getHours() === i).length }));
    // calendar: the last 26 weeks, one cell per day, darker red = more viewings
    const start = new Date(now.getFullYear(), now.getMonth(), now.getDate() - ((now.getDay() + 6) % 7) - 25 * 7);
    const byDay = {}; s.plays.forEach((p) => { const k = dayKey(new Date(p[0] * 1000)); byDay[k] = (byDay[k] || 0) + 1; });
    const peak = Math.max(1, ...Object.values(byDay));
    const cells = Array.from({ length: 26 * 7 }, (_, i) => { const d = new Date(start.getTime() + i * DAY + 3600000); const k = dayKey(d); const v = byDay[k] || 0;
      return d > now ? h('i', { class: 'future' }) : h('i', { class: 'l' + (v ? Math.min(4, Math.ceil(v / peak * 4)) : 0), title: `${d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })}: ${plural(v, 'viewing')}` }); });
    const rated = s.ratings.love + s.ratings.like + s.ratings.ok + s.ratings.no;
    const R = [['love', 'Loved'], ['like', 'Liked'], ['ok', 'Fine'], ['no', 'Not for me']];
    put(out,
      h('div', { class: 'stats-hero' },
        tile(hrs >= 10 ? Math.round(hrs).toLocaleString() : hrs.toFixed(1), 'hours watched', hrs >= 48 ? `about ${(hrs / 24).toFixed(1)} days` : null),
        tile(plays.length.toLocaleString(), 'viewings', [[`movie`, 'm'],[`episode`, 'e'], [`full series`, 's']].map(([w, k]) => [plays.filter((p) => p[1] === k).length, w]).filter(([n]) => n).map(([n, w]) => `${n} ${w}${n === 1 || w === 'full series' ? '' : 's'}`).join(', ') || null),
        tile(new Set(plays.map((p) => p[2])).size.toLocaleString(), 'different titles', range === 'all' ? `${s.titles} in your profile` : null),
        tile(days.size.toLocaleString(), 'days with a viewing', null),
        tile(String(best), 'longest streak', best === 1 ? 'day' : 'days in a row'),
        tile(String(current), 'current streak', current ? 'keep it going' : 'watch something today')),
      plays.length ? h('div', { class: 'statgrid' },
        h('div', { class: 'wide' }, card(range === '30' ? 'Viewings per day' : 'Viewings per month', null, columns(series, { dense: series.length > 14 }))),
        card('By day of the week', null, columns(weekdays)),
        card('By time of day', 'your local time', columns(hours, { dense: true })),
        h('div', { class: 'wide' }, card('Viewing calendar', 'last 26 weeks', h('div', { class: 'heat' }, h('div', { class: 'heatdays' }, ['Mon', '', 'Wed', '', 'Fri', '', 'Sun'].map((d) => h('span', {}, d))), h('div', { class: 'heatgrid' }, cells)),
          h('div', { class: 'heatkey' }, 'Fewer', [0, 1, 2, 3, 4].map((l) => h('i', { class: 'l' + l })), 'More'))))
        : empty('No viewings in this period', s.plays.length ? 'Try a longer range.' : 'Viewings appear here once something is finished in Remux or logged on a title page.'),
      h('h2', { class: 'section pad0' }, 'Your taste', h('small', { class: 'dim' }, '  from everything you have watched and rated')),
      h('div', { class: 'statgrid' },
        card('Genres', null, s.genres.length ? hbars(s.genres) : h('p', { class: 'dim' }, 'Not enough data yet')),
        card('Languages', null, s.languages.length ? hbars(s.languages) : h('p', { class: 'dim' }, 'Not enough data yet')),
        card('Decades', null, s.decades.length ? columns(s.decades.map((d) => ({ label: d.name.slice(2), full: d.name, v: d.n }))) : h('p', { class: 'dim' }, 'Not enough data yet')),
        card('How you rate', rated ? `${rated} rated` : null, rated ? hbars(R.map(([k, name]) => ({ name, n: s.ratings[k] }))) : h('p', { class: 'dim' }, 'Rate a few titles in My taste'))),
      s.actors.length ? card('Actors you keep watching', null, people(s.actors)) : null,
      s.directors.length ? card('Directors you keep watching', null, people(s.directors)) : null,
      s.rewatched.length ? rowEl({ title: 'Most rewatched', items: s.rewatched }, (it) => ({ quick: false, note: `Watched ${it.count} times` })) : null,
      s.recent.length ? rowEl({ title: 'Recently watched', items: s.recent }, (it) => ({ quick: false, note: monthYear(it.ts) })) : null,
      s.undated ? h('p', { class: 'hint pad0' }, `${plural(s.undated, 'viewing')} without a date ${s.undated === 1 ? 'is' : 'are'} not shown in the charts.`) : '');
  };
  const seg = segmented('Time range', RANGES, range, (k) => { range = k; paint(); });
  body.replaceChildren(h('div', { class: 'pad statspage' }, h('div', { class: 'statshead' }, h('h1', {}, 'Your stats'), seg), out));
  paint();
}

// The overlay: one thing at a time. Closing it (button, Escape or a click outside) runs onClose and returns focus to where it was.
let MODAL_CLOSE = null;
function openModal(node, onClose) {
  if (MODAL_CLOSE) closeModal();
  const prev = document.activeElement;
  put($modal, node); $modal.hidden = false;
  MODAL_CLOSE = () => { if (onClose) onClose(); if (prev && prev.isConnected && prev.focus) prev.focus(); };
}
function closeModal() {
  $modal.hidden = true; $modal.replaceChildren();
  const cb = MODAL_CLOSE; MODAL_CLOSE = null; if (cb) cb();
}
function playTrailer(key, title) {
  openModal(h('div', { class: 'video' }, h('iframe', { src: `https://www.youtube-nocookie.com/embed/${key}?autoplay=1&rel=0`, title,
    allow: 'autoplay; encrypted-media; fullscreen', allowfullscreen: true })));
}
// Asks before an important change. Cancel is the safe default: it has the focus, and Escape or a click outside also cancels.
function confirmBox(title, text, okLabel = 'Confirm', typed = '') {
  return new Promise((resolve) => {
    let answer = false;
    const done = (v) => { answer = v; closeModal(); };
    const ok = h('button', { class: 'primary', disabled: !!typed, onclick: () => done(true) }, okLabel);
    const cancel = h('button', { onclick: () => done(false) }, 'Cancel');
    const input = typed ? h('input', { type: 'text', placeholder: `Type ${typed} to confirm`, 'aria-label': `Type ${typed} to confirm`, autocomplete: 'off',
      oninput: () => (ok.disabled = input.value.trim().toLowerCase() !== typed.toLowerCase()) }) : null;
    openModal(h('div', { class: 'dialog', role: 'alertdialog', 'aria-modal': 'true', 'aria-labelledby': 'dialog-title', 'aria-describedby': 'dialog-text' },
      h('h2', { id: 'dialog-title' }, title), h('p', { class: 'dim', id: 'dialog-text' }, text), input,
      h('div', { class: 'actions' }, cancel, ok)), () => resolve(answer));
    (input || cancel).focus();
  });
}
async function signOut() {
  if (!await confirmBox('Sign out?', 'You will need your Remux username and password to sign back in.', 'Sign out')) return;
  await api('/api/logout', {}); ME = null; viewLogin();
}
$modal.addEventListener('click', (e) => { if (e.target === $modal) closeModal(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$modal.hidden) closeModal(); });

const byType = (items, opts) => {
  const movies = items.filter((i) => i.type === 'movie'), shows = items.filter((i) => i.type === 'tv');
  return [movies.length ? [h('h2', { class: 'section' }, `Movies (${movies.length})`), gridEl(movies, opts)] : null,
    shows.length ? [h('h2', { class: 'section' }, `Series (${shows.length})`), gridEl(shows, opts)] : null];
};
async function viewSearch(q) {
  const seq = ++SEARCHSEQ;
  const main = shell(spinner());
  const { items } = await api('/api/search?q=' + encodeURIComponent(q));
  if (seq !== SEARCHSEQ) return;   // a newer search has started; drop this late answer
  main.replaceChildren(h('div', { class: 'pad' }, h('h1', { class: 'pagetitle' }, `Results for "${q}"`),
    items.length ? byType(items) : empty('Nothing found', 'Try another spelling.')));
}

// ------------------------------------------------------------------ title page
async function viewTitle(type, id) {
  const main = shell(spinner());
  let t, x;
  try { [t, x] = await Promise.all([api(`/api/title/${type}/${id}`), api(`/api/title/${type}/${id}/extra`)]); }
  catch (ex) { return main.replaceChildren(empty('Title not found', ex.message)); }
  const it = { type: t.type, id: t.id, title: t.title };
  const facts = [t.year, t.type === 'tv' ? (t.seasons ? `${t.seasons} season${t.seasons > 1 ? 's' : ''}` : 'Series') : (t.runtime ? `${Math.floor(t.runtime / 60)}h ${t.runtime % 60}m` : 'Movie'),
    langName(t.lang), x.audio_note || null, x.status && t.type === 'tv' ? x.status : null, x.networks?.join(', ')].filter(Boolean);
  const src = Object.keys(t.mine);
  const cur0 = t.mine.thumb ?? t.mine.onboard;
  let mine = cur0 == null ? null : cur0 >= 0.8 ? 'love' : cur0 >= 0.5 ? 'like' : cur0 < 0 ? 'no' : null;
  let seen = src.some((s) => ['seen', 'watch', 'rewatch', 'onboard'].includes(s));   // rated during taste setup = you have seen it
  const bSeen = h('button', {}), bLove = h('button', {}, 'Loved it'), bLike = h('button', {}, 'Liked it'), bDown = h('button', {}, 'Not for me');
  let wanted = 'want' in t.mine || 'watchlist' in t.mine;
  const bWant = h('button', { onclick: async () => {
    if (wanted && !('want' in t.mine) && 'watchlist' in t.mine) return toast('This is on your Remux watchlist. Remove it there.');
    wanted = !wanted; await rate(it, wanted ? 'want' : 'unwant'); wanted ? (t.mine.want = 0.4) : delete t.mine.want; paint();
    toast(wanted ? 'Added to your watchlist' : 'Removed from your watchlist', 6000, ['Undo', async () => { wanted = !wanted; await rate(it, wanted ? 'want' : 'unwant'); wanted ? (t.mine.want = 0.4) : delete t.mine.want; paint(); }]); } });
  const paint = () => {
    bSeen.textContent = seen ? 'Watched' : 'Mark as watched'; bSeen.className = seen ? 'on' : '';
    bWant.textContent = wanted ? 'On watchlist' : 'Add to watchlist'; bWant.className = wanted ? 'on' : '';
    bLove.className = mine === 'love' ? 'on good' : ''; bLike.className = mine === 'like' ? 'on good' : ''; bDown.className = mine === 'no' ? 'on bad' : '';
  };
  const restore = async (snap) => {
    if (snap.mine !== mine) { mine = snap.mine; await rate(it, mine || 'clear'); }
    if (snap.seen !== seen) { seen = snap.seen; await rate(it, seen ? 'seen' : 'unseen'); }
    paint(); toast('Undone');
  };
  bSeen.onclick = async () => {
    if ('watch' in t.mine) return toast('This comes from your Remux history');
    const snap = { mine, seen };
    seen = !seen; await rate(it, seen ? 'seen' : 'unseen');
    if (seen) { wanted = false; delete t.mine.want; }
    if (!seen && 'onboard' in t.mine) {   // un-watching a title rated during setup: keep the rating, drop the "seen" it implied
      await rate(it, 'clear'); delete t.mine.onboard;
      if (mine) await rate(it, mine);
    }
    paint(); toast(seen ? 'Marked as watched' : 'Marked as not watched', 7000, ['Undo', () => restore(snap)]);
  };
  const vote = (value, msg) => async () => {
    const snap = { mine, seen };
    mine = mine === value ? null : value;
    await rate(it, mine || 'clear');
    if (mine) { wanted = false; delete t.mine.want; }
    let extra = '';
    if (mine && mine !== 'no' && !seen) { seen = true; await rate(it, 'seen'); extra = ' Also marked as watched.'; }   // you can only love or like what you have watched
    paint(); toast((mine ? msg + '.' : 'Rating removed.') + extra, 7000, ['Undo', () => restore(snap)]);
  };
  bLove.onclick = vote('love', 'Your picks will lean this way');
  bLike.onclick = vote('like', 'Noted: a mild nudge in this direction');
  bDown.onclick = vote('no', 'Got it: fewer like this');
  paint();
  // How many times, and when. Remux plays are logged automatically; extra viewings can be added by hand.
  const watchBox = h('div', { class: 'watchlog' });
  const paintWatch = () => {
    const isWhole = (pl) => pl.season === 0 && pl.episode === 0;
    const whole = x.plays.filter(isWhole), eps = x.plays.filter((pl) => !isWhole(pl));
    const fromRemux = whole.filter((pl) => pl.source !== 'manual').length;
    const known = whole.filter((pl) => pl.ts > 100000);
    const now = new Date();
    const lastDate = known.length ? new Date(known[0].ts * 1000) : now;
    const st = { count: whole.length, month: lastDate.getMonth(), year: lastDate.getFullYear() };
    const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const num = h('b', { class: 'num' }), unit = h('span', { class: 'dim' }), saved = h('span', { class: 'saved' });
    const when = h('div', { class: 'when' });
    let timer;
    const save = () => { clearTimeout(timer); saved.textContent = ''; timer = setTimeout(async () => {
      try {
        await api('/api/plays/set', { type: t.type, id: t.id, count: st.count, last: `${st.year}-${String(st.month + 1).padStart(2, '0')}-01` });
        x = await api(`/api/title/${t.type}/${t.id}/extra`);
        seen = st.count > 0 || seen; paint(); paintWatch();
        watchBox.querySelector('.saved').textContent = 'Saved';
      } catch (ex) { toast(ex.message, 5000); }
    }, 700); };
    const future = (m, y) => y > now.getFullYear() || (y === now.getFullYear() && m > now.getMonth());
    const draw = () => {
      num.textContent = st.count;
      unit.textContent = t.type === 'tv' ? (st.count === 1 ? 'full watch' : 'full watches') : (st.count === 1 ? 'time' : 'times');
      minus.disabled = st.count <= fromRemux;
      when.hidden = st.count === 0;
      [...months.children].forEach((b, i) => { pressed(b, i === st.month); b.disabled = future(i, st.year); });
      yearLabel.textContent = st.year; nextY.disabled = st.year >= now.getFullYear();
    };
    const minus = h('button', { class: 'step', 'aria-label': 'One fewer', onclick: () => { if (st.count > fromRemux) { st.count--; draw(); save(); } } }, '−');
    const plus = h('button', { class: 'step', 'aria-label': 'One more', onclick: () => { st.count++; draw(); save(); } }, '+');
    const months = h('div', { class: 'months chips small' }, MONTHS.map((m, i) => h('button', { type: 'button', class: 'chip', onclick: () => { st.month = i; draw(); save(); } }, m)));
    const yearLabel = h('b', {});
    const shiftYear = (d) => () => { st.year += d; if (future(st.month, st.year)) st.month = now.getMonth(); draw(); save(); };
    const prevY = h('button', { class: 'step small', 'aria-label': 'Previous year', onclick: shiftYear(-1) }, '‹');
    const nextY = h('button', { class: 'step small', 'aria-label': 'Next year', onclick: shiftYear(1) }, '›');
    when.append(h('div', { class: 'whenhead' }, h('span', {}, 'Last watched'), h('span', { class: 'yearpick' }, prevY, yearLabel, nextY)), months);
    const groups = {};
    whole.forEach((pl) => { const k = monthYear(pl.ts); groups[k] = (groups[k] || 0) + 1; });
    const epLine = eps.length ? h('p', { class: 'hint' }, `${eps.length} episode play${eps.length === 1 ? '' : 's'} logged from Remux.`) : null;
    watchBox.replaceChildren(...[
      h('div', { class: 'counter' }, h('span', { class: 'q' }, t.type === 'tv' ? 'How many times have you watched it all the way through?' : 'How many times have you watched this?'),
        h('div', { class: 'stepper' }, minus, num, plus, unit, saved)),
      when,
      whole.length ? h('div', { class: 'chips small viewings' }, Object.entries(groups).map(([k, n]) => h('span', { class: 'chip' }, k + (n > 1 ? ` ×${n}` : '')))) : null,
      fromRemux ? h('p', { class: 'hint' }, `${fromRemux} of these ${fromRemux === 1 ? 'was' : 'were'} played in Remux and cannot be removed here.`) : null, epLine].filter(Boolean));
    draw();
  };
  paintWatch();
  const sc = x.scores || {};
  const chip = (label, value, mark = null) => (value ? h('span', { class: 'scorechip', title: label }, mark || h('small', {}, label), h('b', {}, value)) : null);
  const scores = h('div', { class: 'scores' }, chip('TMDB rating', t.vote ? t.vote.toFixed(1) : null, pic(STAR)),
    chip('Rotten Tomatoes critics', sc.rt, sc.rt ? tomato(sc.rt) : null), chip('Rotten Tomatoes audience', sc.rt_audience, sc.rt_audience ? popcorn(sc.rt_audience) : null),
    chip('IMDb', sc.imdb), chip('Metacritic', sc.metacritic));
  const universes = x.franchises.length ? h('div', { class: 'universes' }, x.franchises.map((f) => h('a', { class: 'universe', href: `#/franchise/${f.kind}/${f.id}` },
    glyph(f.kind, f.id),
    h('span', { class: 'txt' }, h('small', {}, f.kind === 'universe' ? 'Part of a universe' : 'Part of a movie series'), h('b', {}, f.name), h('em', {}, 'See every title in order')),
    icon('M9 5l7 7-7 7')))) : null;
  const panel = h('div', { class: 'devicepanel' });
  // Series: "which episode are you up to?" - sets where Play starts and counts as watching it.
  let upto = null;
  if (t.type === 'tv' && x.season_list.length) {
    let cur = x.progress;
    const status = h('span', { class: 'dim' });
    const season = h('select', {}, x.season_list.map((s) => h('option', { value: s.n }, `Season ${s.n}`)));
    const episode = h('select', {});
    const fill = () => { const s = x.season_list.find((v) => String(v.n) === season.value);
      episode.replaceChildren(...Array.from({ length: s.episodes }, (_, i) => h('option', { value: i + 1 }, `Episode ${i + 1}`))); };
    const paintUp = (next) => { status.textContent = cur ? `You are up to S${cur.season} E${cur.episode}` + (next ? `. Play starts at S${next.season} E${next.episode}.` : next === null ? '. That is the last episode.' : '')
      : 'Not set'; clear.hidden = !cur; };
    const save = h('button', { onclick: async () => {
      const r = await api('/api/progress', { id: t.id, season: +season.value, episode: +episode.value });
      cur = { season: +season.value, episode: +episode.value }; paintUp(r.next); toast('Saved. This series now shows in Continue watching.'); } }, 'Save');
    const clear = h('button', { class: 'ghost', onclick: async () => { await api('/api/progress', { id: t.id, season: 0, episode: 0 }); cur = null; paintUp(); toast('Cleared'); } }, 'Clear');
    season.onchange = fill;
    if (cur) season.value = cur.season;
    fill();
    if (cur) episode.value = cur.episode;
    paintUp(undefined);
    upto = h('div', { class: 'upto' }, h('b', {}, 'Which episode are you up to?'), h('div', { class: 'inline' }, season, episode, save, clear), status);
  }
  const label = { watch: 'Watched in Remux', favorite: 'Favourite in Remux', watchlist: 'On your Remux watchlist', progress: 'In progress', abandon: 'Stopped early',
    rating: 'Rated in Remux', rewatch: 'Rewatched', onboard: 'You rated this', thumb: 'Your feedback', seen: 'You marked it as watched', manual_progress: 'You said you are up to' };
  put(main,
    h('section', { class: 'titlehero', style: t.backdrop ? `background-image:url(${IMG}w1280${t.backdrop})` : '' }),
    h('div', { class: 'titlebody pad' },
      h('div', { class: 'posterbox' }, t.poster ? h('img', { src: IMG + 'w500' + t.poster, alt: '' }) : null),
      h('div', { class: 'info' },
        h('h1', {}, t.title), t.tagline ? h('p', { class: 'tagline' }, t.tagline) : null,
        unreleased(t) ? h('p', { class: 'soon' }, `Not released yet. Expected ${day(t.date)}.`) : null,
        h('div', { class: 'facts' }, facts.map((f) => h('span', {}, String(f)))), scores,
        h('div', { class: 'chips small' }, t.genre_names.map((g) => h('span', { class: 'chip' }, g))),
        (x.audio || []).length ? h('div', { class: 'understood audio' }, h('span', {}, 'Audio known:'),
          x.audio.map((a) => h('span', { class: 'chip' }, a.name + (a.original ? ' (original)' : ''), h('small', {}, a.sources.join(', '))))) : null,
        universes,
        h('div', { class: 'actions' },
          h('button', { class: 'primary', onclick: () => showDevices(t, panel) }, 'Play on…'),
          CFG.buttons?.jellyfin ? h('button', { onclick: (e) => openInWeb(t, e.currentTarget, 'url', 'Open in Jellyfin') }, 'Open in Jellyfin') : null,
          CFG.buttons?.remux ? h('button', { onclick: (e) => openInWeb(t, e.currentTarget, 'remux_url', 'Open in Remux') }, 'Open in Remux') : null,
          CFG.buttons?.moonfin ? h('button', { onclick: (e) => openInMoonfin(t, e.currentTarget) }, 'Open in Moonfin') : null,
          bWant, bSeen, bLove, bLike, bDown),
        panel, upto, h('p', { class: 'overview' }, t.overview || 'No description available.'),
        h('dl', { class: 'credits' }, x.makers.length ? [h('dt', {}, t.type === 'tv' ? 'Created by' : 'Director'),
          h('dd', {}, x.makers.map((m, i) => [i ? ', ' : '', h('a', { class: 'link', href: `#/person/${m.id}` }, m.name)]))] : null,
          null))),
    x.trailer ? h('section', { class: 'row' }, h('div', { class: 'rowhead' }, h('h2', {}, 'Trailer')), h('div', { class: 'pad rowbody' },
      h('div', { class: 'video inline' }, h('iframe', { src: `https://www.youtube-nocookie.com/embed/${x.trailer}?rel=0`, title: `${t.title} trailer`,
        loading: 'lazy', allow: 'encrypted-media; fullscreen; picture-in-picture', allowfullscreen: true })))) : null,
    h('section', { class: 'row' }, h('div', { class: 'rowhead' }, h('h2', {}, 'Your activity')), h('div', { class: 'pad rowbody' }, watchBox,
      x.activity.length ? h('ul', { class: 'activity' },
        x.activity.map((a) => h('li', {}, h('b', {}, label[a.source] || a.source), a.detail ? h('span', {}, a.detail) : null, h('time', {}, day(a.ts)))))
        : null)),
    x.cast.length ? h('section', { class: 'row' }, h('div', { class: 'rowhead' }, h('h2', {}, 'Cast')),
      h('div', { class: 'strip' }, x.cast.map((p) => h('a', { class: 'person', href: `#/person/${p.id}` },
        p.photo ? h('img', { src: IMG + 'w185' + p.photo, alt: '', loading: 'lazy' }) : h('div', { class: 'nophoto' }, p.name[0]),
        h('div', { class: 'name' }, p.name), h('div', { class: 'sub' }, p.role))))) : null,
    x.similar.length ? rowEl({ title: 'More like this', items: x.similar }) : null);
}
// Opens the title in one of the server's two web players: Jellyfin Web or Remux's own client.
async function openInWeb(t, btn, key, label) {
  btn.disabled = true; btn.textContent = 'Finding it…';
  try { const r = await api('/api/resolve', { type: t.type, id: t.id }); window.open(r[key], '_blank'); }
  catch (ex) { toast(ex.message, 5000); }
  btn.disabled = false; btn.textContent = label;
}
async function openInMoonfin(t, btn) {
  btn.disabled = true; btn.textContent = 'Finding it…';
  try {
    const r = await api('/api/resolve', { type: t.type, id: t.id });
    // If the app takes over, this page goes to the background. If it is still in front shortly after, nothing handled the link.
    setTimeout(() => { if (!document.hidden) toast('Nothing opened. Moonfin needs to be installed on this device and signed in to your Remux server.', 7000); }, 1800);
    location.href = r.moonfin;
  } catch (ex) { toast(ex.message, 5000); }
  btn.disabled = false; btn.textContent = 'Open in Moonfin';
}
async function showDevices(t, panel) {
  panel.replaceChildren(spinner());
  try {
    const { devices } = await api('/api/devices');
    if (!devices.length) return panel.replaceChildren(h('p', { class: 'hint' },
      'No controllable devices found. Open your player app (Moonfin, Swiftfin or the web player) on the device, sign in, then try again.'),
      h('button', { onclick: () => showDevices(t, panel) }, 'Refresh devices'));
    panel.replaceChildren(h('div', { class: 'devices' }, devices.map((d) => {
      const state = h('span', { class: 'dim' }, d.playing ? `Now playing ${d.playing}` : 'Play here');
      const b = h('button', { onclick: async () => {
        b.disabled = true; state.textContent = 'Starting…';
        try {
          const r = await api('/api/play', { type: t.type, id: t.id, session_id: d.id });
          state.textContent = r.confirmed ? 'Playing' : 'Sent';
          toast(r.confirmed ? `Playing on ${d.device}` : `Sent to ${d.device}, but it has not started. Make sure the app is open there.`, 5000);
        } catch (ex) { state.textContent = 'Failed'; toast(ex.message, 5000); }
        b.disabled = false;
      } }, h('span', {}, `${d.device} · ${d.client}` + (d.other ? ` (${d.user || 'someone else'})` : '')), state);
      return b;
    })));
  } catch (ex) { panel.replaceChildren(h('p', { class: 'hint' }, ex.message)); }
}

// ------------------------------------------------------------------ discover
// Page-level switches between two views of one page are links, so each view has its own address.
const pageTabs = (base, opts, cur) => h('div', { class: 'segmented' }, opts.map(([k, l]) =>
  h('a', { href: base + k, class: k === cur ? 'on' : '', 'aria-current': k === cur ? 'page' : null }, l)));
async function viewDiscover(mode = 'mood') {
  const results = h('div', {});
  const tabs = pageTabs('#/discover/', [['mood', 'By mood'], ['filter', 'By filters']], mode);
  const show = (items, note) => results.replaceChildren(note || '', items.length ? gridEl(items)
    : empty('Nothing matched', 'Try loosening it a little.'));
  let form;
  if (mode === 'mood') {
    // Tap-to-build mood: every tap refreshes the results, ordered by the person's own taste.
    // [label, key, section]. Section 0 is how it should feel, section 1 is what it is about.
    const MOODS = [['Chill and easy', 'chill', 0], ['Make me laugh', 'laugh', 0], ['Witty and fun', 'fun', 0], ['Feel-good', 'feelgood', 0],
      ['Something moving', 'moving', 0], ['Romantic', 'romantic', 0], ['Edge of my seat', 'edge', 0], ['Big action', 'action', 0], ['Scare me', 'scare', 0],
      ['Mind-bending', 'mind', 0], ['Dark comedy', 'darkcomedy', 0], ['Family night', 'family', 0],
      ['Crime and gangsters', 'crime', 1], ['Cops and detectives', 'cops', 1], ['Case of the week', 'procedural', 1], ['A good mystery', 'mystery', 1],
      ['Sitcoms', 'sitcom', 1], ['Rom-com', 'romcom', 1], ['Friends and found family', 'friends', 1], ['Small town', 'smalltown', 1], ['Coming of age', 'comingofage', 1],
      ['True story', 'true', 1], ['Sci-fi', 'scifi', 1], ['Fantasy', 'fantasy', 1], ['Adventure', 'adventure', 1], ['Heists', 'heist', 1], ['Spies', 'spy', 1],
      ['Revenge', 'revenge', 1], ['Serial killers', 'killer', 1], ['Courtroom', 'court', 1], ['Superheroes', 'hero', 1], ['Out in space', 'space', 1],
      ['Time travel', 'time', 1], ['End of the world', 'dystopia', 1], ['Survival', 'survival', 1], ['Supernatural', 'supernatural', 1], ['War', 'war', 1],
      ['Western', 'western', 1], ['Martial arts', 'martial', 1], ['Sports', 'sports', 1], ['Musical', 'musical', 1], ['Animated', 'animated', 1],
      ['Anime', 'anime', 1], ['Documentary', 'docs', 1]];
    const year = new Date().getFullYear();
    const GROUPS = [
      ['What to watch', 'type', [['Anything', {}], ['A movie', { type: 'movie' }], ['A series', { type: 'tv' }]]],
      ['How long', 'len', [['Any length', {}], ['Short (under 100 min)', { runtime_max: 100, type: 'movie' }], ['Under 2 hours', { runtime_max: 120, type: 'movie' }], ['Long and epic', { runtime_min: 150, type: 'movie' }]]],
      ['From when', 'era', [['Any time', {}], ['Brand new', { year_from: year - 2 }], ['2010s', { year_from: 2010, year_to: 2019 }], ['2000s', { year_from: 2000, year_to: 2009 }], ['90s', { year_from: 1990, year_to: 1999 }], ['Classics', { year_to: 1989 }]]],
      ['What kind', 'kind', [['Best for me', {}], ['Crowd favourites', { min_votes: 1500 }], ['Hidden gems', { max_votes: 2500, min_rating: 6.8 }], ['Critically loved', { min_rating: 7.6, min_votes: 300 }]]],
    ];
    const pick = { moods: new Set(), type: 0, len: 0, era: 0, kind: 0, langs: { ...Object.fromEntries(Object.keys(ME.langs || {}).map((l) => [l, 1])) } };
    let seq = 0, timer;
    const run = () => { clearTimeout(timer); timer = setTimeout(async () => {
      const mine = ++seq;
      const f = { moods: [...pick.moods].map((i) => MOODS[i][1]), sort: 'for_you', hide_seen: true,
        langs: Object.keys(pick.langs).filter((l) => pick.langs[l]) };
      for (const [, key, opts] of GROUPS) Object.assign(f, opts[pick[key]][1]);
      if (pick.type) Object.assign(f, GROUPS[0][2][pick.type][1]);   // an explicit movie/series choice wins over a length default
      results.replaceChildren(spinner());
      try {
        const r = await api('/api/moodpick', f);
        if (mine !== seq) return;
        const names = [...pick.moods].map((i) => MOODS[i][0]);
        // Say plainly when the results are not everything that was asked for.
        const note = r.thin && r.message ? h('p', { class: 'moodnote' }, r.message) : r.all || !names.length ? null : h('p', { class: 'moodnote' },
          r.exact ? `Only ${r.exact} title${r.exact === 1 ? ' is' : 's are'} all of: ${names.join(', ')}. ` : `Nothing is all of: ${names.join(', ')}. `,
          r.dropped.length ? `The rest match everything except "${r.dropped[0]}".` : 'Try removing a mood.');
        show(r.items, note);
      } catch (ex) { if (mine === seq) results.replaceChildren(empty('Could not load picks', ex.message)); }
    }, 250); };
    const single = (key, opts) => h('div', { class: 'chips small' }, opts.map(([label], i) => {
      const b = h('button', { type: 'button', class: 'chip', onclick: () => {
        pick[key] = i; [...b.parentNode.children].forEach((c, j) => pressed(c, j === i)); run(); } }, label);
      pressed(b, pick[key] === i);
      return b;
    }));
    const MAX_MOODS = 3;   // every mood must match, so more than a few leaves nothing
    const moodCount = h('span', { class: 'moodcount' });
    const paintMoods = () => {
      const full = pick.moods.size >= MAX_MOODS;
      moodBtns.forEach((c, j) => { c.disabled = full && !pick.moods.has(j); });
      moodCount.textContent = pick.moods.size ? `${pick.moods.size} of ${MAX_MOODS} chosen` : `Choose up to ${MAX_MOODS}`;
    };
    const moodBtns = MOODS.map(([label], i) => {
      const b = h('button', { type: 'button', class: 'chip', 'aria-pressed': 'false', onclick: () => {
        if (!pick.moods.has(i) && pick.moods.size >= MAX_MOODS) return;
        pick.moods.has(i) ? pick.moods.delete(i) : pick.moods.add(i); pressed(b, pick.moods.has(i)); paintMoods(); run(); } }, label);
      return b;
    });
    const moodChips = h('div', {}, ['How it should feel', 'What it is about'].map((label, sec) => h('div', { class: 'field moodsec' }, h('span', {}, label),
      h('div', { class: 'chips' }, moodBtns.filter((_, i) => MOODS[i][2] === sec)))));
    paintMoods();
    const langChips = chipSet(Object.entries(CFG.languages), pick.langs, (v) => (v ? 0 : 1));
    langChips.classList.add('small'); langChips.addEventListener('click', run);
    form = h('div', { class: 'moodform' }, h('h2', {}, 'What are you in the mood for? ', moodCount), moodChips,
      h('div', { class: 'moodgrid' }, GROUPS.map(([label, key, opts]) => h('div', { class: 'field' }, h('span', {}, label), single(key, opts))),
        h('div', { class: 'field' }, h('span', {}, 'Language'), langChips)),
      h('p', { class: 'hint' }, 'Every mood you tap has to match, so more moods means fewer, more specific results. They are ordered by your taste and skip what you have watched.'));
    setTimeout(run, 0);
  } else {
    const f = { type: '', genres: {}, langs: {}, match: 'any', sort: 'for_you', hide_seen: true };
    const sel = (key, opts) => { const s = h('select', { onchange: () => (f[key] = s.value) }, opts.map(([v, l]) => h('option', { value: v }, l))); return s; };
    const num = (key, ph) => { const i = h('input', { type: 'number', placeholder: ph, min: 1900, max: 2100, oninput: () => (f[key] = i.value) }); return i; };
    // A label only around a single input; a group of chips gets a plain box (a label would make its text press the first chip).
    const field = (label, ...c) => h(c.length === 1 && c[0].tagName !== 'DIV' ? 'label' : 'div', { class: 'field' }, h('span', {}, label), c);
    const hide = h('input', { type: 'checkbox', checked: true, onchange: () => (f.hide_seen = hide.checked) });
    form = h('form', { class: 'statcard filters', onsubmit: async (e) => {
      e.preventDefault();
      const body = { ...f, genres: Object.keys(f.genres).filter((g) => f.genres[g]), langs: Object.keys(f.langs).filter((l) => f.langs[l]) };
      if (body.match === 'all' && body.genres.length > 3) return toast('Almost nothing is more than 3 genres at once. Choose up to 3, or match "any of these".', 6000);
      results.replaceChildren(spinner());
      try { show((await api('/api/filter', body)).items); } catch (ex) { results.replaceChildren(empty('Could not filter', ex.message)); }
    } },
      h('div', { class: 'fieldrow' }, field('Type', sel('type', [['', 'All types'], ['movie', 'Movies'], ['tv', 'Series']])),
        field('Sort by', sel('sort', [['for_you', 'Best for me'], ['popular', 'Most popular'], ['rating', 'Highest rated'], ['newest', 'Newest']])),
        field('From year', num('year_from', '1990')), field('To year', num('year_to', '2026')),
        field('Minimum rating', sel('min_rating', [['', 'Any'], ['6', '6+'], ['7', '7+'], ['7.5', '7.5+'], ['8', '8+']])),
        field('Length', sel('runtime_max', [['', 'Any'], ['100', 'Under 100 min'], ['120', 'Under 2 hours'], ['150', 'Under 2.5 hours']]))),
      field('Genres', chipSet(Object.entries(GENRES), f.genres, (v) => (v ? 0 : 1)),
        h('div', { class: 'inline' }, 'Match', sel('match', [['any', 'any of these'], ['all', 'all of these']]))),
      field('Original language', chipSet(Object.entries(CFG.languages), f.langs, (v) => (v ? 0 : 1))),
      h('div', { class: 'inline formend' }, switchEl(hide, 'Hide what I have watched'), h('button', { class: 'primary', type: 'submit' }, 'Show results')));
  }
  shell(h('div', { class: 'pad' }, h('h1', { class: 'pagetitle' }, 'Discover'), tabs, form, results));
}

// ------------------------------------------------------------------ release tracker
// Every new and upcoming film (or series premiere) in the person's languages, small ones included, by week.
// Tracking a title puts it on the watchlist, so it stays here whatever the filters and shows up when it lands.
const REL = { window: 'released', type: 'movie', size: 'all', sort: 'score', tracked: 0, langs: null };
const REL_WEEK = 24;   // posters shown per week before "Show all"
const shortDate = (iso) => new Date(iso + 'T00:00').toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
function relCard(it) {
  const el = card(it, { note: [it.date ? shortDate(it.date) : 'Date TBA', it.why || langName(it.lang)].join(' · ') });
  const art = el.querySelector('.art');
  const bm = art.querySelector('.quick button');   // the poster's own watchlist button (released titles only)
  const mark = h('span', { class: 'relmark' }, 'Tracked');
  // A new season of a series they watch: marked like "Tracked", on the opposite corner so both can show.
  if (it.new_season) art.append(h('span', { class: 'relmark season' }, `Season ${it.new_season}`));
  const btn = h('button', { type: 'button', class: 'trackbtn', 'aria-pressed': 'false' });
  const paint = (on) => { it.tracked = on; btn.classList.toggle('on', on); btn.setAttribute('aria-pressed', String(on));
    btn.textContent = on ? 'Tracked' : 'Track'; btn.title = on ? 'Stop tracking (removes it from your watchlist)' : 'Track this title (adds it to your watchlist)';
    on ? art.append(mark) : mark.remove(); if (bm) bm.classList.toggle('on', on); };
  const set = async (on) => {
    try { await rate(it, on ? 'want' : 'unwant'); } catch (ex) { return toast(ex.message, 5000); }
    paint(on);
    toast(on ? `Tracking "${it.title}". It is on your watchlist.` : `Stopped tracking "${it.title}"`, 6000, ['Undo', async () => { await rate(it, on ? 'unwant' : 'want'); paint(!on); }]);
  };
  btn.addEventListener('click', (e) => { e.stopPropagation(); set(!it.tracked); });
  // Keep the button and the poster's bookmark in step when the bookmark is used instead.
  if (bm && 'MutationObserver' in window) new MutationObserver(() => { const on = bm.classList.contains('on'); if (on !== it.tracked) paint(on); })
    .observe(bm, { attributes: true, attributeFilter: ['class'] });
  paint(!!it.tracked);
  el.append(btn);
  return el;
}
async function viewReleases(win) {
  if (win === 'released' || win === 'upcoming') REL.window = win;
  if (!REL.langs) REL.langs = Object.fromEntries(Object.keys(ME.langs || {}).map((l) => [l, 1]));
  const results = h('div', {}, spinner());
  const tabs = pageTabs('#/releases/', [['released', 'Just released'], ['upcoming', 'Coming up']], REL.window);
  let seq = 0;
  const render = (r) => {
    const langs = r.langs.map(langName).join(', ');
    const what = { movie: 'movies', tv: 'series premieres', both: 'movies and series premieres' }[r.type] || 'movies';
    const intro = h('p', { class: 'dim relintro' }, REL.tracked
      ? `${r.count} tracked title${r.count === 1 ? '' : 's'} ${r.window === 'upcoming' ? 'still to come' : 'released in the last 45 days'}.`
      : `${r.count} ${what} in ${langs}, ${r.window === 'upcoming' ? 'out in the next 90 days' : 'released in the last 45 days'}${r.size === 'all' ? ', small ones included' : ''}.`
        + (r.tracked_count ? ` ${r.tracked_count} tracked.` : ''));
    const note = r.partial.length ? h('p', { class: 'moodnote' }, r.partial.map((p) =>
      `${langName(p.lang)} has ${p.total.toLocaleString()} ${p.type === 'tv' ? 'series' : 'movies'} in this window, more than can be listed. Shown: the latest, plus the most visited. `).join(''),
      'Choose "Notable only" for a shorter list.') : null;
    const weeks = r.groups.map((g) => {
      const grid = h('div', { class: 'grid' }, g.items.slice(0, REL_WEEK).map(relCard));
      const more = g.items.length > REL_WEEK ? h('div', { class: 'centerline' }, h('button', { type: 'button', onclick: (e) => {
        grid.append(...g.items.slice(REL_WEEK).map(relCard)); e.currentTarget.parentNode.remove(); } }, `Show all ${g.items.length}`)) : null;
      return h('section', { class: 'relweek' }, h('h2', { class: 'section' }, g.label, h('small', {}, `${g.items.length} title${g.items.length === 1 ? '' : 's'}`)), grid, more);
    });
    put(results, intro, note, weeks.length ? weeks : empty(REL.tracked ? 'Nothing tracked here yet' : 'Nothing found',
      REL.tracked ? 'Use Track on any title to follow it until it comes out.' : 'Try another language or type.'));
  };
  const load = async () => {
    const mine = ++seq;
    put(results, spinner());
    const q = new URLSearchParams({ window: REL.window, type: REL.type, size: REL.size, sort: REL.sort, tracked: String(REL.tracked),
      langs: Object.keys(REL.langs).filter((l) => REL.langs[l]).join(',') });
    try {
      const r = await api('/api/releases?' + q);
      if (mine === seq) render(r);
    } catch (ex) { if (mine === seq) put(results, empty('Could not load releases', ex.message)); }
  };
  const OPTS = { type: [['Movies', 'movie'], ['Series premieres', 'tv'], ['Both', 'both']], size: [['All releases', 'all'], ['Notable only', 'notable']],
    sort: [['Best for me', 'score'], ['By date', 'date']], tracked: [['Everything', 0], ['Tracked', 1]] };
  // On phones the filters fold away behind one button, with the current choices summed up beside it.
  const summary = h('span', { class: 'filtersummary' });
  const paintSummary = () => (summary.textContent = [...Object.keys(OPTS).map((k) => OPTS[k].find(([, v]) => v === REL[k])[0]),
    Object.keys(REL.langs).filter((l) => REL.langs[l]).map(langName).join(', ') || 'No language'].join(' · '));
  const single = (key) => h('div', { class: 'chips small' }, OPTS[key].map(([label, v]) => {
    const b = h('button', { type: 'button', class: 'chip', onclick: () => {
      REL[key] = v; [...b.parentNode.children].forEach((c) => pressed(c, c === b)); paintSummary(); load(); } }, label);
    pressed(b, REL[key] === v);
    return b;
  }));
  const langChips = chipSet(Object.entries(CFG.languages), REL.langs, (v) => (v ? 0 : 1));
  langChips.classList.add('small'); langChips.addEventListener('click', () => { paintSummary(); load(); });
  const field = (label, el) => h('div', { class: 'field' }, h('span', {}, label), el);
  const form = h('div', { class: 'moodgrid relfilters', id: 'relfilters' },
    field('Type', single('type')), field('Size', single('size')), field('Sort', single('sort')), field('Show', single('tracked')), field('Language', langChips));
  const toggle = h('button', { type: 'button', class: 'filtertoggle', 'aria-expanded': 'false', 'aria-controls': 'relfilters', onclick: () => {
    const open = form.classList.toggle('open'); toggle.setAttribute('aria-expanded', String(open)); } }, icon(IC.filter), 'Filters');
  paintSummary();
  shell(h('div', { class: 'pad' }, h('h1', { class: 'pagetitle' }, 'Releases'), tabs, h('div', { class: 'filterbar' }, toggle, summary), form, results));
  load();
}

// ------------------------------------------------------------------ catalogs
async function viewCatalogs(kind, id, skip = []) {
  const main = shell(spinner());
  let c;
  let uni = { items: [] };
  try { [c, uni] = await Promise.all([api('/api/catalogs'), api('/api/universes')]); } catch (ex) { return main.replaceChildren(empty('Could not load catalogs', ex.message)); }
  // Open on the first library that has something to show; an empty one only when there is nothing else.
  // (`skip` holds libraries already found empty when the server does not flag them.)
  const auto = !kind;
  const firstLib = c.remux.find((v) => !v.empty && !skip.includes(v.id));
  if (!kind && firstLib) { kind = 'remux'; id = firstLib.id; }
  if (!kind && c.lists.length) { kind = 'list'; id = String(c.lists[0].id); }
  if (!kind && c.remux.length) { kind = 'remux'; id = c.remux[0].id; }
  const grid = h('div', { class: 'grid' });
  const more = h('button', { hidden: true }, 'Load more');
  const head = h('h2', { class: 'section' });
  const cur = kind === 'remux' ? c.remux.find((v) => v.id === id) : c.lists.find((l) => String(l.id) === id);
  let page = 0;
  const load = async () => {
    more.disabled = true;
    try {
      const r = await api(`/api/catalogs/${kind}/${id}?page=${page}`);
      // Opened without a choice and this library turned out empty: move on to the next one.
      if (auto && kind === 'remux' && !page && !r.items.length && c.remux.some((v) => !v.empty && ![...skip, id].includes(v.id))) {
        if (location.hash.startsWith('#/catalogs') && grid.isConnected) viewCatalogs(undefined, undefined, [...skip, id]);
        return;
      }
      grid.querySelector('.spinner')?.remove();
      grid.append(...r.items.map((it) => card(it)));
      head.textContent = r.items.length || page ? `${cur.name} (${r.total})` : cur.name;
      if (!r.items.length && !page) grid.append(kind === 'remux'
        ? empty('Nothing in this library can be shown here', 'SwiftRecs lists only the movies and series in a library that it can match to TMDB, and nothing in this one could be matched.')
        : empty('Nothing in this list can be shown here', 'The list has no movies or series that could be matched to TMDB.'));
      more.hidden = !r.more; more.disabled = false; page++;
    } catch (ex) { grid.replaceChildren(empty('Could not load this catalog', ex.message)); }
  };
  more.onclick = load;
  const link = (k, v, label, cls = '') => { const on = k === kind && String(v) === String(id);
    return h('a', { href: `#/catalogs/${k}/${v}`, class: (on ? 'on ' : '') + cls, 'aria-current': on ? 'page' : null }, label); };
  // Phones show the universes as one scrolling row, with a button to see them all at once.
  const uniList = h('div', { class: 'unilist' }, uni.items.map((u) => h('a', { class: 'unilink', href: `#/franchise/universe/${u.id}` }, glyph('universe', u.id, 'tiny'), u.name)));
  const uniAll = uni.items.length > 4 ? h('button', { type: 'button', class: 'ghost showall', 'aria-expanded': 'false', onclick: () => {
    const open = uniList.classList.toggle('open'); uniAll.setAttribute('aria-expanded', String(open)); uniAll.textContent = open ? 'Show fewer' : `Show all ${uni.items.length}`; } },
  `Show all ${uni.items.length}`) : null;
  const url = h('input', { type: 'text', placeholder: 'https://mdblist.com/lists/user/list-name' });
  const add = h('form', { class: 'addlist', onsubmit: async (e) => {
    e.preventDefault();
    try { const r = await api('/api/catalogs/lists', { url: url.value }); toast(`List added with ${r.count} titles`); route(true); }
    catch (ex) { toast(ex.message, 5000); }
  } }, url, h('button', { type: 'submit' }, 'Add list'));
  main.replaceChildren(h('div', { class: 'catalogs pad' },
    h('aside', { class: 'side' }, h('h3', {}, 'Remux libraries'),
      c.remux.length ? c.remux.map((v) => link('remux', v.id, v.name, v.empty ? 'emptylib' : '')) : h('p', { class: 'hint' }, 'No libraries visible to your account.'),
      h('div', { class: 'sidehead' }, h('h3', {}, 'Universes'), uniAll), uniList,
      h('h3', {}, 'My lists'), c.lists.map((l) => h('div', { class: 'listlink' }, link('list', l.id, l.name),
        h('button', { class: 'ghost', title: 'Remove list', onclick: async () => { if (!await confirmBox(`Remove "${l.name}"?`, 'The list is removed from your catalogs. You can add it again with its address.', 'Remove list')) return;
          await api('/api/catalogs/lists/remove', { id: l.id }); location.hash = '#/catalogs'; route(true); } }, icon(IC.x)))),
      h('p', { class: 'hint' }, 'Add any public MDBList list. Only you see your lists.'), add),
    h('div', { class: 'catmain' }, cur ? [head, grid, h('div', { class: 'centerline' }, more)] : empty('Pick a catalog', 'Choose a library on the left or add a list.'))));
  if (cur) { grid.append(spinner()); load(); }
}

// ------------------------------------------------------------------ person (actor / director)
async function viewPerson(id) {
  const main = shell(spinner());
  let p;
  try { p = await api('/api/person/' + id); } catch (ex) { return main.replaceChildren(empty('Person not found', ex.message)); }
  const state = { sort: 'newest', type: '' };
  const grid = h('div', {});
  const SORTS = { newest: (a, b) => (b.date || '0').localeCompare(a.date || '0'), oldest: (a, b) => (a.date || '9').localeCompare(b.date || '9'),
    popular: (a, b) => b.votes - a.votes, rating: (a, b) => (b.votes >= 50 ? b.vote : 0) - (a.votes >= 50 ? a.vote : 0), foryou: (a, b) => b.score - a.score };
  const paint = () => {
    const list = p.items.filter((i) => !state.type || i.type === state.type).sort(SORTS[state.sort]);
    grid.replaceChildren(list.length ? gridEl(list, (it) => ({ note: [it.year || 'Date TBA', it.role].filter(Boolean).join(' · '),
      ...(it.seen ? { badge: 'Watched', badgeCls: 'b-seen', quick: false } : {}) })) : empty('Nothing to show'));
  };
  const sort = h('select', { 'aria-label': 'Sort', onchange: () => { state.sort = sort.value; paint(); } },
    [['newest', 'Newest first'], ['oldest', 'Oldest first'], ['popular', 'Most popular'], ['rating', 'Highest rated'], ['foryou', 'Best for me']].map(([v, l]) => h('option', { value: v }, l)));
  const types = segmented('Type', [['', 'All'], ['movie', 'Movies'], ['tv', 'Series']], '', (v) => { state.type = v; paint(); });
  const bio = h('p', { class: 'overview bio clamp' }, p.bio || 'No biography available.');
  const facts = [p.known_for, p.born ? `Born ${day(p.born)}` : null, p.died ? `Died ${day(p.died)}` : null, p.place].filter(Boolean);
  paint();
  main.replaceChildren(h('div', { class: 'pad personpage' },
    h('div', { class: 'personhead' }, p.photo ? h('img', { src: IMG + 'h632' + p.photo, alt: '' }) : h('div', { class: 'nophoto' }, p.name[0]),
      h('div', { class: 'info' }, h('h1', {}, p.name), h('div', { class: 'facts' }, facts.map((f) => h('span', {}, f))), bio,
        p.bio.length > 420 ? h('button', { class: 'ghost', style: 'justify-self:start;padding-left:0', onclick: (e) => { bio.classList.toggle('clamp'); e.target.textContent = bio.classList.contains('clamp') ? 'Read more' : 'Show less'; } }, 'Read more') : null)),
    h('div', { class: 'inline sectionbar' }, h('h2', { class: 'section' }, `${p.known_for === 'Director' ? 'Directed' : 'Appears in'} (${p.items.length})`), types, sort), grid));
}

// ------------------------------------------------------------------ franchise in watch order
async function viewFranchise(kind, id, view = 'release', tv = null) {
  const main = shell(spinner());
  let f;
  try { f = await api(`/api/franchise/${kind}/${id}?tv=${tv == null ? -1 : tv ? 1 : 0}`); tv = f.tv; } catch (ex) { return main.replaceChildren(empty('Franchise not found', ex.message)); }
  const groups = view === 'series' && f.series.length ? f.series : f.release;
  let seen = f.seen;
  const count = h('b', {}), fill = h('i', {});
  const paint = () => { count.textContent = `${seen} of ${f.total} watched`; fill.style.width = (f.total ? Math.round(seen / f.total * 100) : 0) + '%'; };
  paint();
  const item = (it) => {
    const badge = () => (it.seen ? { badge: 'Watched', badgeCls: 'b-seen' } : it.n === f.next ? { badge: 'Next up', badgeCls: 'b-next' } : {});
    const el = card(it, { ...badge(), quick: it.released && !it.seen ? undefined : false, note: `${it.n}. ${it.year || ''}${it.type === 'tv' ? ' · Series' : ''}`,
      onUnseen: () => viewFranchise(kind, id, view, tv),
      onSeen: (node) => { it.seen = true; seen++; paint(); node.classList.add('seen'); node.querySelector('.quick')?.remove();
        node.querySelector('.badge')?.remove(); node.querySelector('.art').append(h('span', { class: 'badge b-seen' }, 'Watched')); } });
    if (it.seen) el.classList.add('seen');
    el.querySelector('.quick')?.lastChild.remove();   // no "not for me" here: this page is a checklist
    return el;
  };
  const tvBox = h('input', { type: 'checkbox', checked: tv, onchange: () => viewFranchise(kind, id, view, tvBox.checked) });
  main.replaceChildren(h('div', { class: 'pad' },
    h('div', { class: 'franchisehead' }, glyph(f.kind, f.id, 'big'), h('h1', {}, f.name)),
    h('div', { class: 'progressline' }, count, h('span', { class: 'track' }, fill),
      h('span', { class: 'dim' }, f.upcoming ? `${f.upcoming} more on the way` : '')),
    h('div', { class: 'inline', style: 'margin-top:14px' },
      f.series.length ? segmented('Order', [['release', 'Release order'], ['series', 'By movie series']], view, (key) => viewFranchise(kind, id, key, tv)) : null,
      f.has_tv && !f.tv_only ? switchEl(tvBox, 'Include TV series') : null),
    h('p', { class: 'hint', style: 'margin-top:10px' }, 'Numbered in release order, which is the order most people watch them in. Tick a poster to mark it as watched.'),
    groups.map((g) => [g.label ? h('h2', { class: 'section' }, g.label,
      h('small', { class: 'dim' }, `  ${g.items.filter((i) => i.seen).length} of ${g.items.filter((i) => i.released).length}`)) : null, h('div', { class: 'grid' }, g.items.map(item))])));
}

// ------------------------------------------------------------------ history
async function viewHistory() {
  const main = shell(spinner());
  const [data, re] = await Promise.all([api('/api/history'), api('/api/rewatches')]);
  let filter = '';
  const list = h('div', { class: 'list' });
  const chips = h('div', { class: 'chips small' });
  // One row per title. A title can be known several ways (watched, favourite, rated...): those become tags on its row.
  const byTitle = new Map();
  for (const i of data.items) { const k = i.type + ':' + i.id; if (!byTitle.has(k)) byTitle.set(k, { ...i, entries: [] }); const row = byTitle.get(k); row.entries.push(i); row.ts = Math.max(row.ts, i.ts); }
  const titles = [...byTitle.values()].sort((a, b) => b.ts - a.ts);
  const paint = () => {
    const chip = (key, label) => { const b = h('button', { type: 'button', class: 'chip', onclick: () => { filter = key; paint(); chips.querySelector('[aria-pressed="true"]')?.focus(); } }, label); pressed(b, filter === key); return b; };
    put(chips, chip('', `All (${titles.length})`), data.counts.filter((c) => c.source !== 'rewatch').map((c) => chip(c.source, `${c.label} (${c.n})`)),
      chip('#rewatched', `Rewatched (${re.items.length})`));
    if (filter === '#rewatched') {
      list.replaceChildren(...(re.items.length ? re.items.map((i) => h('a', { class: 'listrow', href: `#/title/${i.type}/${i.id}` },
        i.poster ? h('img', { src: IMG + 'w92' + i.poster, alt: '', loading: 'lazy' }) : h('span', { class: 'noimg' }),
        h('span', { class: 'grow' }, h('b', {}, i.title), h('small', {}, i.note || [...new Set(i.dates.map(monthYear))].join('  ·  '))),
        h('span', { class: 'tag' }, i.count ? `Watched ${i.count} times` : 'Series'), h('time', {}, monthYear(i.last))))
        : [empty('Nothing rewatched yet', 'When you watch something a second time in Remux, or log an extra viewing on its page, it appears here with every date.')]));
      return;
    }
    const rows = titles.filter((i) => !filter || i.entries.some((e) => e.source === filter));
    list.replaceChildren(...rows.map((i) => h('a', { class: 'listrow', href: `#/title/${i.type}/${i.id}` },
      i.poster ? h('img', { src: IMG + 'w92' + i.poster, alt: '', loading: 'lazy' }) : h('span', { class: 'noimg' }),
      h('span', { class: 'grow' }, h('b', {}, i.title), h('small', {}, [i.year, i.type === 'tv' ? 'Series' : 'Movie', langName(i.lang)].filter(Boolean).join(' · '))),
      h('span', { class: 'tags' }, i.entries.filter((e) => !filter || e.source === filter || i.entries.length <= 3).slice(0, 3).map((e) =>
        h('span', { class: 'tag ' + (e.weight < 0 ? 'neg' : '') }, e.label + (e.detail ? ` · ${e.detail}` : '')))), h('time', {}, day(i.ts)))));
    if (!rows.length) list.replaceChildren(empty('Nothing here yet'));
  };
  paint();
  main.replaceChildren(h('div', { class: 'pad' }, h('h1', { class: 'pagetitle' }, 'History'),
    h('p', { class: 'dim' }, `Everything SwiftRecs knows about what you have watched and rated. ` +
      (data.synced_at ? `Last read from Remux on ${dayTime(data.synced_at)}.` : 'Not read from Remux yet.') +
      (data.unmatched ? ` ${data.unmatched} entries could not be matched to a title.` : '')), chips, list));
}

// ------------------------------------------------------------------ my taste
async function viewTaste() {
  const main = shell(spinner());
  const p = await api('/api/profile');
  const meter = (label, v) => h('div', { class: 'meter' }, h('span', {}, label),
    h('span', { class: 'track' }, h('i', { style: `width:${Math.round(Math.min(1, v) * 100)}%` })),
    h('span', { class: 'dim' }, Math.round(v * 100) + '%'));
  // Genres you lean towards get a bar; the ones you lean away from are listed on their own, not as negative bars.
  const genres = p.profile.genres || [];
  const liked = genres.filter((g) => g.score > 0).slice(0, 12), skipped = genres.filter((g) => g.score < 0);
  const loved = p.titles.filter((t) => t.weight >= 0.8), likedOnes = p.titles.filter((t) => t.weight >= 0.5 && t.weight < 0.8 && ['onboard', 'thumb'].includes(t.source)), no = p.titles.filter((t) => t.weight < 0);
  main.replaceChildren(h('div', { class: 'pad' },
    h('h1', { class: 'pagetitle' }, `${ME.name}'s taste`),
    h('p', { class: 'dim' }, `${p.profile.liked || 0} liked and ${p.profile.disliked || 0} disliked titles shape your picks.` +
      (ME.dub?.langs?.length ? ` You also watch titles dubbed into ${ME.dub.langs.map(langName).join(' and ')}.` : '')),
    h('div', { class: 'actions' }, h('button', { class: 'primary', onclick: () => go('#/taste/rate') }, 'Rate more titles'),
      h('button', { onclick: () => go('#/taste/history') }, 'Rate from my history'),
      h('button', { onclick: () => go('#/preferences') }, 'Edit preferences'), h('button', { onclick: () => { location.hash = '#/home'; viewHome('foryou', true); } }, 'Rebuild my picks')),
    h('div', { class: 'cols' },
      cardBox('Language mix', null, p.profile.languages?.length ? p.profile.languages.map((l) => meter(l.name, l.share)) : h('p', { class: 'dim' }, 'Not set yet')),
      cardBox('Genres', null, liked.length ? liked.map((g) => meter(g.name, g.score)) : h('p', { class: 'dim' }, 'Not enough data yet'),
        skipped.length ? h('div', { class: 'skipped' }, h('span', { class: 'hint' }, 'You tend to skip'),
          h('div', { class: 'chips small' }, skipped.map((g) => h('span', { class: 'chip' }, g.name)))) : null)),
    loved.length ? rowEl({ title: 'Loved', items: loved }, { quick: false }) : null,
    likedOnes.length ? rowEl({ title: 'Liked', items: likedOnes }, { quick: false }) : null,
    no.length ? rowEl({ title: 'Not for you', items: no }, { quick: false }) : null));
}

// ------------------------------------------------------------------ watchlist
async function viewWatchlist() {
  const main = shell(spinner());
  const { items } = await api('/api/watchlist');
  const count = h('p', { class: 'dim' }, items.length ? `${items.length} title${items.length === 1 ? '' : 's'} saved for later. They leave this list when you watch or rate them.` : '');
  main.replaceChildren(h('div', { class: 'pad' }, h('h1', { class: 'pagetitle' }, 'Watchlist'), count,
    items.length ? byType(items, (it) => ({ wanted: it.from === 'SwiftRecs', note: [it.year, it.from === 'Remux' ? 'from Remux' : `added ${monthYear(it.added)}`].filter(Boolean).join(' · ') }))
      : empty('Your watchlist is empty', 'Use the bookmark on any poster, or "Add to watchlist" on a title page.')));
}

const _normTitle = (s) => (s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();

// ------------------------------------------------------------------ imported from the server
async function viewImport(onboarding = false, preloaded = null) {
  let main, bar = null;
  if (onboarding) { main = h('div', { class: 'wizard' }); bar = h('div', { class: 'bar' }); $app.replaceChildren(main, bar); window.scrollTo(0, 0); main.append(spinner()); }
  else main = shell(spinner());
  let d = preloaded || await api('/api/import');
  let tab = (d.groups.find((g) => g.items.length) || d.groups[0]).id;
  const WHERE = { netflix: 'Watched on Netflix', favorites: 'Favourite on your server', watched: 'Watched on your server', progress: 'Started on your server', watchlist: 'On your server watchlist' };
  const grid = h('div', {}), tabs = h('div', { class: 'chips small', style: 'margin-top:18px' });
  const paintTabs = () => put(tabs, d.groups.map((g) => { const b = h('button', { type: 'button', class: 'chip', onclick: () => { tab = g.id; paintTabs(); paintGrid(); } },
    `${g.label} (${g.items.length})`, g.items.length ? h('small', {}, `${g.rated} rated`) : null); pressed(b, g.id === tab); return b; }));
  const paintGrid = () => {
    const g = d.groups.find((x) => x.id === tab);
    grid.replaceChildren(g.items.length ? h('div', { class: 'grid' }, g.items.map((it) => rateCard(it, (was, now) => {
      it.mine = now; if (!was && now) g.rated++; if (was && !now) g.rated--; paintTabs(); }, it.mine, [WHERE[g.id], it.detail].filter(Boolean).join(' · '))))
      : empty(`Nothing imported as ${g.label.toLowerCase()}`, g.id === 'favorites' && !d.prefs.fav_import ? 'Importing favourites is switched off above.' : 'Titles appear here after the next history read.'));
  };
  const sw = (key, label, text) => { const box = h('input', { type: 'checkbox', checked: !!d.prefs[key], onchange: async () => {
      box.disabled = true;
      try { const r = await api('/api/import/prefs', { [key]: box.checked }); d = await api('/api/import'); d.prefs = r.prefs; draw(); toast('Saved'); }
      catch (ex) { box.checked = !box.checked; toast(ex.message, 5000); }
      box.disabled = false; } });
    return switchEl(box, label, text); };
  // ---- Netflix: upload the viewing-history file, review the matches, then import
  const nfArea = h('div', {});
  const nfFile = h('input', { type: 'file', accept: '.csv,text/csv', class: 'filepick' });
  const nfPreview = async (text, profile = '') => {
    nfArea.replaceChildren(spinner(), h('p', { class: 'hint', style: 'text-align:center' }, 'Reading the file and matching titles. A long history can take a minute.'));
    let r;
    try { r = await api('/api/import/netflix/preview', { csv: text, profile }); }
    catch (ex) { return nfArea.replaceChildren(h('p', { class: 'err' }, ex.message)); }
    if (r.profiles) return nfArea.replaceChildren(h('p', { class: 'dim' }, 'This file covers several Netflix profiles. Which one is yours?'),
      h('div', { class: 'chips small' }, r.profiles.map((p) => h('button', { type: 'button', class: 'chip', 'aria-pressed': 'false', onclick: () => nfPreview(text, p) }, p))));
    const rowFor = (it, checked) => { const box = h('input', { type: 'checkbox', checked });
      return Object.assign(h('label', { class: 'listrow pick' }, box, it.poster ? h('img', { src: IMG + 'w92' + it.poster, alt: '', loading: 'lazy' }) : h('span', { class: 'noimg' }),
        h('span', { class: 'grow' }, h('b', {}, it.title + (it.year ? ` (${it.year})` : '')),
          h('small', {}, (_normTitle(it.netflix) === _normTitle(it.title) ? '' : `Netflix: ${it.netflix} · `) + (it.type === 'tv' ? `${it.n} episode${it.n === 1 ? '' : 's'}` : (it.n > 1 ? `watched ${it.n} times` : 'Movie')))),
        it.known ? h('span', { class: 'tag' }, 'Already in your profile') : null, h('time', {}, it.last ? monthYear(it.last) : '')), { it, box }); };
    const sure = r.matched.filter((m) => m.sure).map((m) => rowFor(m, true));
    const unsure = r.matched.filter((m) => !m.sure).map((m) => rowFor(m, false));
    const all = [...sure, ...unsure];
    const go = h('button', { class: 'primary' });
    const paintGo = () => { const n = all.filter((x) => x.box.checked).length; go.textContent = `Import ${n} title${n === 1 ? '' : 's'}`; go.disabled = !n; };
    all.forEach((x) => x.box.addEventListener('change', paintGo)); paintGo();
    go.onclick = async () => {
      go.disabled = true; go.textContent = 'Importing…';
      try { const res = await api('/api/import/netflix/save', { items: all.filter((x) => x.box.checked).map(({ it }) => ({ type: it.type, id: it.id, n: it.n, last: it.last, dates: it.dates })) });
        toast(`Imported ${res.saved} titles from Netflix. Your picks will rebuild.`, 6000); nfFile.value = ''; nfArea.replaceChildren();
        d = await api('/api/import'); tab = 'netflix'; draw(); }
      catch (ex) { toast(ex.message, 6000); paintGo(); } };
    const span = r.first && r.latest ? ` between ${monthYear(r.first)} and ${monthYear(r.latest)}` : '';
    put(nfArea,
      h('p', { style: 'margin-top:14px' }, h('b', {}, `${r.viewings.toLocaleString()} viewings`), `${span}, covering ${r.matched.length + r.unmatched.length} different titles.`),
      sure.length ? [h('h3', { style: 'margin-top:16px' }, `Matched (${sure.length})`), h('div', { class: 'list' }, sure)] : null,
      unsure.length ? [h('h3', { style: 'margin-top:16px' }, `Check these (${unsure.length})`), h('p', { class: 'hint' }, 'The name did not match exactly, so these are best guesses. Tick the ones that are right.'), h('div', { class: 'list' }, unsure)] : null,
      r.unmatched.length ? h('p', { class: 'hint', style: 'margin-top:12px' }, `Not found, and skipped (${r.unmatched.length}): ` + r.unmatched.slice(0, 12).map((u) => u.netflix).join(', ') + (r.unmatched.length > 12 ? ' …' : '')) : null,
      h('div', { class: 'savebar' }, h('span', { class: 'dim' }, 'Nothing is saved until you press import'), go));
  };
  nfFile.onchange = async () => { const f = nfFile.files[0]; if (f) nfPreview(await f.text()); };
  const nfBox = h('section', { class: 'statcard narrow' }, h('header', {}, h('h3', {}, 'Import from Netflix')),
    h('p', { class: 'hint' }, 'On netflix.com open Account, choose your profile, then Viewing activity, and press "Download all" at the bottom. Choose that file here. Titles are matched by name and you review them before anything is saved.'),
    h('label', { class: 'sr', for: 'nf-file' }, 'Netflix viewing history file'), Object.assign(nfFile, { id: 'nf-file' }), nfArea);
  const draw = () => {
    paintTabs(); paintGrid();
    main.replaceChildren(h('div', { class: onboarding ? '' : 'pad' },
      onboarding ? [h('h1', {}, 'Here is what we found on your server'), wizardSteps(3)] : h('h1', { class: 'pagetitle' }, 'Imported from your server'),
      h('p', { class: 'dim' }, 'These were read from your account. Tap a poster to say how you felt, or leave them as they are. Your own rating always wins over what was imported.'),
      h('section', { class: 'statcard narrow' }, h('header', {}, h('h3', {}, 'Favourites')),
        h('div', { class: 'switches' },
          sw('fav_import', 'Import my favourites', 'Keeps your favourites in step with your server and counts each one as "Liked".'),
          d.prefs.fav_import ? sw('fav_watched', 'Treat favourites as watched', 'On: favourites are left out of your picks. Off: a favourite you have not watched can still be recommended.') : null)),
      nfBox,
      d.groups.find((g) => g.id === 'netflix')?.items.length ? h('div', { class: 'actions', style: 'margin-top:10px' }, h('button', { class: 'ghost', onclick: async () => {
        if (!await confirmBox('Remove everything imported from Netflix?', 'Those titles stop counting as watched. Ratings you gave them yourself are kept.', 'Remove')) return;
        const r = await api('/api/import/netflix/remove', {}); toast(`Removed ${r.removed} Netflix titles`); d = await api('/api/import'); draw(); } }, 'Remove my Netflix import')) : null,
      tabs, grid,
      d.synced_at ? h('p', { class: 'hint', style: 'margin-top:18px' }, `Last read from your server on ${dayTime(d.synced_at)}.`) : null));
  };
  draw();
  if (bar) wizardBar(bar, () => viewOnboarding(2), h('span', { class: 'dim' }, 'Step 3 of 3 · Optional: rate as many or as few as you like'),
    h('button', { class: 'primary', onclick: () => viewOnboarding(3) }, 'Next'));
}

// ------------------------------------------------------------------ preferences
async function viewPreferences() {
  const main = shell(spinner());
  const p = await api('/api/profile');
  const langs = { ...(ME.langs || {}) };
  const dub = Object.fromEntries((ME.dub?.langs || []).map((l) => [l, 1]));
  const moods = Object.fromEntries((ME.groups || []).map((g) => [g, 1]));
  const on = (o) => Object.keys(o).filter((k) => o[k] > 0).sort().map((k) => [k, o[k]]);   // a chip tapped back off is no change
  const state = () => JSON.stringify([on(langs), dubChosen(langs, dub), on(moods)]);
  const before = state();
  const status = h('span', { class: 'dim' }, 'No changes');
  const save = h('button', { class: 'primary', disabled: true }, 'Save changes');
  const dirty = () => { const changed = state() !== before; save.disabled = !changed; status.textContent = changed ? 'Unsaved changes' : 'No changes'; };
  const watch = (el) => { el.addEventListener('click', () => setTimeout(dirty, 0)); return el; };
  save.onclick = async () => {
    const picked = Object.fromEntries(Object.entries(langs).filter(([, v]) => v > 0));
    if (!Object.keys(picked).length) return toast('Pick at least one language');
    save.disabled = true; status.textContent = 'Saving…';
    try {
      const chosen = dubChosen(picked, dub);
      const d = { enabled: chosen.length > 0, langs: chosen };
      const g = Object.keys(moods).filter((k) => moods[k]);
      await api('/api/profile/languages', { langs: picked }); await api('/api/profile/dub', { langs: chosen }); await api('/api/profile/groups', { groups: g });
      ME.langs = picked; ME.dub = d; ME.groups = g;
      toast('Saved. Your picks will rebuild with the new preferences.'); viewPreferences();
    } catch (ex) { toast(ex.message, 5000); dirty(); }
  };
  const section = cardBox;
  main.replaceChildren(h('div', { class: 'pad prefpage' },
    h('h1', { class: 'pagetitle' }, 'Preferences'),
    ...languageCards(langs, dub, dirty),
    section('Moods and genres', 'What you are usually in the mood for. Pick as many as you like.',
      watch(chipSet(p.all_groups.map((g) => [g.key, g.label]), moods, (v) => (v ? 0 : 1)))),
    section('Imported from your server', 'Favourites, watched titles and your watchlist are read from your account. Choose how favourites are used, and rate what was imported.',
      h('div', { class: 'actions' }, h('button', { onclick: () => go('#/import') }, 'Review imported titles'))),
    section('Titles you have rated', `${p.profile.liked || 0} liked and ${p.profile.disliked || 0} disliked titles also shape your picks.`,
      h('div', { class: 'actions' }, h('button', { onclick: () => go('#/taste/rate') }, 'Rate more titles'), h('button', { onclick: () => go('#/taste/history') }, 'Rate from my history'),
        h('button', { onclick: () => go('#/taste') }, 'See my taste'))),
    h('div', { class: 'savebar' }, status, save)));
}

// ------------------------------------------------------------------ profile
async function viewProfile() {
  const link = (href, title, text) => h('a', { class: 'linkcard', href }, h('span', {}, h('b', {}, title), h('small', {}, text)), icon('M9 5l7 7-7 7'));
  shell(h('div', { class: 'pad profilepage' },
    h('div', { class: 'profilehead' }, h('span', { class: 'avatar big' }, (ME.name || '?')[0].toUpperCase()),
      h('div', {}, h('h1', {}, ME.name), h('span', { class: 'role' + (ME.is_admin ? ' admin' : '') }, ME.is_admin ? 'Admin' : 'Viewer'),
        h('p', { class: 'dim' }, 'Signed in with your Remux account.'))),
    h('div', { class: 'linkgrid' },
      link('#/taste', 'My taste', 'What your picks are built from, and the titles you have rated'),
      link('#/preferences', 'Preferences', 'Languages, dubbed content and the moods you chose at the start'),
      link('#/taste/history', 'Rate from my history', 'Tell SwiftRecs how you felt about what you have watched'),
      link('#/watchlist', 'Watchlist', 'Titles you have saved for later'),
      link('#/import', 'Imported from your server', 'Favourites, watched titles and watchlist read from your account'),
      link('#/history', 'History', 'Everything you have watched and rated'),
      link('#/home/stats', 'Stats', 'Hours, streaks and what you watch most'),
      link('#/home/following', 'Your stuff', 'New episodes and the franchises you follow'),
      ME.is_admin ? link('#/admin', 'Admin', 'People, the Remux connection and maintenance') : null),
    h('section', { class: 'statcard' }, h('header', {}, h('h3', {}, 'Account')),
      h('p', { class: 'hint' }, 'Signing out only affects this browser profile. Your taste and history are kept.'),
      h('div', { class: 'actions' }, h('button', { onclick: signOut }, 'Sign out')))));
}

// ------------------------------------------------------------------ rate what you have already watched
async function viewRateHistory() {
  const main = shell(spinner());
  const { items } = await api('/api/history');
  const key = (i) => i.type + ':' + i.id;
  const rated = new Set(items.filter((i) => ['onboard', 'thumb', 'rating'].includes(i.source)).map(key));
  const seenKeys = new Set(), todo = [];
  for (const i of items) {   // newest first, one card per title
    if (!['watch', 'seen', 'rewatch', 'progress', 'manual_progress', 'favorite'].includes(i.source) || rated.has(key(i)) || seenKeys.has(key(i))) continue;
    seenKeys.add(key(i)); todo.push(i);
  }
  let left = todo.length;
  const count = h('p', { class: 'dim' });
  const paint = () => (count.textContent = left ? `${left} watched title${left === 1 ? '' : 's'} you have not rated yet. Tap a poster to say how you felt.` : 'Everything you have watched is rated.');
  paint();
  const cards = (list) => h('div', { class: 'grid' }, list.map((it) => rateCard(it, (was, now) => { if (!was && now) left--; if (was && !now) left++; paint(); })));
  const movies = todo.filter((i) => i.type === 'movie'), shows = todo.filter((i) => i.type === 'tv');
  main.replaceChildren(h('div', { class: 'pad' }, h('h1', { class: 'pagetitle' }, 'Rate from my history'), count,
    h('div', { class: 'actions' }, h('button', { onclick: () => go('#/taste') }, 'Back to my taste')),
    ...(todo.length ? [movies.length ? [h('h2', { class: 'section' }, `Movies (${movies.length})`), cards(movies)] : [],
      shows.length ? [h('h2', { class: 'section' }, `Series (${shows.length})`), cards(shows)] : []].flat()
      : [empty('Nothing waiting', 'Titles you watch in Remux or mark as watched will appear here until you rate them.')])));
}

// ------------------------------------------------------------------ admin
// true when version string `a` (e.g. "0.3.0") is newer than `b`
function newer(a, b) {
  if (!a || !b) return false;
  const pa = a.split('.').map(Number), pb = b.split('.').map(Number);
  for (let i = 0; i < 3; i++) { if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) > (pb[i] || 0); }
  return false;
}
async function viewAdmin() {
  const main = shell(spinner());
  let a;
  try { a = await api('/api/admin/overview'); } catch (ex) { return main.replaceChildren(empty('Admins only', ex.message)); }
  const act = (label, path, done, body = {}, cls = '', ask = null) => { const b = h('button', { class: cls, onclick: async () => {
    if (ask && !await confirmBox(...ask)) return;
    b.disabled = true; const old = b.textContent; b.textContent = 'Working…';
    try { await api(path, body); toast(done); route(true); } catch (ex) { toast(ex.message, 5000); b.disabled = false; b.textContent = old; } } }, label); return b; };
  const tile = (big, label, sub) => h('div', { class: 'stat' }, h('b', {}, String(big)), h('span', {}, label), sub ? h('small', {}, sub) : null);
  const hook = h('input', { type: 'text', readonly: true, value: a.webhook.url, onclick: (e) => e.target.select() });
  const copy = h('button', { onclick: async () => { try { await navigator.clipboard.writeText(a.webhook.url); toast('Address copied'); } catch { hook.select(); } } }, 'Copy');
  const box = cardBox;
  const person = (u) => h('div', { class: 'personrow' },
    h('span', { class: 'avatar' }, (u.name || '?')[0].toUpperCase()),
    h('div', { class: 'who' }, h('b', {}, u.name, u.me ? h('small', {}, '  you') : null),
      h('small', {}, [u.onboarded ? 'Taste set up' : (u.signed_in ? 'Signed in, taste not set up' : 'Has not signed in'),
        `${u.watched} watched`, `${u.rated} rated`, `${u.viewings} viewings logged`, u.languages.map(langName).join(', ') || null,
        u.synced_at ? `history read ${day(u.synced_at)}` : null].filter(Boolean).join('  ·  '))),
    h('span', { class: 'role' + (u.is_admin ? ' admin' : '') }, u.is_admin ? 'Admin' : 'Viewer'),
    h('div', { class: 'rowactions' },
      u.is_admin ? (u.me && a.users.filter((x) => x.is_admin).length === 1 ? null : act('Remove admin', '/api/admin/set-admin', `${u.name} is now a viewer`, { user_id: u.id, admin: false }, 'ghost',
          [`Remove admin from ${u.name}?`, 'They will no longer be able to open this page or change the connection.', 'Remove admin']))
        : act('Make admin', '/api/admin/set-admin', `${u.name} is now an admin`, { user_id: u.id, admin: true }, '',
          [`Make ${u.name} an admin?`, 'Admins can change the Remux connection, reset anyone\'s taste and manage other admins.', 'Make admin']),
      h('button', { class: 'ghost', onclick: async () => {
        if (!await confirmBox(`Reset ${u.name}'s taste?`, `This permanently clears their answers, ratings, watchlist and SwiftRecs' own viewing log (including Netflix imports and viewings entered by hand). It cannot be undone. Their account, admin rights and sign-ins are kept. Their Remux history is read again at the next sync, with only the latest play date for each title.`, 'Reset taste', u.name)) return;
        await api('/api/admin/reset-user', { user_id: u.id }); toast('Cleared'); route(true); } }, 'Reset taste')));
  main.replaceChildren(h('div', { class: 'pad adminpage' },
    h('h1', { class: 'pagetitle' }, 'Admin'),
    h('div', { class: 'stats-hero' }, tile(a.users.length, 'people on Remux', `${a.users.filter((u) => u.signed_in).length} signed in here`),
      tile(a.users.filter((u) => u.onboarded).length, 'taste profiles set up'), tile(a.viewings.toLocaleString(), 'viewings logged'),
      tile(a.last_sync ? new Date(a.last_sync * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : '—', 'last history read', `every ${a.sync_minutes} minutes`)),
    h('div', { class: 'statgrid' },
      box('Remux connection', null, h('p', { class: 'connline' }, h('i', { class: 'dot' }), a.remux_url),
        h('div', { class: 'actions' }, h('button', { onclick: async () => { if (await confirmBox('Change the connection?', 'A wrong address or key stops sign-in and history for everyone until it is corrected. The new details are tested before they are saved.', 'Continue')) viewSetup(true); } }, 'Change connection'), act('Read history now', '/api/admin/sync', 'History read from Remux'))),
      box('Recommendations', `Picks rebuild on their own whenever someone's taste changes. ${a.cache_entries.toLocaleString()} TMDB lookups are cached.`,
        h('div', { class: 'actions' }, act("Rebuild everyone's picks", '/api/admin/rebuild', 'Picks will rebuild on next visit', {}, '', ['Rebuild everyone\'s picks?', 'Nothing is lost. Each person\'s home page takes a few seconds longer the next time they open it.', 'Rebuild']))),
      box('Title page buttons', 'Choose which "Open in" buttons everyone sees on a title page. "Play on…" is always shown.',
        h('div', { class: 'switches' }, [['jellyfin', 'Open in Jellyfin', 'The Jellyfin web player on your server'],
          ['remux', 'Open in Remux', "Remux's own web player, if it is installed on your server"],
          ['moonfin', 'Open in Moonfin', 'The Moonfin app on the same device']].map(([key, label, text]) => {
          const box = h('input', { type: 'checkbox', checked: !!a.buttons[key], onchange: async () => {
            try { const r = await api('/api/admin/buttons', { [key]: box.checked }); CFG.buttons = r.buttons; toast(`${label}: ${box.checked ? 'on' : 'off'}`); }
            catch (ex) { box.checked = !box.checked; toast(ex.message, 5000); } } });
          return switchEl(box, label, text);
        }))),
      // A saved key affects everyone, so replacing or removing one asks first.
      ...[['mdblist', 'MDBList', a.has_mdblist_key, 'Rotten Tomatoes scores', 'Posters and title pages will stop showing Rotten Tomatoes scores.',
        (r) => { CFG.rt = true; return r.sample && (r.sample.rt || r.sample.rt_audience) ? `Key works. Test title: critics ${r.sample.rt || 'n/a'}, audience ${r.sample.rt_audience || 'n/a'}.` : 'Key saved, but the test title came back without Rotten Tomatoes scores.'; },
        a.has_mdblist_key ? 'On: critics and audience scores are shown' : 'Off: only the star rating is shown',
        h('p', { class: 'hint' }, 'Critics (tomato) and audience (popcorn) scores come from MDBList. Your API key is at the bottom of ',
          h('a', { class: 'link', href: 'https://mdblist.com/preferences/', target: '_blank', rel: 'noopener' }, 'mdblist.com/preferences'), '. The free tier allows 1,000 lookups a day.')],
      ['omdb', 'OMDb', a.has_omdb_key, 'IMDb and Metacritic scores (optional)', 'Title pages will go back to showing only the TMDB score.', () => 'OMDb key saved.',
        a.has_omdb_key ? 'On: OMDb key saved' : 'Off: no OMDb key',
        h('p', { class: 'hint' }, 'OMDb no longer provides Rotten Tomatoes scores. It is only needed for IMDb and Metacritic numbers when you have no MDBList key. Free key at ', h('a', { class: 'link', href: 'https://www.omdbapi.com/apikey.aspx', target: '_blank', rel: 'noopener' }, 'omdbapi.com'),
          ' (choose the free tier and confirm the email it sends), then paste it here.')]].map(([path, name, has, title, removeText, savedMsg, state, help]) => {
        const keyIn = h('input', { type: 'password', placeholder: has ? 'Key saved. Paste a new one to replace it.' : `Paste your ${name} API key`, 'aria-label': `${name} API key`, autocomplete: 'off' });
        const save = h('button', { class: 'primary', onclick: async () => {
          if (!keyIn.value.trim()) return toast('Paste the key first');
          if (has && !await confirmBox(`Replace the ${name} key?`, 'The saved key is replaced for everyone. The new key is tested first; if the test fails, the saved key is kept.', 'Replace key')) return;
          save.disabled = true; save.textContent = 'Checking…';
          try { const r = await api('/api/admin/' + path, { key: keyIn.value }); toast(savedMsg(r), 7000); route(true); }
          catch (ex) { toast(ex.message, 6000); save.disabled = false; save.textContent = 'Save key'; } } }, 'Save key');
        const remove = has ? h('button', { class: 'ghost', onclick: async () => {
          if (!await confirmBox(`Remove the ${name} key?`, removeText, 'Remove key')) return;
          await api('/api/admin/' + path, { key: '' }); if (path === 'mdblist') CFG.rt = false; toast('Key removed'); route(true); } }, 'Remove key') : null;
        return box(title, null, h('p', { class: 'connline' }, h('i', { class: 'dot' + (has ? '' : ' off') }), state), help, h('div', { class: 'copyline' }, keyIn, save), remove);
      }),
      (() => {
        const mins = a.all_devices_until ? Math.max(1, Math.round((a.all_devices_until * 1000 - Date.now()) / 60000)) : 0;
        const box = h('input', { type: 'checkbox', checked: mins > 0, onchange: async () => {
          if (box.checked && !await confirmBox("Show everyone's devices?", "For one hour, admins will see every person's devices under \"Play on…\" and can start a title on them. Use this only to test remote play. It switches itself off.", 'Turn on for an hour')) { box.checked = false; return; }
          try { await api('/api/admin/all-devices', { on: box.checked }); toast(box.checked ? "On for one hour: admins can see everyone's devices" : 'Off: everyone sees only their own devices'); route(true); }
          catch (ex) { box.checked = !box.checked; toast(ex.message, 5000); } } });
        return cardBox('Troubleshooting', null, h('div', { class: 'switches' }, switchEl(box, "Show everyone's devices in \"Play on…\"",
          mins ? `On. Switches itself off in about ${mins} minute${mins === 1 ? '' : 's'}.` : 'Off. Each person sees only their own devices. For testing remote play; turns itself off after an hour.')));
      })(),
      (() => {
        const m = a.film_model || {}, info = m.info;
        // Switching rebuilds everyone's picks, so it asks first, both ways, and puts the switch back if cancelled.
        const sw = h('input', { type: 'checkbox', checked: !!(m.on && info), disabled: !info, onchange: async () => {
          const on = sw.checked;
          if (!await confirmBox(on ? 'Turn on the trained movie model?' : 'Turn off the trained movie model?',
            "Everyone's movie picks are rebuilt with this change the next time they open SwiftRecs. You can switch back later, but every switch rebuilds everyone's picks again.",
            on ? 'Turn on' : 'Turn off')) { sw.checked = !on; return; }
          try { await api('/api/admin/film-model', { on }); toast(on ? "Movie model on. Everyone's picks will rebuild." : "Movie model off. Everyone's picks will rebuild.", 5000); }
          catch (ex) { sw.checked = !on; toast(ex.message, 5000); } } });
        return cardBox('Trained movie model', null,
          h('div', { class: 'switches' }, switchEl(sw, 'Use the trained movie model for movie picks',
            info ? `Learned from 32 million movie ratings, covering ${info.films.toLocaleString()} movies. Series and most movies after 2023 are not affected.`
              : 'No model file was found in this install, so picks use TMDB lists only.')),
          info ? h('p', { class: 'hint' }, `What it costs: about ${info.mb} MB of disk (already inside the image), about 1 MB of memory, and under a second added each time a person's picks are rebuilt. Nothing is trained on this server and nothing is sent anywhere. With it off, picks work as they did before 0.3.2.`) : null,
          info ? h('p', { class: 'hint' }, 'Trained on the MovieLens 32M dataset from GroupLens Research (Harper and Konstan, 2015), for non-commercial use.') : null);
      })(),
      box('SwiftRecs version', null,
        h('p', { class: 'versionline' }, h('b', {}, a.version), newer(a.latest, a.version)
          ? h('span', { class: 'role admin' }, `${a.latest} available`) : h('span', { class: 'role' }, a.latest ? 'Up to date' : 'Could not check for updates')),
        h('p', { class: 'hint' }, newer(a.latest, a.version) ? 'Update the container to get the new version. Your data is backed up automatically before any upgrade.'
          : 'Updates are checked against the GitHub releases a few times a day.'),
        h('div', { class: 'actions' }, h('a', { class: 'link', href: 'https://github.com/daivikpatel9/SwiftRecs/releases', target: '_blank', rel: 'noopener' }, 'Release notes'))),
      h('div', { class: 'wide' }, box('Instant updates (optional)',
        'Add this address as a webhook in the Remux dashboard for the PlaybackStop and UserDataSaved events, sending all properties. Updates become immediate instead of waiting for the next history read.',
        h('div', { class: 'copyline' }, hook, copy),
        h('p', { class: 'hint' }, a.webhook.events ? `${a.webhook.events} events received, last on ${day(a.webhook.last)}.` : 'No events received yet.')))),
    h('h2', { class: 'section pad0' }, 'People', h('small', { class: 'dim' }, '  the first person to sign in is the admin; admins can add more here')),
    h('div', { class: 'peoplelist' }, a.users.map(person))));
}

// ------------------------------------------------------------------ router + boot
function route(force) {
  if (!ME) return;
  SEARCHSEQ++;
  const [, page = 'home', a, b] = (location.hash || '#/home').split('/');
  if (page === 'home' && a === 'releases') return location.replace('#/releases');   // the old "Release tracker" tab
  if (page === 'home') return viewHome(a || 'foryou');
  if (page === 'discover') return viewDiscover(a || 'mood');
  if (page === 'catalogs') return viewCatalogs(a, b);
  if (page === 'watchlist') return viewWatchlist();
  if (page === 'releases') return viewReleases(a);
  if (page === 'import') return viewImport();
  if (page === 'franchise' && a && b) return viewFranchise(a, b);
  if (page === 'person' && a) return viewPerson(a);
  if (page === 'history') return viewHistory();
  if (page === 'taste') return a === 'history' ? viewRateHistory() : a === 'rate' ? viewRateMore() : viewTaste();
  if (page === 'admin') return viewAdmin();
  if (page === 'profile') return viewProfile();
  if (page === 'preferences') return viewPreferences();
  if (page === 'title' && a && b) return viewTitle(a, b);
  if (page === 'search' && a) return viewSearch(decodeURIComponent(a));
  viewHome('foryou');
}
window.addEventListener('hashchange', () => route());
async function start() {
  try { ME = await api('/api/me'); } catch { return; }
  // People with no history and no answers yet go through the taste setup first.
  if (!ME.onboarded && ME.signals < 5) viewOnboarding(1); else route();
}
(async () => {
  try { CFG = await (await fetch('/api/config')).json(); document.title = CFG.name; } catch {}
  if (!CFG.configured) return viewSetup();
  const r = await fetch('/api/me');
  if (r.status === 401) viewLogin(); else start();
})();
