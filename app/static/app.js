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
// GET without a body, POST with one; `method` is only for the odd other verb (DELETE).
async function api(path, body, method) {
  const r = await fetch(path, body === undefined ? (method ? { method } : {}) : {
    method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (r.status === 401 && path !== '/api/login') { ME = null; viewLogin(); throw new Error('Signed out'); }
  const data = await r.json().catch(() => ({}));
  // The server explains failures in `detail`: a sentence, or (for invalid input) a list of problems.
  const detail = typeof data.detail === 'string' ? data.detail : Array.isArray(data.detail) && data.detail[0]?.msg ? `Invalid request: ${data.detail[0].msg}` : '';
  if (!r.ok) throw new Error(detail || 'Something went wrong');
  // Anything that changes what the picks are built from (a rating, a part singled out, progress, a viewing, languages,
  // an import) makes the list on screen out of date: the home page then offers to rebuild it.
  if (body !== undefined && /^\/api\/(rate|aspects|progress|plays|profile\/|import\/|backup\/import)/.test(path)) { STALE = true; onStale?.(); }
  return data;
}
let STALE = false;     // taste changed since the picks on screen were built
let HOME_REFRESH = false;   // the next time the picks are shown, ask the server to rebuild them first
let ROUTESEQ = 0;
let onStale = null;    // the home page's "Rebuild list" button, while that page is showing
function toast(msg, ms = 3200, action) {
  $toast.replaceChildren(msg, ...(action ? [h('button', { onclick: () => { $toast.hidden = true; action[1](); } }, action[0])] : []));
  const fresh = $toast.hidden; $toast.hidden = false;
  if (fresh && !MOTION.calm) $toast.animate([{ translate: '0 16px', opacity: 0 }, { translate: '0 0', opacity: 1 }], { duration: 240, easing: MOTION.ease });   // slides up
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
const IC = { bookmark: 'M6 3h12v18l-6-4-6 4z', heart: 'M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z',
  thumb: 'M7 11v9H4v-9zM7 11l4-7a2 2 0 0 1 2 2v4h5a2 2 0 0 1 2 2.3l-1 6a2 2 0 0 1-2 1.7H7', left: 'M15 5l-7 7 7 7', right: 'M9 5l7 7-7 7',
  muted: 'M4 9v6h4l5 4V5L8 9zM17 9.5l4 5M21 9.5l-4 5', sound: 'M4 9v6h4l5 4V5L8 9zM16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12',
  check: 'M5 12.5l4.5 4.5L19 7.5', x: 'M6 6l12 12M18 6L6 18', play: 'M8 5.5v13l11-6.5z', search: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-4.3-4.3',
  chevron: 'M6 9l6 6 6-6', filter: 'M4 6h16M7 12h10M10 18h4',
  // TVs and the remote
  tv: 'M3 5h18v12H3zM8 21h8M12 17v4', power: 'M12 3v8M6.3 6.8a8 8 0 1 0 11.4 0', pause: 'M9 5.5v13M15 5.5v13', stop: 'M6.5 6.5h11v11h-11z',
  rewind: 'M3.5 12a8.5 8.5 0 1 0 2.5-6M3.5 3.5V8H8', forward: 'M20.5 12a8.5 8.5 0 1 1-2.5-6M20.5 3.5V8H16',
  prev: 'M6 5.5v13M18.5 5.5L9 12l9.5 6.5z', next: 'M18 5.5v13M5.5 5.5L15 12l-9.5 6.5z',
  voldown: 'M4 9.5h3.5L12 5.5v13l-4.5-4H4zM16 12h5', volup: 'M4 9.5h3.5L12 5.5v13l-4.5-4H4zM15.5 12h5M18 9.5v5',
  mute: 'M4 9.5h3.5L12 5.5v13l-4.5-4H4zM16 9.5l5 5M21 9.5l-5 5', back: 'M9 14L4 9l5-5M4 9h10.5a5.5 5.5 0 0 1 0 11H11',
  home: 'M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z', up: 'M6 15l6-6 6 6', down: 'M6 9l6 6 6-6', left: 'M15 6l-6 6 6 6', right: 'M9 6l6 6-6 6' };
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
// Universes with their own picture in /static/universes; the rest fall back to the drawn line symbols above.
const UNI_ART = new Set(Object.keys(UNI));
function glyph(kind, id, cls = '') {
  const art = kind !== 'universe' ? 'series' : UNI_ART.has(id) ? id : 'generic';
  const [d, bg, ink] = kind === 'universe' ? (UNI[id] || GENERIC_UNI) : SERIES_GLYPH;
  const img = h('img', { src: `/static/universes/${art}.png`, alt: '', draggable: 'false', loading: 'lazy' });
  const el = h('span', { class: 'glyph art ' + cls }, img);
  // If a picture is missing, show the old symbol instead of a broken image.
  img.onerror = () => { el.classList.remove('art'); el.style.cssText = `background:${bg};color:${ink}`; el.replaceChildren(icon(d)); };
  return el;
}

// ------------------------------------------------------------------ ratings on posters
const STAR = '<img src="/static/scores/star.png" alt="" draggable="false">';
const TOMATO = '<img src="/static/scores/tomato.png" alt="" draggable="false">';
const SPLAT = '<img src="/static/scores/splat.png" alt="" draggable="false">';
const POPCORN = '<img src="/static/scores/popcorn.png" alt="" draggable="false">';
const POPCORN_SPILL = '<img src="/static/scores/spilled.png" alt="" draggable="false">';
const popcorn = (score) => pic(parseInt(score, 10) >= 60 ? POPCORN : POPCORN_SPILL);
const pic = (markup) => { const s = document.createElement('span'); s.className = 'pic'; s.innerHTML = markup; return s; };
const tomato = (rt) => pic(parseInt(rt, 10) >= 60 ? TOMATO : SPLAT);
// Rotten Tomatoes scores are fetched only for posters that scroll into view, in small batches.
const RATE = { pending: new Set(), els: new Map(), cache: {}, timer: null };
const rateObserver = 'IntersectionObserver' in window ? new IntersectionObserver((entries) => {
  for (const e of entries) if (e.isIntersecting) { rateObserver.unobserve(e.target); wantScore(e.target); }
}, { rootMargin: '250px' }) : null;
// Which ratings to show: the person's own choice (Preferences), or else what the admin set for everyone.
const RATINGS = [['tmdb', 'TMDB'], ['rt', 'Rotten Tomatoes critics'], ['rt_audience', 'Rotten Tomatoes audience'], ['imdb', 'IMDb'], ['metacritic', 'Metacritic']];
const shows = (k) => ((ME && ME.ratings) || CFG.ratings || RATINGS.map((r) => r[0])).includes(k);
function fillScore(el, sc) {
  if (!sc || el.querySelector('.rt')) return;
  if (sc.rt && shows('rt')) el.append(h('span', { class: 'rt', title: 'Rotten Tomatoes critics' }, tomato(sc.rt), sc.rt));
  if (sc.rt_audience && shows('rt_audience')) el.append(h('span', { class: 'rt', title: 'Rotten Tomatoes audience' }, popcorn(sc.rt_audience), sc.rt_audience));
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
  const wantRt = CFG.rt && (shows('rt') || shows('rt_audience'));
  if (!shows('tmdb') && !wantRt) return null;
  const el = h('span', { class: 'rate ' + cls, 'data-rate': `${it.type}:${it.id}` }, shows('tmdb') ? h('span', { class: 'st', title: 'TMDB rating' }, pic(STAR), it.vote.toFixed(1)) : null);
  if (wantRt && rateObserver) rateObserver.observe(el);
  return el;
}

// ------------------------------------------------------------------ cards
async function rate(it, value, source = 'thumb', more = {}) { await api('/api/rate', { type: it.type, id: it.id, value, source, ...more }); }

const TODAY = (() => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; })();   // local date, not UTC
const unreleased = (it) => !!it.date && it.date > TODAY;
// How far the person is into titles they started in Remux ({"movie:603": {percent, position, duration, season, episode}}).
// Read once a minute at most and shared by every poster and the title page; posters get their bar after they are drawn.
const PROG = { items: null, at: 0, wait: null, cards: [], timer: null };
function progressMap() {
  if (PROG.items && Date.now() - PROG.at < 60000) return Promise.resolve(PROG.items);
  if (!PROG.wait) PROG.wait = api('/api/progress').then((r) => { PROG.items = r.items || {}; PROG.at = Date.now(); return PROG.items; })
    .catch(() => PROG.items || {}).finally(() => { PROG.wait = null; });
  return PROG.wait;
}
function wantProgress(art, k) {
  PROG.cards.push([art, k]);
  clearTimeout(PROG.timer); PROG.timer = setTimeout(async () => {
    const cards = PROG.cards.splice(0);
    if (!ME) return;
    const map = await progressMap();
    for (const [a, key] of cards) {
      const p = map[key];
      if (p && p.percent > 0 && !a.querySelector('.prog')) a.append(h('span', { class: 'prog thin' }, h('i', { style: `width:${Math.max(3, Math.min(100, p.percent))}%` })));
    }
  }, 50);
}
// Progress worth resuming from (15 seconds in, not as good as finished), and how to say where.
const resumeOf = (t, map) => { const p = (map || {})[`${t.type}:${t.id}`]; return p && p.position >= 15 && p.percent < 97 ? p : null; };
const resumeAt = (p) => (p.season != null && p.episode != null ? `S${p.season} E${p.episode} at ` : '') + clock(p.position);
function card(it, opts = {}) {
  const el = h('article', { class: 'card' });
  el._it = it; el._opts = opts;                 // read by the hover preview
  if (opts.onclick) el.dataset.plain = '1';     // a poster with a job of its own (rating): no preview, title stays
  if (unreleased(it)) opts = { ...opts, badge: 'Coming ' + new Date(it.date + 'T00:00').toLocaleDateString(undefined, { day: 'numeric', month: 'short' }), badgeCls: 'b-soon', quick: false };
  const putBack = (parent, next) => () => { (next && next.parentNode === parent) ? parent.insertBefore(el, next) : parent.append(el); };
  const quick = opts.quick === false ? null : h('div', { class: 'quick' },
    h('button', { class: opts.wanted ? 'on' : '', title: 'Watchlist', 'aria-label': 'Add to or remove from your watchlist', onclick: async (e) => {
      e.stopPropagation(); const b = e.currentTarget; const now = !b.classList.contains('on');
      if (!now && opts.locked) return toast('This is on your Remux watchlist. Remove it there.');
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
  if (!opts.progress && it.id && (it.type === 'movie' || it.type === 'tv')) wantProgress(el.querySelector('.art'), `${it.type}:${it.id}`);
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
  ['#/watchlist', 'Watchlist', 'watchlist', 'M6 3h12v18l-6-4-6 4z'],
  ['#/group', 'Group watch', 'group', 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2.5 20a6.5 6.5 0 0 1 13 0M16 4.3a3.5 3.5 0 0 1 0 6.4M18 14a6.5 6.5 0 0 1 3.5 6'],
  ['#/taste', 'My taste', 'taste', 'M12 21s-7-4.6-9.3-9A5.4 5.4 0 0 1 12 6.3 5.4 5.4 0 0 1 21.3 12C19 16.4 12 21 12 21z']];
// The bottom bar has room for five: Watchlist moves under "Me" there.
const TABBAR = [...NAV.slice(0, 4), ['#/profile', 'Me', 'me', 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0']];
// Everything personal lives in the profile menu (the avatar), so the top bar never runs out of room.
const MENU = [['#/profile', 'Profile'], ['#/taste', 'My taste'], ['#/group', 'Group watch'], ['#/history', 'History'], ['#/preferences', 'Preferences'], ['#/import', 'Imported titles'], ['#/tvs', 'TVs'], ['#/remote', 'Remote']];
// Which top-level section a page belongs to. Title, person and search pages belong to none, everywhere.
function navSection(cur) {
  const p = cur.split('/')[1] || 'home';
  if (['home', 'discover', 'releases', 'catalogs', 'watchlist', 'group', 'taste'].includes(p)) return p;
  if (p === 'franchise') return 'catalogs';
  if (['profile', 'history', 'preferences', 'import', 'admin', 'tvs', 'remote'].includes(p)) return 'me';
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
  // The search box is an icon everywhere; pressing it opens the box, and it folds away again when left empty.
  search.addEventListener('blur', () => { if (!search.value.trim()) head.classList.remove('searching'); });
  const searchBtn = h('button', { class: 'ghost iconbtn searchbtn', 'aria-label': 'Search', title: 'Search', onclick: () => { head.classList.add('searching'); search.focus(); } }, icon(IC.search));
  const nav = h('nav', { 'aria-label': 'Main' });
  const back = h('button', { class: 'back ghost iconbtn', 'aria-label': 'Back', title: 'Back', onclick: () => (history.length > 1 ? history.back() : go('#/home')) }, icon('M15 5l-7 7 7 7'));
  const menu = h('div', { class: 'menu', role: 'menu', hidden: true });
  const setMenu = (open) => { const was = !menu.hidden; menu.hidden = !open; user.setAttribute('aria-expanded', String(open)); if (open) { if (!was) popIn(menu); menu.querySelector('a')?.focus(); } };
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
// ------------------------------------------------------------------ motion
// Every change of page moves: the new page's first paint (its skeleton) moves in at once, never waiting for its data,
// while the old one, kept as a picture out of the way for a moment (a "ghost"), moves off. Which movement depends on
// where the two pages are: pages side by side in the main bar ("slide": the new one comes in from the side it lives on),
// going deeper (a title, a person, a party: "push", from the right; Back reverses it), pages of the profile menu that
// lie over the app ("layer": rises over the page beneath, which settles back a little; leaving it reverses that),
// and a poster opening its title page ("expand": the poster grows into the picture at the top of the page).
// All numbers live in MOTION_SETS. Three complete sets can be compared on a device:
//   localStorage.swiftrecs_motion_preset = 'a' | 'b' | 'c'   (then reload; 'a' is the default)
// The device's own "less motion" setting is not followed (on Windows it is often off without anyone having chosen it):
// animations are on unless the person switches them off under Preferences, which is kept on this device as
//   localStorage.swiftrecs_motion = 'off'
// Off keeps only short cross-fades and stops the style sheet's transitions.
// Animated with the Web Animations API (transform and opacity only, except the expanding poster, a single fixed box).
// The View Transitions API is not used: it wants the page swapped inside a callback it calls later, while every page
// here is drawn synchronously by shell(), and it blocks the page for the whole transition.
const SPRING = 'linear(0, .156 4.6%, .5 13.8%, .742 22.4%, .865 30.2%, .936 38.8%, .973 48.8%, .991 61.6%, 1)';
const MOTION_SETS = {
  // A: a short slide with a little parallax on the page leaving. Soft ease-out, nothing to wait for.
  a: { slide: 32, push: 44, outPart: 0.35, dur: 300, outDur: 170, ease: 'cubic-bezier(.32,.72,0,1)', long: 460, rise: 26, sink: 0.975, pop: 170, expand: 330 },
  // B: a longer push (about an eighth of the window) with the old page moving at a third of the speed, spring-like.
  b: { slide: 0.08, push: 0.12, outPart: 0.33, dur: 340, outDur: 200, ease: SPRING, long: 520, rise: 40, sink: 0.97, pop: 190, expand: 360 },
  // C: depth: pages come forward and step back rather than sideways.
  c: { slide: 16, push: 20, outPart: 0.5, dur: 260, outDur: 160, ease: 'cubic-bezier(.2,.75,.25,1)', long: 400, rise: 16, sink: 0.985, pop: 160, expand: 300, depth: 0.985 },
};
const MOTION = (() => {
  let set = 'a', off = false;
  try { set = localStorage.getItem('swiftrecs_motion_preset') || 'a'; off = localStorage.getItem('swiftrecs_motion') === 'off'; } catch {}
  const m = { ...(MOTION_SETS[set] || MOTION_SETS.a) };
  if (!CSS.supports('transition-timing-function', 'linear(0, 1)')) m.ease = m.ease === SPRING ? 'cubic-bezier(.16,.84,.24,1)' : m.ease;
  m.calm = off;     // cross-fades only
  const root = document.documentElement;
  root.classList.toggle('motion-off', off);
  root.style.setProperty('--m-ease', m.ease); root.style.setProperty('--m-dur', m.dur + 'ms'); root.style.setProperty('--m-pop', m.pop + 'ms');
  return m;
})();
const pxOf = (v) => (v < 1 ? v * innerWidth : v);
// Where a page sits: its section in the main bar (and its place among Home's or Discover's own pages), whether it is
// one of the profile menu's pages, and how deep it is.
const LAYER_PAGES = ['profile', 'preferences', 'import', 'admin', 'history', 'tvs', 'remote'];
function placeOf(hash) {
  const [, page = 'home', a, b] = (hash || '#/home').split('/');
  const nav = NAV.findIndex(([href]) => href === '#/' + page);
  const sub = page === 'home' ? Math.max(0, TABS.findIndex(([k]) => k === (a || 'foryou'))) : page === 'discover' ? (a === 'filter' ? 1 : 0) : 0;
  const deep = ['title', 'person', 'franchise', 'search'].includes(page) || (page === 'group' && a) || (page === 'catalogs' && b) || (page === 'taste' && a);
  const layer = LAYER_PAGES.includes(page) ? LAYER_PAGES.indexOf(page) : -1;
  return { page, nav, sub, deep: !!deep, layer, top: nav >= 0 && !deep };
}
// The movement from one page to another, going forward.
function moveKind(from, to) {
  const a = placeOf(from), b = placeOf(to);
  if (a.layer >= 0 && b.layer >= 0) return { kind: 'slide', dir: b.layer >= a.layer ? 1 : -1 };
  if (b.layer >= 0) return { kind: 'layer', dir: 1 };
  if (a.layer >= 0) return { kind: 'layer', dir: -1 };
  if (a.top && b.top) return { kind: 'slide', dir: (b.nav * 10 + b.sub) >= (a.nav * 10 + a.sub) ? 1 : -1 };
  if (b.deep && !a.deep) return { kind: 'push', dir: 1 };
  if (a.deep && !b.deep) return { kind: 'push', dir: -1 };
  return { kind: 'push', dir: 1 };
}
// Back or forward through the browser's history plays the movement backwards. A small list of the pages seen in this
// visit tells which it is.
const TRAIL = { list: [], at: -1, last: null, ghost: null, anims: [], expand: null };
function trailStep(hash) {
  const t = TRAIL;
  if (t.list[t.at] === hash) return 0;
  if (t.at > 0 && t.list[t.at - 1] === hash) { t.at--; return -1; }
  if (t.list[t.at + 1] === hash) { t.at++; return 1; }
  t.list = t.list.slice(0, t.at + 1); t.list.push(hash); if (t.list.length > 60) t.list.shift(); t.at = t.list.length - 1; return 1;
}
// Ends any movement still running, at once, so a quick second click never queues behind the first.
function motionStop() {
  TRAIL.anims.forEach((a) => { try { a.cancel(); } catch {} }); TRAIL.anims = [];
  if (TRAIL.ghost) { TRAIL.ghost.remove(); TRAIL.ghost = null; }
}
const mAnim = (el, frames, opts) => { const a = el.animate(frames, { fill: 'backwards', ...opts }); TRAIL.anims.push(a); a.finished.catch(() => {}); return a; };
// The old page, out of the page and fixed where it was, so it can move away while the new one is already in place.
// Players inside it are taken out first (moving them would restart them), and ids, so nothing finds it by mistake.
function ghostOf(old) {
  const r = old.getBoundingClientRect();
  old.querySelectorAll('iframe, video').forEach((n) => n.remove());
  old.querySelectorAll('[id]').forEach((n) => n.removeAttribute('id'));
  Object.assign(old.style, { position: 'absolute', left: r.left + 'px', top: r.top + 'px', width: r.width + 'px', margin: '0', boxSizing: 'border-box' });
  const g = h('div', { class: 'pageghost', 'aria-hidden': 'true' }); g.inert = true;
  g.append(old); document.body.append(g);
  return g;
}
// Called by shell() with the old page (still in place) and the new one (not yet in place); returns a function to run
// once the new page is in.
function pageMove(old, cur) {
  const prev = TRAIL.last; TRAIL.last = cur;
  // Typing in the search box redraws the results in place (the address is replaced, not added to): no movement.
  if (prev && prev.startsWith('#/search/') && cur.startsWith('#/search/')) { if (TRAIL.at >= 0) TRAIL.list[TRAIL.at] = cur; return null; }
  const step = trailStep(cur);
  if (prev === cur || step === 0) return null;      // the same page drawn again: no movement, and one running goes on
  motionStop();
  if (!old || !prev || CINE.exit || document.hidden) return null;
  let { kind, dir } = step < 0 ? moveKind(cur, prev) : moveKind(prev, cur);
  if (step < 0) dir = -dir;
  const ex = TRAIL.expand; TRAIL.expand = null;
  const expand = step > 0 && ex && Date.now() - ex.at < 900 && cur === ex.hash ? ex : null;
  const ghost = ghostOf(old), M = MOTION;
  return (main) => {
    TRAIL.ghost = ghost;
    const out = ghost.firstChild, ease = M.ease; let dur = M.dur;
    // A page lying over another needs a ground of its own, or the one beneath shows through it.
    const sheet = (el) => { el.style.background = getComputedStyle(document.body).backgroundColor; el.style.minHeight = '100vh'; };
    const done = () => { if (TRAIL.ghost === ghost) { ghost.remove(); TRAIL.ghost = null; } };
    if (M.calm) {                 // less motion: a short cross-fade, nothing moves
      mAnim(main, [{ opacity: 0 }, { opacity: 1 }], { duration: 160, easing: 'ease-out' });
      mAnim(out, [{ opacity: 1 }, { opacity: 0 }], { duration: 120, easing: 'ease-out', fill: 'forwards' }).finished.then(done, done);
      return;
    }
    if (expand) { expandPoster(expand, main); kind = 'expand'; }
    let inF, outF, outDur = M.outDur;
    if (kind === 'expand') {                        // the poster is the movement; the page under it only rises a touch
      inF = [{ transform: 'translateY(12px)', opacity: 0 }, { opacity: 1, offset: 0.5 }, { transform: 'none', opacity: 1 }];
      outF = [{ transform: 'none', opacity: 1 }, { transform: `scale(${M.sink})`, opacity: 0 }];
    } else if (kind === 'layer' && dir > 0) {            // a page laid over this one: it rises, the page beneath settles back
      const up = Math.round(innerHeight * 0.3);
      sheet(main);
      inF = [{ transform: `translateY(${up}px)`, opacity: 0 }, { opacity: 1, offset: 0.3 }, { transform: 'none', opacity: 1 }];
      outF = [{ transform: 'none', opacity: 1 }, { transform: `scale(${M.sink})`, opacity: 0.45 }];
      dur = outDur = M.long;
    } else if (kind === 'layer') {                  // the layer goes back down, the page beneath comes forward again
      const down = Math.round(innerHeight * 0.3);
      sheet(out);
      inF = [{ transform: `scale(${M.sink})`, opacity: 0.45 }, { transform: 'none', opacity: 1 }];
      outF = [{ transform: 'none', opacity: 1 }, { opacity: 1, offset: 0.55 }, { transform: `translateY(${down}px)`, opacity: 0 }];
      dur = outDur = M.long;
    } else if (M.depth) {                           // set C: forward and back in depth
      const s = dir > 0 ? M.depth : 2 - M.depth;
      inF = [{ transform: `translateX(${dir * pxOf(kind === 'push' ? M.push : M.slide)}px) scale(${s})`, opacity: 0 }, { opacity: 1, offset: 0.4 }, { transform: 'none', opacity: 1 }];
      outF = [{ transform: 'none', opacity: 1 }, { transform: `scale(${2 - s})`, opacity: 0 }];
    } else {                                        // sideways: the new page from its side, the old one a little the other way
      // Both pages travel the whole width together, like one strip pulled across: nothing fades, nothing goes dark.
      const d = innerWidth;
      inF = [{ transform: `translateX(${dir * d}px)` }, { transform: 'none' }];
      outF = [{ transform: 'none' }, { transform: `translateX(${-dir * d}px)` }];
      dur = outDur = M.long;
    }
    const over = kind === 'layer' && dir > 0;       // a layer is drawn over the page it covers, not under it
    if (over) { ghost.style.zIndex = '0'; main.style.position = 'relative'; main.style.zIndex = '1'; }
    const root = document.documentElement; root.style.overflowX = 'clip';      // a page on its way in is wider than the window
    const settle = () => { root.style.removeProperty('overflow-x'); main.style.removeProperty('background'); main.style.removeProperty('min-height');
      if (over) { main.style.removeProperty('position'); main.style.removeProperty('z-index'); } };
    mAnim(main, inF, { duration: dur, easing: ease }).finished.then(settle, settle);
    mAnim(out, outF, { duration: outDur, easing: ease, fill: 'forwards' }).finished.then(done, done);
  };
}
// A poster pressed to open its title: remembered for a moment, so the title page can grow out of it.
document.addEventListener('click', (e) => {
  const art = e.target.closest && e.target.closest('.card .art'); const el = art && art.parentNode;
  if (!el || !el._it || el.dataset.plain || e.target.closest('button')) return;
  const it = el._it, r = art.getBoundingClientRect(), img = art.querySelector(':scope > img');
  const open = el.classList.contains('wide') && it.backdrop;     // an open preview already shows the wide picture
  TRAIL.expand = { at: Date.now(), hash: `#/title/${it.type}/${it.id}`, rect: r, poster: open ? IMG + 'w780' + it.backdrop : img ? img.currentSrc || img.src : '', wide: it.backdrop ? IMG + 'w1280' + it.backdrop : '',
    radius: getComputedStyle(art).borderTopLeftRadius };
}, true);
// The poster grows from where it was to where the picture at the top of the title page will be, turning into that
// picture on the way (on a phone the page shows the poster itself there). It moves at once, towards the place the
// picture usually takes; when the page has drawn its picture, it finishes on the real place and melts into it.
function expandPoster(ex, main) {
  const r = ex.rect, phone = innerWidth <= 760, M = MOTION;
  const guess = { left: 0, top: 0, width: innerWidth, height: phone ? Math.min(innerWidth * 1.5, innerHeight * 0.72) : Math.min(innerHeight, innerWidth * 0.5625) };
  const big = !phone && ex.wide ? h('i', { style: `background-image:url(${ex.wide})` }) : null;
  const box = h('div', { class: 'expandclone', 'aria-hidden': 'true' }, h('i', { style: ex.poster ? `background-image:url(${ex.poster})` : '' }), big);
  document.body.append(box);
  const at = (b, rad) => ({ left: b.left + 'px', top: b.top + 'px', width: b.width + 'px', height: b.height + 'px', borderRadius: rad });
  const first = box.animate([at(r, ex.radius), at(guess, '0px')], { duration: M.expand, easing: M.ease, fill: 'forwards' });
  if (big) big.animate([{ opacity: 0 }, { opacity: 1 }], { duration: M.expand * 0.6, delay: M.expand * 0.15, easing: 'ease-out', fill: 'both' });
  let gone = false;
  const melt = () => { if (gone) return; gone = true; obs.disconnect(); clearTimeout(late);
    box.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 180, easing: 'ease-out', fill: 'forwards' }).finished.then(() => box.remove(), () => box.remove()); };
  const land = () => {
    const hero = main.querySelector('.titlehero'); if (!hero || gone) return;
    obs.disconnect();
    const hb = hero.getBoundingClientRect(), mt = getComputedStyle(main).transform, dy = mt && mt !== 'none' ? new DOMMatrix(mt).m42 : 0;
    const b = { left: hb.left, top: hb.top - dy, width: hb.width, height: hb.height }, now = getComputedStyle(box);   // where it is once the page has settled
    const from = { left: now.left, top: now.top, width: now.width, height: now.height, borderRadius: now.borderRadius };
    first.cancel();
    box.animate([from, at(b, '0px')], { duration: 160, easing: M.ease, fill: 'forwards' }).finished.then(melt, melt);
  };
  const obs = new MutationObserver(land); obs.observe(main, { childList: true, subtree: true });
  first.finished.then(() => { if (main.querySelector('.titlehero')) land(); }, () => {});
  const late = setTimeout(melt, 1600);                          // the page never drew its picture (an error, a slow server)
  if (!main.isConnected) melt();
  TRAIL.anims.push({ cancel: melt });
}
// Things that open on a page (a menu, a dialog, a section folding open) grow out of where they are anchored.
function popIn(el, origin = 'top right') {
  if (!el || MOTION.calm) return;
  el.style.transformOrigin = origin;
  el.animate([{ transform: 'scale(.96) translateY(-4px)', opacity: 0 }, { transform: 'none', opacity: 1 }], { duration: MOTION.pop, easing: MOTION.ease });
}
function unfold(el) {
  if (!el || el.hidden || MOTION.calm) return;
  const hgt = el.getBoundingClientRect().height; if (!hgt) return;
  const was = el.style.overflow; el.style.overflow = 'hidden';
  const back = () => { el.style.overflow = was; };
  el.animate([{ height: '0px', opacity: 0 }, { height: hgt + 'px', opacity: 1 }], { duration: Math.min(320, 160 + hgt / 4), easing: MOTION.ease }).finished.then(back, back);
}
// Inside a page: one panel giving way to another (tabs), moving in from the side its tab is on.
function panelIn(el, dir) {
  if (!el || MOTION.calm || document.hidden) return;
  el.animate([{ transform: `translateX(${dir * 24}px)`, opacity: 0 }, { opacity: 1, offset: 0.35 }, { transform: 'none', opacity: 1 }], { duration: MOTION.dur, easing: MOTION.ease });
}
// The mark under the current page's link in the top bar is one piece that slides from link to link, so the bar shows
// the same movement as the page below it.
const navPillBox = (a) => (a && a.offsetWidth ? { x: a.offsetLeft, y: a.offsetTop, w: a.offsetWidth, h: a.offsetHeight } : null);
const navPillOn = () => HEAD.nav.querySelector(':scope > a.on');
const navPillSet = (pill, b) => Object.assign(pill.style, { transform: `translate(${b.x}px, ${b.y}px)`, width: b.w + 'px', height: b.h + 'px' });
function navPillAt() { return HEAD.pill && HEAD.pill.isConnected ? navPillBox(navPillOn()) : null; }
function navPillTo(from) {
  const pill = HEAD.pill || (HEAD.pill = h('i', { class: 'navpill', 'aria-hidden': 'true' }));
  HEAD.nav.prepend(pill);
  const to = navPillBox(navPillOn());
  pill.hidden = !to; if (!to) return;
  navPillSet(pill, to);
  if (MOTION.calm || document.hidden) return;
  const f = (b) => ({ transform: `translate(${b.x}px, ${b.y}px)`, width: b.w + 'px', height: b.h + 'px' });
  if (from) pill.animate([f(from), f(to)], { duration: MOTION.long, easing: MOTION.ease });
  else pill.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200, easing: 'ease-out' });
}
addEventListener('resize', () => { if (HEAD && HEAD.pill && !HEAD.pill.hidden) { const b = navPillBox(navPillOn()); if (b) navPillSet(HEAD.pill, b); } });
function shell(...content) {
  HEAD = HEAD || buildHeader();
  const cur = location.hash || '#/home';
  const sec = navSection(cur);
  const here = (key) => (key === sec ? { class: 'on', 'aria-current': 'page' } : {});
  // On Home, the Minimal look on a wide screen shows Home's own pages inside the same bar, right after "Home", so
  // there is one bar and not two (style.css shows .subnav there and hides the row of links in the page).
  const homeTab = sec === 'home' ? (cur.split('/')[2] || 'foryou') : null;
  const pillFrom = navPillAt();
  put(HEAD.nav, NAV.map(([href, label, key]) => [h('a', { href, ...here(key) }, label),
    key === 'home' && homeTab ? h('span', { class: 'subnav' }, TABS.map(([k, l]) => h('a', { href: '#/home/' + k, class: k === homeTab ? 'sub on' : 'sub', 'aria-current': k === homeTab ? 'page' : null }, l))) : null]));
  HEAD.head.classList.toggle('athome', !!homeTab);
  navPillTo(pillFrom);
  put(HEAD.tabbar, TABBAR.map(([href, label, key, d]) => h('a', { href, ...here(key === 'me' && ['watchlist', 'group', 'taste'].includes(sec) ? sec : key) }, h('i', { class: 'tabicon', style: `--m:url(/static/tabs/${key}.png)`, 'aria-hidden': 'true' }), h('span', {}, label))));
  HEAD.user.classList.toggle('on', sec === 'me');   // My taste has its own place in the top bar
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
  const inApp = HEAD.head.parentNode === $app;
  const moved = pageMove(inApp ? $app.querySelector(':scope > main') : null, cur);   // takes the old page out as a ghost
  if (inApp) { while (HEAD.head.nextSibling) HEAD.head.nextSibling.remove(); $app.append(main, HEAD.tabbar); }
  else $app.replaceChildren(HEAD.head, main, HEAD.tabbar);
  window.scrollTo(0, 0);
  if (moved) moved(main);
  else if (!inApp && !MOTION.calm) main.animate([{ transform: 'translateY(14px)', opacity: 0 }, { opacity: 1, offset: 0.4 }, { transform: 'none', opacity: 1 }], { duration: MOTION.dur, easing: MOTION.ease });   // into the app
  npPaint();   // the now-playing bar shows on every page except the remote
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
  npStop();
  closeModal();
  REL.langs = null;      // the next person gets their own release languages
  PROG.items = null; PROG.at = 0; PROG.cards = [];      // and their own watch progress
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
  // "Rebuild list": shown once something that shapes the picks has changed while this list was on screen.
  const rebuild = h('button', { class: 'primary rebuild', hidden: true, title: 'Your ratings or preferences changed since this list was built',
    onclick: (e) => { e.currentTarget.disabled = true; viewHome('foryou', true); } }, 'Rebuild list');
  if (HOME_REFRESH && tab === 'foryou') { refresh = true; HOME_REFRESH = false; }
  onStale = null;
  shell(h('div', { class: 'tabs' }, TABS.map(([k, label]) => h('a', { href: '#/home/' + k, class: k === tab ? 'on' : '', 'aria-current': k === tab ? 'page' : null }, label)),
    tab === 'foryou' ? rebuild : null), body);
  try {
    if (tab === 'foryou') {
      const { rows } = await api('/api/recs' + (refresh ? '?refresh=1' : ''));
      if (!body.isConnected) return;   // another page (or a newer copy of this one) took over while it loaded
      STALE = false;   // the server rebuilds by itself when taste changed, so a list just fetched is current
      onStale = () => { if (rebuild.isConnected) rebuild.hidden = false; };
      if (!rows.length) return body.replaceChildren(empty('No picks yet', 'Open My taste and rate a few titles.'));
      // The banner: the best few film and series picks, taking turns.
      const tops = ['top-movies', 'top-tv'].map((id) => ((rows.find((r) => r.id === id) || {}).items || []).filter((i) => i.backdrop).slice(0, 4));
      let heroes = tops[0].flatMap((m, i) => [m, tops[1][i]]).concat(tops[1].slice(tops[0].length)).filter(Boolean);
      if (!heroes.length) heroes = [rows[0].items.find((i) => i.backdrop) || rows[0].items[0]];
      body.replaceChildren(heroBanner(heroes),
        ...rows.map((r) => rowEl(r, r.id === 'rewatch' ? (it) => ({ quick: false, note: it.why })
          : (it) => (it.stretch ? { badge: 'Stretch pick', note: 'Outside your usual, feels like your favourites' } : {}))));
      // Continue watching always comes first, read live from Remux.
      api('/api/continue').then(({ items }) => {
        if (!items.length || !body.isConnected) return;
        body.querySelector('.hero').after(rowEl({ id: 'continue', title: 'Continue watching', items },
          (it) => ({ quick: false, note: it.note, progress: it.progress })));
      }).catch(() => {});
      api('/api/watchlist').then(({ items }) => {
        if (!items.length || !body.isConnected) return;
        (body.querySelector('[data-row="continue"]') || body.querySelector('.hero')).after(
          rowEl({ id: 'watchlist', title: 'Your watchlist', subtitle: 'Saved for later', items: items.slice(0, 30) }, (it) => ({ wanted: true, locked: it.from === 'Remux' })));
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
  const fresh = $modal.hidden;
  put($modal, node); $modal.hidden = false;
  if (fresh && !MOTION.calm) { popIn(node, 'center'); $modal.animate([{ opacity: 0 }, { opacity: 1 }], { duration: MOTION.pop, easing: 'ease-out' }); }   // the dialog grows in over a dimming page
  MODAL_CLOSE = () => { if (onClose) onClose(); if (prev && prev.isConnected && prev.focus) prev.focus(); };
}
function closeModal() {
  $modal.hidden = true; $modal.replaceChildren();
  const cb = MODAL_CLOSE; MODAL_CLOSE = null; if (cb) cb();
}
// The glow under a big picture: the lower part of whatever is showing there (the trailer, or the still picture),
// drawn very small and blurred very wide, laid over the picture's lower edge and on down the page. The picture's own
// colours run out into the page, so there is no line where it ends. `source()` gives the picture or video to copy.
// Long text (a description, a biography, a review) shows its first lines; a press shows the rest, another folds it.
function fold(p, lines = 2) {
  p.classList.add('fold', 'clamp'); p.style.setProperty('--lines', lines);
  p.setAttribute('role', 'button'); p.tabIndex = 0; p.setAttribute('aria-expanded', 'false'); p.title = 'Show all';
  const flip = () => { const open = !p.classList.toggle('clamp'); p.setAttribute('aria-expanded', String(open)); p.title = open ? 'Show less' : 'Show all'; };
  p.addEventListener('click', (e) => { if (!String(getSelection())) { e.stopPropagation(); flip(); } });
  p.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); flip(); } });
  return p;
}
function heroGlow() {
  // Watches the trailer playing in a big picture for the black band many trailers carry under the film, and tells the
  // page how tall it is (--lift), so the picture's fade into the page ends where the film does and no edge shows.
  const c = h('span', { class: 'heroglow', hidden: true });
  const probe = document.createElement('canvas'), px = probe.getContext('2d', { willReadFrequently: true });
  probe.width = 8; probe.height = 100;
  let seen = false, last = null, bar = 0.16, cap = 0.16, n = 0;
  // The same for the band above the film: the picture is moved up by it, so the film starts at the top of the page.
  const bandTop = (d) => {
    for (let y = 0; y <= 15; y++) for (let i = y * 32; i < y * 32 + 32; i += 4) if (d[i] > 22 || d[i + 1] > 22 || d[i + 2] > 22) return y / 100;
    return 0.16;
  };
  // The band's share of the height (0 to 0.16): the smallest seen, since a dark scene can look like a taller band, never a shorter one.
  const band = (s) => {
    try {
      px.drawImage(s, 0, 0, 8, 100);
      const d = px.getImageData(0, 0, 8, 100).data;
      cap = Math.min(cap, bandTop(d));
      for (let y = 99; y >= 84; y--) for (let i = y * 32; i < y * 32 + 32; i += 4) if (d[i] > 22 || d[i + 1] > 22 || d[i + 2] > 22) return (99 - y) / 100;
    } catch { return 0; }
    return 0.16;
  };
  const tick = () => {
    if (c.isConnected) seen = true; else if (seen) return clearInterval(timer); else return;
    if (document.hidden) return;
    const box = c.parentNode, s = box.querySelector('video.bgvid');
    if (s !== last) { last = s; bar = cap = 0.16; n = 0; }
    if (s && s.videoWidth && s.readyState >= 2 && (bar >= 0.16 || n++ % 8 === 0)) bar = Math.min(bar, band(s));
    const r = (s ? s.parentNode : box).getBoundingClientRect(), shown = s && s.videoWidth ? Math.max(r.height, r.width * s.videoHeight / s.videoWidth) : 0;
    // The video covers its box from the middle, so some of the band may already be out of sight.
    const cut = (shown - r.height) / 2, found = s && bar < 0.16 && cap < 0.16 && s.classList.contains('on');   // the still keeps its full height until the trailer shows
    const rise = found ? Math.max(0, Math.round(cap * shown - cut)) : 0;
    const lift = found ? Math.max(0, Math.round(bar * shown - cut)) + rise : 0;
    box.style.setProperty('--lift', lift + 'px'); box.style.setProperty('--rise', rise + 'px');
  };
  const timer = setInterval(tick, 110);
  return c;
}
const glowImg = (path) => { const i = new Image(); if (path) i.src = IMG + 'w300' + path; return i; };
// The banner at the top of Home: a few picks that take turns, fading into each other. Resting the mouse on it holds
// the current one and plays its trailer silently behind it.
function heroBanner(items) {
  const slides = items.map((it) => h('div', { class: 'slide', style: (it.backdrop ? `--wide:url(${IMG}w1280${it.backdrop});` : '') + (it.poster ? `--poster:url(${IMG}w780${it.poster})` : '') }));
  const wrap = h('div', { class: 'bgwrap' }), inner = h('div', { class: 'heroin' }), dots = h('div', { class: 'herodots' });
  const stills = items.map((it) => glowImg(it.backdrop));
  const el = h('section', { class: 'hero' }, h('div', { class: 'heroslides' }, slides), wrap,
    heroGlow(), inner, items.length > 1 ? dots : null);
  const extra = {};
  const more = (it) => extra[it.type + it.id] || (extra[it.type + it.id] = api(`/api/title/${it.type}/${it.id}/trailer`).catch(() => ({})));
  let at = -1, timer = null, vid = null, held = false, wait = null;
  const stopVid = () => { clearTimeout(wait); if (vid) vid.stop(); vid = null; };
  const startVid = () => { clearTimeout(wait); const it = items[at];
    wait = setTimeout(() => more(it).then((r) => { if (held && items[at] === it && !vid) vid = bgTrailer(wrap, r.youtube); }), 1200); };
  const show = (i) => {
    stopVid(); at = (i + items.length) % items.length;
    const it = items[at];
    slides.forEach((s, n) => s.classList.toggle('on', n === at));
    [...dots.children].forEach((d, n) => { d.classList.toggle('on', n === at); d.setAttribute('aria-current', n === at ? 'true' : 'false'); });
    const title = h('h1', {}, it.title);
    more(it).then((r) => { if (r.logo) { title.className = 'logoh'; put(title, h('img', { src: IMG + 'w500' + r.logo, alt: it.title })); } });
    const bWant = h('button', { class: 'round', title: 'Add to watchlist', 'aria-label': 'Add to watchlist', onclick: async () => {
      const on = !bWant.classList.contains('on'); await rate(it, on ? 'want' : 'unwant'); bWant.classList.toggle('on', on);
      toast(on ? `"${it.title}" added to your watchlist` : `"${it.title}" removed from your watchlist`); } }, icon(IC.bookmark));
    const bSeen = h('button', { class: 'round', title: 'I have already watched this', 'aria-label': 'Mark as watched', onclick: async () => {
      const on = !bSeen.classList.contains('on'); await rate(it, on ? 'seen' : 'unseen'); bSeen.classList.toggle('on', on);
      toast(on ? `"${it.title}" marked as watched` : `"${it.title}" marked as not watched`); } }, icon(IC.check));
    const text = it.overview || '';
    inner.classList.remove('in');
    put(inner, h('span', { class: 'kicker' }, it.type === 'tv' ? 'Top series pick for you' : 'Top film pick for you'), title,
      h('div', { class: 'facts' }, [it.type === 'tv' ? 'Series' : 'Movie', it.year].filter(Boolean).map((f) => h('span', {}, String(f))), rateEl(it, 'inline')),
      text ? fold(h('p', {}, text)) : null,
      h('div', { class: 'actions' }, h('button', { class: 'primary', onclick: () => go(`#/title/${it.type}/${it.id}`) }, 'View details'), bWant, bSeen),
      it.why ? h('span', { class: 'why' }, it.why) : null);
    void inner.offsetWidth; inner.classList.add('in');
    const next = items[(at + 1) % items.length];
    if (next.backdrop) new Image().src = IMG + 'w1280' + next.backdrop;
    if (held) startVid();
  };
  const still = MOTION.calm;
  const run = () => { clearInterval(timer); if (items.length < 2 || still) return;
    timer = setInterval(() => { if (!el.isConnected) return clearInterval(timer); if (!held && !document.hidden) show(at + 1); }, 8000); };
  put(dots, items.map((it, n) => h('button', { 'aria-label': `Show ${it.title}`, onclick: () => { show(n); run(); } })));
  // The trailer plays only while the page is scrolled to the very top, and stops as soon as it is scrolled down.
  // While it plays the banner stays on that pick. "View details" is still the way to the full player.
  const atTop = () => scrollY <= 4;
  let placed = false;   // the banner is made before it is put on the page: only once it has been there can it be gone
  const onScroll = () => {
    if (el.isConnected) placed = true; else if (placed) return removeEventListener('scroll', onScroll); else return;
    const top = atTop(); if (top === held) return; held = top; if (top) startVid(); else stopVid(); };
  addEventListener('scroll', onScroll, { passive: true });
  show(0); run();
  // Once the page has been drawn (and any page movement is over), take the first reading.
  setTimeout(() => { if (!el.isConnected) return; placed = true; held = atTop(); if (held) startVid(); }, 600);
  return el;
}
// Rows of posters: two arrows in the row's heading scroll it a screenful. They are added to every row by themselves.
function rowArrows(head, strip) {
  const step = (d) => () => strip.scrollBy({ left: d * Math.max(240, strip.clientWidth * 0.85), behavior: 'smooth' });
  const back = h('button', { class: 'ghost', 'aria-label': 'Scroll back', onclick: step(-1) }, icon(IC.left));
  const on = h('button', { class: 'ghost', 'aria-label': 'Scroll on', onclick: step(1) }, icon(IC.right));
  const nav = h('div', { class: 'rownav' }, back, on);
  const upd = () => { const max = strip.scrollWidth - strip.clientWidth; nav.hidden = max < 8; back.disabled = strip.scrollLeft < 4; on.disabled = strip.scrollLeft > max - 4; };
  strip.addEventListener('scroll', upd, { passive: true });
  new ResizeObserver(upd).observe(strip); new MutationObserver(upd).observe(strip, { childList: true });
  head.append(nav); upd();
}
(() => {
  let queued = false;
  const wire = () => { queued = false; document.querySelectorAll('.rowhead:not(.wired)').forEach((hd) => { hd.classList.add('wired');
    const s = hd.nextElementSibling; if (s && s.classList.contains('strip')) rowArrows(hd, s); }); };
  new MutationObserver(() => { if (!queued) { queued = true; requestAnimationFrame(wire); } }).observe(document.body, { childList: true, subtree: true });
})();
// Bars of pills that can hold more than fits on a phone (Home's pages, the tabs inside a page): a finger swipes them
// sideways (style.css, .hs), the edge where more is hidden fades out, and the chosen one is brought into view when the
// page changes, by moving the bar only, never the page.
(() => {
  const SEL = '.tabs, .segmented';
  let queued = false;
  const edge = (b) => { const max = b.scrollWidth - b.clientWidth;
    b.classList.toggle('more-l', max > 2 && b.scrollLeft > 2); b.classList.toggle('more-r', max > 2 && b.scrollLeft < max - 2); };
  const show = (b, smooth) => {
    const on = b.querySelector(':scope > .on, :scope > [aria-current="page"], :scope > [aria-selected="true"]');
    if (!on || b.scrollWidth <= b.clientWidth + 2) return;
    const r = on.getBoundingClientRect(), br = b.getBoundingClientRect();
    const left = b.scrollLeft + (r.left - br.left) - (b.clientWidth - r.width) / 2;
    b.scrollTo({ left: Math.max(0, left), behavior: smooth ? 'smooth' : 'instant' });
  };
  const tend = () => { queued = false; document.querySelectorAll(SEL).forEach((b) => {
    if (!b._hs) { b._hs = true; b.classList.add('hs');
      b.addEventListener('scroll', () => edge(b), { passive: true }); new ResizeObserver(() => edge(b)).observe(b);
      b.addEventListener('click', () => setTimeout(() => show(b, true), 0)); show(b, false); }
    edge(b); }); };
  new MutationObserver(() => { if (!queued) { queued = true; requestAnimationFrame(tend); } }).observe(document.body, { childList: true, subtree: true });
})();
// Resting the mouse on a poster in a row grows it, over its neighbours, into the shape of a film frame: the picture,
// then the trailer playing silently, with the title and year on it. The poster's own buttons and rating stay on it.
// YouTube shows its own buttons for the first seconds of any video, and those must never be seen, so a trailer is
// started hidden as early as possible: for the poster under the mouse and the one on either side of it. Moving along
// a row then finds the next trailer already running. Touch screens have their own way in, further down.
(() => {
  // A touch screen has no mouse to rest: there, once the page has stopped scrolling, the first whole poster of the
  // row nearest the middle of the screen opens by itself, silently, and closes when it is scrolled away (see below).
  const touch = !matchMedia('(hover: hover) and (pointer: fine)').matches;
  let heard = false;              // touch: sound only once the sound button was pressed in this visit
  const views = new Map();        // poster -> its hidden frame, with the trailer running in it
  let timer = null, settle = null, idle = null, from = null;
  const drop = (el) => { const w = views.get(el); if (!w) return; views.delete(el); w.dead = true; if (w.vid) w.vid.stop(); w.v.remove(); };
  // A poster still growing or shrinking keeps its frame until it is back to a poster (the next tidy takes it).
  const tidy = (keep) => { for (const el of [...views.keys()]) if ((!keep.includes(el) && !peeks.has(el)) || !el.isConnected) drop(el); };
  // Opening and closing are one movement, run by one number per poster as on the title page (cineEnter): 0 is the
  // poster, 1 the film frame. The frame grows out of the poster's own rectangle to the height of the poster and the
  // shape of a film, by `a` to the left and `b` to the right, and the posters on either side are pushed aside by just
  // as much, with transforms (pushRow), so nothing covers anything and the row's own layout never changes. The frame
  // stays inside the row on screen: a poster at either end grows inwards and pushes the others the other way. The
  // poster fades into the picture as it grows and the title comes in at the end (the stylesheet does both from --pk).
  // Closing, or opening again half way, only changes where the number is heading, so nothing restarts or jumps; two
  // posters can move at once (one closing while the next opens) and their pushes add up. Run regardless of the
  // device's wish for less motion, as the trailers are (bgAllowed).
  const PEEK_TAU = 62;            // ms; about 250 ms to settle, easing out
  const peeks = new Map();        // poster -> { el, art, strip, p, target, raf, last, w0, a, b }
  // Where a poster sits in its row without any push: its slot, which is what the mouse is measured against.
  const rest = (c) => { const r = c.getBoundingClientRect(), t = c._tx || 0; return { left: r.left - t, right: r.right - t, top: r.top, bottom: r.bottom }; };
  const pushRow = (strip) => {
    const kids = [...strip.children], list = [];
    for (const s of peeks.values()) if (s.strip === strip) list.push([s, kids.indexOf(s.el)]);
    kids.forEach((c, i) => {
      let t = 0;
      for (const [s, j] of list) if (j >= 0 && i !== j) t += (i < j ? -s.a : s.b) * s.p;
      if (Math.abs(t - (c._tx || 0)) < 0.01) return;
      c._tx = t; c.style.transform = Math.abs(t) < 0.01 ? '' : `translateX(${t.toFixed(2)}px)`;
    });
  };
  const peekPaint = (s) => {
    const p = s.p, st = s.art.style;
    st.width = (s.w0 + (s.a + s.b) * p).toFixed(2) + 'px';
    st.transform = `translateX(${(-s.a * p).toFixed(2)}px)`;
    st.setProperty('--pk', p.toFixed(4)); st.setProperty('--px', (s.a * p).toFixed(2) + 'px');
    pushRow(s.strip);
  };
  const peekDone = (el, s) => {
    cancelAnimationFrame(s.raf); peeks.delete(el); el.classList.remove('peek', 'wide');
    ['width', 'transform', '--pk', '--px', '--w0', '--w1'].forEach((k) => s.art.style.removeProperty(k));
    pushRow(s.strip);
    if (!el.isConnected) drop(el);
  };
  const peekStep = (el, s) => (t) => {
    s.raf = null;
    const dt = Math.min(64, Math.max(1, t - s.last)); s.last = t;
    const d = s.target - s.p;
    s.p = Math.abs(d) < 0.002 ? s.target : s.p + d * (1 - Math.exp(-dt / PEEK_TAU));
    peekPaint(s);
    if (s.p !== s.target) s.raf = requestAnimationFrame(peekStep(el, s));
    else if (!s.p) peekDone(el, s);
  };
  // `x`: where the mouse is. The frame is placed so that, once it has grown, the mouse is still on it.
  const grow = (el, open, x = null) => {
    let s = peeks.get(el);
    if (!s) {
      const art = el.querySelector('.art'), strip = el.parentNode;
      if (!open || !art || !strip) return;
      const r = rest(el), w0 = r.right - r.left, h = art.getBoundingClientRect().height, box = strip.getBoundingClientRect();
      const g = parseFloat(getComputedStyle(strip).paddingLeft) || 0, lo = box.left + g, hi = box.right - g;
      const ext = Math.max(0, Math.round(h * 16 / 9) - w0), m = 28;
      let a = ext / 2;
      if (x != null) { if (x < r.left - a + m) a = r.left + m - x; else if (x > r.right + (ext - a) - m) a = ext - (x - r.right + m); }
      a = Math.max(0, Math.min(ext, a));
      if (r.left - a < lo) a = Math.max(0, r.left - lo);
      if (r.right + (ext - a) > hi) a = Math.min(ext, ext - Math.max(0, hi - r.right));
      s = { el, art, strip, p: 0, target: 1, raf: null, last: 0, w0, a, b: ext - a };
      peeks.set(el, s);
      art.style.setProperty('--w0', w0 + 'px'); art.style.setProperty('--w1', (w0 + ext) + 'px');
      peekPaint(s); el.classList.add('peek');
    }
    s.target = open ? 1 : 0;
    el.classList.toggle('wide', !!open);
    if (document.hidden) { s.p = s.target; peekPaint(s); if (!s.p) peekDone(el, s); return; }
    if (!s.raf) { s.last = performance.now(); s.raf = requestAnimationFrame(peekStep(el, s)); }
  };
  // Where an open frame will be once everything has settled (its slot, grown by a and b).
  const finalBox = (s) => { const r = rest(s.el); return { left: r.left - s.a, right: r.right + s.b, top: r.top, bottom: r.bottom }; };
  const warm = (el, wait = 0) => {
    const it = el._it, art = el.querySelector('.art');
    if (views.has(el) || !it || !art || el.dataset.plain) return;
    const pic = it.backdrop ? IMG + 'w780' + it.backdrop : '';
    const name = h('b', {}, it.title), wrap = h('div', { class: 'bgwrap' });
    const v = h('div', { class: 'wideview', style: pic ? `background-image:url(${pic})` : '' }, wrap,
      h('div', { class: 'cap' }, name, h('span', {}, [it.year, it.type === 'tv' ? 'Series' : 'Movie'].filter(Boolean).join(' · '))));
    const w = { v, vid: null, dead: false, wait };
    const snd = h('button', { class: 'round snd', onclick: (e) => { e.stopPropagation(); e.preventDefault(); heard = true; setLoud(!LOUD); paintSoundBtn(snd); if (w.vid) w.vid.sound(LOUD && from === el); } });
    w.paint = () => paintSoundBtn(snd);
    v.append(snd);
    views.set(el, w); art.prepend(v);
    api(`/api/title/${it.type}/${it.id}/trailer`).then((x) => { if (w.dead) return;
      if (x.logo) { name.className = 'logoh'; put(name, h('img', { src: IMG + 'w300' + x.logo, alt: it.title })); }
      w.start = () => { if (!w.vid && !w.dead) w.vid = bgTrailer(wrap, x.youtube, CFG.direct_trailers ? 0 : w.wait, () => LOUD && from === el); };
      if (!CFG.direct_trailers || from === el) w.start(); }).catch(() => {});
  };
  // The posters of a row that are on screen, nearest to a point first, eight at most: those get a hidden trailer.
  const MAX = 8;
  const inView = (strip, x) => {
    const box = strip.getBoundingClientRect();
    return [...strip.children].filter((c) => c.classList.contains('card') && c._it && !c.dataset.plain)
      .map((c) => [c, c.getBoundingClientRect()]).filter(([, r]) => r.right > box.left && r.left < box.right)
      .sort((a, b) => Math.abs((a[1].left + a[1].right) / 2 - x) - Math.abs((b[1].left + b[1].right) / 2 - x)).slice(0, MAX).map(([c]) => c);
  };
  const warmRow = (strip, x) => { const k = inView(strip, x); tidy(k); let n = 0; k.forEach((c) => { if (!views.has(c)) warm(c, 150 * n++); }); };
  let mouseX = innerWidth / 2, lastMove = 0, lastScroll = 0, row = null;
  document.addEventListener('mousemove', (e) => {
    if (touch) return;
    mouseX = e.clientX; lastMove = Date.now();
    // The mouse coming anywhere into a row (its heading included) starts that row's trailers, before any poster is chosen.
    const sec = e.target.closest && e.target.closest('.row');
    const strip = sec && sec.querySelector(':scope > .strip');
    if (strip && strip !== row && !e.buttons) { row = strip; clearTimeout(settle); settle = setTimeout(() => warmRow(strip, mouseX), 80); }
  }, { passive: true });
  window.addEventListener('scroll', () => { lastScroll = Date.now(); }, { passive: true, capture: true });
  // With the page at rest and nothing started yet, the first row on screen gets its trailers ready. After a row was
  // scrolled sideways, its newly shown posters get theirs. Nothing runs while the tab is hidden or nobody has moved for a minute.
  setInterval(() => {
    const now = Date.now();
    if (touch) return;
    if (document.hidden || now - lastMove > 60000) { if (!from && views.size) { tidy([]); row = null; } return; }
    if (from || now - lastScroll < 700 || document.querySelector('.strip.dragging')) return;
    if (row && row.isConnected) return warmRow(row, mouseX);
    const first = [...document.querySelectorAll('.row > .strip')].find((st) => { const r = st.getBoundingClientRect();
      return r.top >= 0 && r.bottom <= innerHeight && st.querySelector('.card:not([data-plain])'); });
    if (first) warmRow(first, mouseX);
  }, 1200);
  const close = () => {
    clearTimeout(timer); timer = null;
    if (from) { grow(from, false); const w = views.get(from);     // shrinks back into the poster (grow above)
      if (w) { w.v.classList.remove('in'); if (w.vid) w.vid.sound(false); if (w.vid && CFG.direct_trailers) { const v = w.vid; w.vid = null; setTimeout(() => v.stop(), 300); } } }
    from = null;
  };
  // The frame stays inside the row on screen, so the row is not scrolled to show it. `x`: where the mouse is.
  const open = (el, x = null) => {
    if (!el.isConnected || document.querySelector('.strip.dragging')) return;
    close(); warm(el);
    const w = views.get(el); if (!w) return;
    if (touch && !heard && LOUD) setLoud(false);
    from = el; w.paint(); if (w.start) w.start(); if (w.vid) w.vid.sound(LOUD);
    w.v.classList.add('in'); grow(el, true, x);
  };
  addEventListener('resize', () => { if (from) close(); }, { passive: true });
  // Which poster the mouse means. Posters move here (pushed aside, growing, shrinking), so this is never taken from
  // the mouse entering or leaving them: it is worked out from where the mouse is.
  // Nothing open: the poster whose slot (its place without any push) is under the mouse opens after a short rest.
  // One open: the mouse anywhere on it, or on the place it is growing into, keeps it. Crossing its left or right edge
  // onto the neighbour that is pushed there opens that neighbour at once, with no rest, while this one closes: the
  // same movement hands over from one to the other, and the new frame is placed so the mouse is on it. Only a real
  // move of the mouse can switch, never posters moving under a mouse at rest, and after a switch the mouse has to
  // move on a few pixels before the next one. Sweeping across a row thus opens every poster on the way, in order.
  // Leaving the row's height, or the row's end, closes it; the buttons on an open frame are on it, so stay usable.
  const eligible = (c) => c && c.classList && c.classList.contains('card') && c._it && !c.dataset.plain;
  const beside = (el, dir) => { let c = el; do { c = dir < 0 ? c.previousElementSibling : c.nextElementSibling; } while (c && !eligible(c)); return c; };
  const slotAt = (strip, x, y) => { for (const c of strip.children) { if (!eligible(c)) continue; const r = rest(c);
    if (x >= r.left && x < r.right && y >= r.top && y <= r.bottom) return c; } return null; };
  const EDGE = 4, LOCK = 6;
  let mx = -1, my = -1, heading = 0, over = null, aim = null, lockX = null, aimQueued = false, aimReal = false;
  const intend = (el) => {
    if (el === aim && (timer || !el)) return;
    aim = el; clearTimeout(timer); clearTimeout(settle); timer = null;
    if (!el) return;
    row = el.parentNode;
    settle = setTimeout(() => { if (!views.has(el)) { const k = inView(row, mouseX); if (!k.includes(el)) k[k.length - 1] = el; tidy(k); warm(el); } }, 60);
    timer = setTimeout(() => { timer = null; if (aim === el && !from) open(el, mx); }, peeks.has(el) ? 40 : 280);   // back onto one still shrinking: it turns round at once
  };
  const decide = () => {
    const real = aimReal; aimQueued = aimReal = false;
    if (mx < 0 || document.querySelector('.strip.dragging')) return;
    if (from) {
      const s = peeks.get(from);
      if (!s || !from.isConnected) close();
      else {
        const v = s.art.getBoundingClientRect(), f = finalBox(s);
        if (my >= v.top - EDGE && my <= v.bottom + EDGE) {
          const left = Math.min(v.left, f.left), right = Math.max(v.right, f.right);
          if (mx >= left - EDGE && mx <= right + EDGE) { aim = from; return; }
          const dir = mx < left ? -1 : 1;
          // Only on a real move, in the direction the mouse is going, and not until it has moved on after a switch.
          if (!real || dir !== heading || (lockX != null && Math.abs(mx - lockX) < LOCK)) return;
          const n = beside(from, dir);
          if (n) { lockX = mx; clearTimeout(timer); timer = null; aim = n; row = n.parentNode; open(n, mx); return; }
        }
        close();
      }
    }
    lockX = null;
    const strip = over && over.closest && over.closest('.strip');
    intend(strip ? slotAt(strip, mx, my) : null);
  };
  const reaim = (real) => { if (real) aimReal = true; if (!aimQueued) { aimQueued = true; requestAnimationFrame(decide); } };
  if (!touch) {
    document.addEventListener('mousemove', (e) => { if (e.buttons) return;
      if (mx >= 0 && e.clientX !== mx) heading = e.clientX < mx ? -1 : 1;
      mx = e.clientX; my = e.clientY; over = e.target; reaim(true); }, { passive: true });
    window.addEventListener('scroll', () => { if (mx >= 0) reaim(false); }, { passive: true, capture: true });
    document.addEventListener('mouseout', (e) => { if (e.relatedTarget) return; mx = -1; over = null; close(); intend(null); });   // left the window
  }
  window.addEventListener('hashchange', () => {
    const w = from && views.get(from);
    if (w && w.vid && location.hash === `#/title/${from._it.type}/${from._it.id}` && handOff(w.vid)) w.vid = null;   // it plays on, on the title page
    close(); clearTimeout(settle); tidy([]); row = null; });
  document.addEventListener('pointerdown', (e) => { if (!touch && from && !from.contains(e.target)) close(); });
  if (!touch) return;
  // Touch: which poster plays. Only one at a time, never while the page is moving, and not at all for people who
  // asked for less motion or less data (bgAllowed).
  const pick = () => {
    const mid = innerHeight * 0.45;
    const rows = [...document.querySelectorAll('.row > .strip')].map((st) => [st, st.getBoundingClientRect()])
      .filter(([, r]) => r.top >= 50 && r.bottom <= innerHeight - 60)
      .sort((a, b) => Math.abs((a[1].top + a[1].bottom) / 2 - mid) - Math.abs((b[1].top + b[1].bottom) / 2 - mid));
    if (!rows.length) return null;
    const [st, box] = rows[0];
    if (from && from.parentNode === st) { const r = from.getBoundingClientRect(); if (r.left >= box.left - 4 && r.left < box.right - 80) return from; }
    return [...st.children].find((c) => c.classList.contains('card') && c._it && !c.dataset.plain && c.getBoundingClientRect().left >= box.left - 4) || null;
  };
  setInterval(() => {
    if (document.hidden || !bgAllowed() || !$modal.hidden) { if (from) { close(); tidy([]); } return; }
    if (Date.now() - lastScroll < 900) return;
    const el = pick();
    if (el === from) return;
    close(); tidy(el ? [el] : []);
    if (el) open(el);
  }, 450);
  // Scrolled away: it stops as soon as it is mostly off the screen, without waiting for the page to come to rest.
  window.addEventListener('scroll', () => { if (!from) return; const r = from.getBoundingClientRect();
    if (r.bottom < 80 || r.top > innerHeight - 80 || r.right < 60 || r.left > innerWidth - 60) { close(); tidy([]); } }, { passive: true, capture: true });
})();
// A trailer playing silently behind something (the top of a title page, a hovered poster). Only with a mouse, and not
// for people who asked their device for less motion. The picture underneath shows until the video is running.
// Where each trailer had got to when it was last stopped, so the title page carries on from the hovered poster.
const TRAILER_AT = {};
// A trailer already running in a hovered poster is carried over to the title page it opens, still playing, where the
// browser can move a frame without restarting it. It waits here, out of sight, for the page to be drawn.
let HANDOFF = null;
const moveLive = (to, node) => { if (to.moveBefore) return to.moveBefore(node, null);
  to.append(node); node.play().catch(() => {}); };
function handOff(vid) {
  if (HANDOFF) HANDOFF.stop();
  HANDOFF = null;
  if (!vid || !vid.live() || !(document.body.moveBefore || vid.f.tagName === 'VIDEO')) return false;
  let hold = document.getElementById('vidhold');
  if (!hold) { hold = h('div', { id: 'vidhold', class: 'bgwrap' }); document.body.append(hold); }
  try { moveLive(hold, vid.f); } catch { return false; }
  HANDOFF = vid;
  setTimeout(() => { if (HANDOFF === vid) { HANDOFF = null; vid.stop(); } }, 8000);     // the page never came
  return true;
}
function takeOver(box, key) {
  const vid = HANDOFF; HANDOFF = null;
  if (!vid) return null;
  if (vid.key !== key || !box.isConnected) { vid.stop(); return null; }
  vid.f.classList.remove('on');
  try { moveLive(box, vid.f); } catch { vid.stop(); return null; }
  setTimeout(() => vid.f.classList.add('on'), 500);       // it fades in over the new page's picture
  return vid;
}
// Whether background trailers play with sound. Chosen with the sound button on a title page or a hovered poster, and
// remembered on this device.
let LOUD = false;
try { LOUD = localStorage.getItem('swiftrecs_sound') === '1'; } catch {}
const setLoud = (on) => { LOUD = !!on; try { localStorage.setItem('swiftrecs_sound', LOUD ? '1' : '0'); } catch {} };
const paintSoundBtn = (b) => { put(b, icon(LOUD ? IC.sound : IC.muted)); b.title = LOUD ? 'Turn the trailer sound off' : 'Turn the trailer sound on';
  b.setAttribute('aria-label', b.title); b.classList.toggle('on', LOUD); };
// `audible` says, at the moment the video is first shown, whether it should have sound.
// Phones and tablets too; not for people who asked their device to save data. The device's wish for less motion is
// not followed here: trailers behind pages, the depth on scrolling and the pull to the player are the look itself.
const bgAllowed = () => !(navigator.connection && navigator.connection.saveData);
// `asked`: someone pressed a button to see this trailer, so it plays whatever the device says about motion or data.
function bgTrailer(box, key, wait = 0, audible = null, asked = false) {
  if (!key || !(asked || bgAllowed())) return null;
  if (!CFG.direct_trailers) return ytTrailer(box, key, wait, audible, asked);
  // The plain video first; YouTube's own player if this trailer cannot be had that way.
  let stopped = false, held = false;
  let impl = fileTrailer(box, key, wait, audible, () => { if (stopped) return; impl = ytTrailer(box, key, 0, audible, asked); if (held) impl.hold(true); });
  return { key, get f() { return impl.f; }, live: () => impl.live(), hold: (on) => { held = !!on; impl.hold(on); },
    stop: () => { stopped = true; impl.stop(); }, sound: (on) => impl.sound(on), get ctl() { return impl.ctl; } };
}
// A trailer as a plain video passed on by the server (app/trailers.py): nothing is drawn over it and it starts at
// once. Picture and sound are separate files, so the sound is a second player kept in step with the picture.
function fileTrailer(box, key, wait, audible, fail) {
  const v = h('video', { class: 'bgvid', playsinline: '', preload: 'auto', 'aria-hidden': 'true', tabindex: '-1' });
  v.muted = true; v.loop = true; v.src = `/api/trailer/${key}/video`;
  let a = null, live = false, loud = false, held = false, dead = false, shown = null;
  const start = TRAILER_AT[key] || 0;
  if (start) v.addEventListener('loadedmetadata', () => { if (start < v.duration - 5) v.currentTime = start; }, { once: true });
  const sync = () => { if (!a || !loud) return;
    if (Math.abs(a.currentTime - v.currentTime) > 0.35) a.currentTime = v.currentTime;
    if (a.paused && !v.paused) a.play().catch(() => {}); };
  // Sound comes up over a second and a half, never all at once.
  let ramp = null;
  const swell = () => { clearInterval(ramp); let n = 0; a.volume = 0; ramp = setInterval(() => { a.volume = Math.min(1, ++n / 30) ** 2; if (n >= 30) clearInterval(ramp); }, 50); };
  const sound = (on) => { on = !!on; if (!live || on === loud) return; loud = on;
    if (!on) { clearInterval(ramp); if (a) a.pause(); return; }
    if (!a) { a = new Audio(`/api/trailer/${key}/audio`); a.preload = 'auto'; }
    swell(); sync(); };
  v.addEventListener('playing', () => { if (held || dead) return; sync();
    clearTimeout(shown); shown = setTimeout(() => { v.classList.add('on'); if (!live) { live = true; if (audible && audible()) sound(true); } }, 120); });
  v.addEventListener('waiting', () => { if (a) a.pause(); });
  v.addEventListener('pause', () => { if (a) a.pause(); });
  v.addEventListener('seeked', sync);        // the loop coming round
  v.addEventListener('timeupdate', sync);
  v.addEventListener('error', () => { if (dead || live) return; dead = true; v.remove(); fail(); });
  const timer = setTimeout(() => { if (!box.isConnected || dead) return; box.append(v); v.play().catch(() => {}); }, wait);
  return { key, f: v, live: () => live && v.classList.contains('on'),
    hold: (on) => { held = !!on; if (on) { clearTimeout(shown); v.classList.remove('on'); v.pause(); } else v.play().catch(() => {}); },
    stop: () => { dead = true; if (v.currentTime > 3) TRAILER_AT[key] = Math.floor(v.currentTime); clearTimeout(timer); clearTimeout(shown);
      clearInterval(ramp); if (a) { a.pause(); a.removeAttribute('src'); a.load(); } v.pause(); v.removeAttribute('src'); v.load(); v.remove(); },
    sound, ctl: { paused: () => v.paused, toggle: () => { if (v.paused) v.play().catch(() => {}); else v.pause(); }, time: () => v.currentTime || 0,
      dur: () => (isFinite(v.duration) ? v.duration : 0), seek: (t) => { v.currentTime = t; } } };
}
// YouTube's own player, for when the plain video is switched off or a trailer cannot be had that way.
function ytTrailer(box, key, wait = 0, audible = null, asked = false) {
  if (!key || !(asked || bgAllowed())) return null;
  const f = h('iframe', { class: 'bgvid', title: 'Trailer', tabindex: '-1', 'aria-hidden': 'true', allow: 'autoplay; encrypted-media',
    src: `https://www.youtube-nocookie.com/embed/${key}?autoplay=1&mute=1&controls=0&playsinline=1&rel=0&loop=1&playlist=${key}&modestbranding=1&iv_load_policy=3&disablekb=1&fs=0&enablejsapi=1${TRAILER_AT[key] ? '&start=' + TRAILER_AT[key] : ''}` });
  // The video stays hidden until YouTube says it is really playing, and a little longer: its own play and pause
  // buttons show for the first seconds, and only the film should ever be seen. If it never plays, the picture stays.
  let shown = null, at = 0, live = false, loud = false, state = null, held = false, long = 0;
  const hear = (e) => {
    if (!f.isConnected) return window.removeEventListener('message', hear);
    if (e.source !== f.contentWindow) return;
    let d = e.data; try { if (typeof d === 'string') d = JSON.parse(d); } catch { return; }
    if (d && d.info && d.info.currentTime > 0) at = d.info.currentTime;
    if (d && d.info && d.info.duration > 0) long = d.info.duration;
    if (!d || !d.info || d.info.playerState === undefined) return;
    // The player shows its buttons whenever it starts or restarts (a stall, the loop coming round). So the video is
    // only on screen once it has been playing without a break for a few seconds, and leaves again at any break.
    if (d.info.playerState === state) return;
    state = d.info.playerState; clearTimeout(shown);
    if (state !== 1) return f.classList.remove('on');
    if (held) return say('pauseVideo');
    if (!f.classList.contains('on')) shown = setTimeout(() => { f.classList.add('on');
      if (!live) { live = true; if (audible && audible()) { loud = true; say('unMute'); } } }, 3600);
  };
  window.addEventListener('message', hear);
  // The player only answers once it is ready, so it is asked until it does.
  let asks = 0, heard = false;
  window.addEventListener('message', function first(e) { if (e.source === f.contentWindow) { heard = true; window.removeEventListener('message', first); } });
  const ask = setInterval(() => { if (heard || !f.isConnected || ++asks > 60) return clearInterval(ask);
    if (f.contentWindow) f.contentWindow.postMessage(JSON.stringify({ event: 'listening', id: 1, channel: 'widget' }), '*'); }, 250);
  f.addEventListener('load', () => { asks = 0; });
  const timer = setTimeout(() => { if (box.isConnected) box.append(f); }, wait);
  const say = (func, args = []) => { if (f.contentWindow) f.contentWindow.postMessage(JSON.stringify({ event: 'command', func, args }), '*'); };
  let ramp = null; const vol = (n) => say('setVolume', [n]);
  return { key, f, live: () => live && f.classList.contains('on'),
    // Held: stopped where it is, with the picture showing in its place, until let go.
    hold: (on) => { held = !!on; say(on ? 'pauseVideo' : 'playVideo'); if (on) { clearTimeout(shown); f.classList.remove('on'); } },
    stop: () => { if (at > 3) TRAILER_AT[key] = Math.floor(at); clearTimeout(timer); clearTimeout(shown); window.removeEventListener('message', hear); f.remove(); }, sound: (on) => { if (!live || !!on === loud) return; loud = !!on; clearInterval(ramp);   // a needless command makes the player flash its buttons
      if (!on) return say('mute');
      let n = 0; vol(0); say('unMute'); ramp = setInterval(() => { vol(Math.round(100 * (++n / 10) ** 2)); if (n >= 10 || !f.isConnected) clearInterval(ramp); }, 150); },
    ctl: { paused: () => state === 2, toggle: () => say(state === 1 ? 'pauseVideo' : 'playVideo'), time: () => at, dur: () => long,
      seek: (t) => { at = t; if (f.contentWindow) f.contentWindow.postMessage(JSON.stringify({ event: 'command', func: 'seekTo', args: [t, true] }), '*'); } } };
}
// The player. One for every trailer: the picture fills the window with a few plain controls of our own over it (play,
// a line to move along, sound, full screen, close) that go away while nothing is touched. On a title page it is the
// trailer already playing behind the page, grown to fill the window, so nothing restarts.
const CINE = { vid: null, stage: null, exit: null, to: null, nudge: null, settle: null };
const IC_FULL = 'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5';
const mmss = (t) => { t = Math.max(0, Math.floor(t || 0)); return Math.floor(t / 60) + ':' + String(t % 60).padStart(2, '0'); };
function cineEnter(stage, vid, o = {}) {
  if (CINE.exit && CINE.stage === stage) { if (o.restart && vid.ctl && vid.ctl.seek) vid.ctl.seek(0); return CINE.to(1); }
  if (CINE.exit) CINE.exit(true);
  const root = document.documentElement, ctl = () => vid.ctl || {};
  let loud = o.loud !== undefined ? o.loud : LOUD, idle = null, drag = false;
  const bPlay = h('button', { onclick: () => { ctl().toggle && ctl().toggle(); setTimeout(paint, 60); wake(); } });
  const bSound = h('button', { onclick: () => { loud = !loud; setLoud(loud); vid.sound(loud); paint(); wake(); } });
  const bFull = document.fullscreenEnabled ? h('button', { title: 'Full screen', 'aria-label': 'Full screen', onclick: () => {
    if (document.fullscreenElement) document.exitFullscreen(); else root.requestFullscreen().catch(() => {}); wake(); } }, icon(IC_FULL)) : null;
  const bar = h('input', { type: 'range', min: '0', max: '1000', value: '0', 'aria-label': 'Move through the trailer' });
  const clockEl = h('time', {}, '0:00');
  bar.addEventListener('input', () => { drag = true; const d = ctl().dur ? ctl().dur() : 0; clockEl.textContent = mmss(d * bar.value / 1000) + ' / ' + mmss(d); wake(); });
  bar.addEventListener('change', () => { const d = ctl().dur ? ctl().dur() : 0; if (d && ctl().seek) ctl().seek(d * bar.value / 1000); drag = false; });
  const mid = h('div', { class: 'cinemid', onclick: () => bPlay.click(), ondblclick: () => bFull && bFull.click() });
  const ui = h('div', { class: 'cinebar' },
    h('div', { class: 'cinetop' }, h('button', { title: 'Close', 'aria-label': 'Close the trailer', onclick: () => exit() }, icon(IC.x)), o.title ? h('b', {}, o.title) : null),
    mid, h('div', { class: 'cinelow' }, bPlay, clockEl, bar, bSound, bFull));
  const paint = () => {
    const c = ctl(), paused = c.paused ? c.paused() : false;
    put(bPlay, icon(paused ? IC.play : IC.pause)); bPlay.title = paused ? 'Play' : 'Pause'; bPlay.setAttribute('aria-label', bPlay.title);
    put(bSound, icon(loud ? IC.sound : IC.muted)); bSound.title = loud ? 'Turn the sound off' : 'Turn the sound on'; bSound.setAttribute('aria-label', bSound.title);
    if (drag) return;
    const d = c.dur ? c.dur() : 0, t = c.time ? c.time() : 0;
    bar.value = d ? Math.round(1000 * t / d) : 0; bar.style.setProperty('--at', (d ? 100 * t / d : 0) + '%'); clockEl.textContent = mmss(t) + ' / ' + mmss(d);
    if (paused) wake(false);
  };
  const wake = (sleep = true) => { ui.classList.remove('idle'); clearTimeout(idle); if (sleep) idle = setTimeout(() => { if (!drag && !(ctl().paused && ctl().paused())) ui.classList.add('idle'); }, 2600); };
  const key = (e) => {
    if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) && e.target !== bar) return;
    const c = ctl(), k = e.key;
    if (k === 'Escape') { if (!document.fullscreenElement) exit(); }
    else if (k === ' ' || k === 'k') bPlay.click();
    else if (k === 'm') bSound.click();
    else if (k === 'f') { if (bFull) bFull.click(); }
    else if ((k === 'ArrowLeft' || k === 'ArrowRight') && c.seek) { c.seek(Math.max(0, c.time() + (k === 'ArrowLeft' ? -5 : 5))); wake(); }
    else return;
    e.preventDefault(); e.stopPropagation();
  };
  const move = () => { if (full) wake(); };
  // One number runs all of it: how far in the player is, from 0 (the page as it was) to 1 (the picture alone, filling
  // the window). The stylesheet places everything from it (--cine): the picture grows from where it sits to the middle
  // while the rest of the page slides down and out. A pull moves the number directly, so the page follows the hand
  // both ways; letting go carries it on to whichever end it was heading for. The video itself is never touched.
  const back = h('div', { class: 'cineback' });
  let p = 0, target = 1, tau = 140, raf = null, last = 0, full = false, spacer = null, dead = false;
  const show = (v) => {
    p = v; root.style.setProperty('--cine', String(Math.round(p * 10000) / 10000));
    if (p >= 1 && !full) { full = true; document.body.append(ui); vid.sound(loud); paint(); if (o.quiet && !woke) ui.classList.add('idle'); else wake(); woke = true; }
    else if (p < 1 && full) { full = false; clearTimeout(idle); ui.remove(); }
    if (p <= 0 && target <= 0) finish();
  };
  let woke = false;
  const step = (t) => {
    raf = null; if (dead) return;
    const dt = Math.min(64, Math.max(1, t - last)); last = t;
    const d = target - p;
    if (Math.abs(d) < 0.0015) return show(target);
    show(p + d * (1 - Math.exp(-dt / tau)));
    raf = requestAnimationFrame(step);
  };
  // A page nobody is looking at draws no frames: go straight to the end instead of waiting for one.
  const run = () => { if (dead) return; if (document.hidden) return show(target); if (!raf) { last = performance.now(); raf = requestAnimationFrame(step); } };
  const to = (v, quick) => { target = Math.max(0, Math.min(1, v)); tau = quick ? 55 : 140; run(); };
  const finish = () => {
    if (dead) return; dead = true;
    if (CINE.exit === exit) CINE.exit = CINE.stage = CINE.nudge = CINE.settle = CINE.to = null;
    cancelAnimationFrame(raf); clearInterval(tick); clearTimeout(idle);
    document.removeEventListener('keydown', key, true); document.removeEventListener('pointermove', move); window.removeEventListener('hashchange', kill);
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    ui.remove(); back.remove(); if (spacer) spacer.remove();
    stage.classList.remove('cine'); ['--ht', '--hl', '--hw', '--hh'].forEach((k) => stage.style.removeProperty(k));
    root.classList.remove('cinema'); root.style.removeProperty('--cine');
    if (vid.ctl && vid.ctl.paused && vid.ctl.paused()) vid.ctl.toggle();
    vid.sound(LOUD);
    if (o.onClose) o.onClose();
  };
  const kill = () => { target = 0; show(0); };
  const exit = (now) => { if (now === true) kill(); else to(0); };
  const tick = setInterval(() => { if (!stage.isConnected) return kill(); if (full) { vid.sound(loud); paint(); } }, 250);
  CINE.exit = exit; CINE.stage = stage; CINE.to = to;
  CINE.nudge = (dp) => to(target + dp, true);
  // Let go: on to the end it was heading for, unless it had barely left the other one.
  CINE.settle = (dir) => to(dir > 0 ? (p > 0.18 ? 1 : 0) : (p < 0.82 ? 0 : 1));
  if (o.own) { stage.style.setProperty('--ht', 'calc((100dvh - var(--ch)) / 2)'); stage.style.setProperty('--hl', 'calc((100vw - var(--cw)) / 2)'); stage.style.setProperty('--hw', 'var(--cw)'); stage.style.setProperty('--hh', 'var(--ch)'); }
  else {
    const from = stage.getBoundingClientRect();
    spacer = h('div', { class: 'cinespacer', style: `height:${from.height}px` }); if (/absolute|fixed/.test(getComputedStyle(stage).position)) spacer.classList.add('out'); stage.before(spacer);
    stage.style.setProperty('--ht', from.top + 'px'); stage.style.setProperty('--hl', from.left + 'px'); stage.style.setProperty('--hw', from.width + 'px'); stage.style.setProperty('--hh', from.height + 'px');
  }
  root.style.setProperty('--cine', '0'); stage.classList.add('cine'); root.classList.add('cinema'); if (o.own) document.body.append(back); else stage.before(back);
  document.addEventListener('keydown', key, true); document.addEventListener('pointermove', move); window.addEventListener('hashchange', kill);
  if (o.restart && ctl().seek) ctl().seek(0);
  // Opened with the Trailer button it carries itself all the way in; pulled open, it starts where the hand is.
  if (o.held) { target = 0; } else to(1);
}
function playTrailer(key, title, onClose) {
  // Anywhere but a title page the player gets a stage of its own.
  const wrap = h('div', { class: 'bgwrap' }), stage = h('div', { class: 'cinestage' }, wrap);
  document.body.append(stage);
  const vid = bgTrailer(wrap, key, 0, () => true, true);
  if (!vid) return stage.remove();
  cineEnter(stage, vid, { title, loud: true, own: true, onClose: () => { vid.stop(); stage.remove(); if (onClose) onClose(); } });
}
// Depth and the pull. As a page scrolls, the big picture at its top moves more slowly than the page and the title a
// little faster, so the words float in front of the picture (the amounts are in the stylesheet, from --sy). On a
// title page, going on up past the top lifts the words away and the trailer playing there fills the window.
(() => {
  const root = document.documentElement;
  let queued = false, acc = 0, calm = null, ty = null;
  const paint = () => { queued = false; root.style.setProperty('--sy', String(Math.max(0, Math.min(Math.round(scrollY), 1200)))); };
  addEventListener('scroll', () => { if (!queued) { queued = true; requestAnimationFrame(paint); } }, { passive: true });
  const ready = () => { const v = CINE.vid, f = v && v.f; return !CINE.exit && $modal.hidden && f && f.isConnected && f.closest('.titlehero') && v.live() ? v : null; };
  const go = (v) => { cineEnter(v.f.closest('.titlehero'), v, { title: ((h1) => (h1 && (h1.textContent || (h1.querySelector('img') || {}).alt)) || '')(document.querySelector('.titlebody h1')), loud: true, quiet: true, held: true }); };
  const onBar = (e) => e.target && e.target.closest && e.target.closest('.cinelow');
  // The wheel. At the top of a title page, going on up brings the player in by as much as the wheel turns; while it
  // is in, the wheel moves it in and out and the page behind does not scroll.
  addEventListener('wheel', (e) => {
    if (e.ctrlKey) return;
    if (!CINE.exit) {
      if (scrollY > 0 || e.deltaY >= 0) return;
      const v = ready(); if (!v) return;
      go(v);
    }
    if (!CINE.nudge || onBar(e)) return;
    if (e.cancelable) e.preventDefault();
    const d = Math.max(-160, Math.min(160, e.deltaMode ? e.deltaY * 40 : e.deltaY));
    CINE.nudge(-d / 700); clearTimeout(calm); calm = setTimeout(() => { if (CINE.settle) CINE.settle(d < 0 ? 1 : -1); }, 150);
  }, { passive: false });
  // A finger: the same, by how far it has moved.
  // A finger on a bar or row that scrolls sideways (.hs, .strip) is moving that, never the player.
  const sideways = (e) => e.target && e.target.closest && e.target.closest('.hs, .strip');
  addEventListener('touchstart', (e) => { ty = e.touches.length === 1 && !onBar(e) && !(sideways(e) && !CINE.exit) && (CINE.exit || scrollY <= 0) ? e.touches[0].clientY : null; acc = 0; }, { passive: true });
  addEventListener('touchmove', (e) => {
    if (ty == null) return;
    const y = e.touches[0].clientY, dy = y - ty;
    if (!CINE.exit) {
      if (scrollY > 0 || dy <= 6) return;
      const v = ready(); if (!v) return;
      go(v);
    }
    if (!CINE.nudge) return;
    if (e.cancelable) e.preventDefault();
    acc = dy; ty = y; CINE.nudge(dy / (innerHeight * 0.55));
  }, { passive: false });
  const lift = () => { if (ty != null && CINE.settle) CINE.settle(acc >= 0 ? 1 : -1); ty = null; };
  addEventListener('touchend', lift, { passive: true }); addEventListener('touchcancel', lift, { passive: true });
})();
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
  const tip = (b, text) => { b.title = text; b.setAttribute('aria-label', text); return b; };
  const bSeen = h('button', {}, icon(IC.check)), bLove = tip(h('button', {}, icon(IC.heart)), 'Loved it'), bLike = tip(h('button', {}, icon(IC.thumb)), 'Liked it'),
    bDown = tip(h('button', {}, icon(IC.x)), 'Not for me');
  let wanted = 'want' in t.mine || 'watchlist' in t.mine;
  const bWant = h('button', { onclick: async () => {
    if (wanted && !('want' in t.mine) && 'watchlist' in t.mine) return toast('This is on your Remux watchlist. Remove it there.');
    const on = !('want' in t.mine);
    const setWant = async (yes) => { await rate(it, yes ? 'want' : 'unwant'); yes ? (t.mine.want = 0.4) : delete t.mine.want;
      wanted = 'want' in t.mine || 'watchlist' in t.mine; paint(); };
    await setWant(on);
    toast(on ? 'Added to your watchlist' : wanted ? 'Removed here. It is still on your Remux watchlist.' : 'Removed from your watchlist', 6000, ['Undo', () => setWant(!on)]); } },
    icon(IC.bookmark));
  // "Which parts?": single out what worked and what did not, so picks follow only the parts you liked.
  const parts = { ...(t.aspects || {}) };
  const PARTS = [['story', 'Story'], ['cast', 'Cast'], ['style', t.type === 'tv' ? 'Writing and direction' : 'Direction'], ['genre', 'Genre'], ['language', 'Language']];
  const partChip = ([key, label]) => {
    const b = h('button', { class: 'chip', onclick: async () => {
      const was = parts[key] || 0, now = was === 0 ? 1 : was === 1 ? -1 : 0;
      b.disabled = true;
      try {
        await api('/api/aspects', { type: t.type, id: t.id, aspect: key, value: now });
        now ? (parts[key] = now) : delete parts[key]; show();
      } catch (ex) { toast(ex.message, 5000); }
      b.disabled = false;
    } });
    const show = () => {
      const v = parts[key] || 0;
      b.className = 'chip' + (v > 0 ? ' on good' : v < 0 ? ' on bad' : '');
      b.textContent = (v > 0 ? 'Liked: ' : v < 0 ? 'Not for me: ' : '') + label;
      b.setAttribute('aria-label', `${label}: ${v > 0 ? 'liked' : v < 0 ? 'not for me' : 'no opinion'}. Press to change.`);
    };
    show();
    return b;
  };
  // How it felt: where this title sits on each scale ("Pacing: slow"), so liking or disliking it says which way to lean.
  const FEEL = (t.feel || []).map(f => [f.key, `${f.label} (${f.word})`]);
  const partsBox = h('div', { class: 'whichparts' }, h('span', { class: 'lead' }, 'Which parts? Press once for liked, twice for not for me.'),
    h('div', { class: 'chips small' }, PARTS.map(partChip)),
    FEEL.length ? h('span', { class: 'lead feel' }, t.feel_estimated ? 'How it felt (estimated from its description)' : 'How it felt') : null,
    FEEL.length ? h('div', { class: 'chips small' }, FEEL.map(partChip)) : null);
  const paint = () => {
    partsBox.hidden = !(seen || mine);
    tip(bSeen, seen ? 'Watched' : 'Mark as watched'); bSeen.className = seen ? 'round on' : 'round';
    tip(bWant, wanted ? 'On your watchlist' : 'Add to watchlist'); bWant.className = wanted ? 'round on' : 'round';
    bLove.className = mine === 'love' ? 'round on good' : 'round'; bLike.className = mine === 'like' ? 'round on good' : 'round'; bDown.className = mine === 'no' ? 'round on bad' : 'round';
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
    if (seen) { delete t.mine.want; wanted = 'watchlist' in t.mine; }   // a Remux watchlist entry stays until removed there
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
    if (mine === 'no') { delete t.mine.want; wanted = 'watchlist' in t.mine; }   // a like keeps it on the watchlist
    let extra = '';
    if (mine && mine !== 'no' && !seen) { seen = true; await rate(it, 'seen', 'thumb', { keep_want: true }); extra = ' Also marked as watched.'; }   // you can only love or like what you have watched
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
  const chip = (label, value, mark = null, key = label.toLowerCase()) => (value && shows(key) ? h('span', { class: 'scorechip', title: label }, mark || h('small', {}, label), h('b', {}, value)) : null);
  const scores = h('div', { class: 'scores' }, chip('TMDB rating', t.vote ? t.vote.toFixed(1) : null, pic(STAR), 'tmdb'),
    chip('Rotten Tomatoes critics', sc.rt, sc.rt ? tomato(sc.rt) : null, 'rt'), chip('Rotten Tomatoes audience', sc.rt_audience, sc.rt_audience ? popcorn(sc.rt_audience) : null, 'rt_audience'),
    chip('IMDb', sc.imdb), chip('Metacritic', sc.metacritic));
  const universes = x.franchises.length ? h('div', { class: 'universes' }, x.franchises.map((f) => h('a', { class: 'universe', href: `#/franchise/${f.kind}/${f.id}` },
    glyph(f.kind, f.id),
    h('span', { class: 'txt' }, h('small', {}, f.kind === 'universe' ? 'Part of a universe' : 'Part of a movie series'), h('b', {}, f.name), h('em', {}, 'See every title in order')),
    icon('M9 5l7 7-7 7')))) : null;
  const panel = h('div', { class: 'devicepanel' });
  // How far they got in Remux: filled in once the page is up, so it never holds the page back.
  const progLine = h('div', { class: 'titleprog', hidden: true });
  // Series: "which episode are you up to?" - sets where Play starts and counts as watching it.
  let upto = null, bPart = null;
  if (t.type === 'tv' && x.season_list.length) {
    let cur = x.progress;
    const status = h('span', { class: 'dim' });
    const season = h('select', {}, x.season_list.map((s) => h('option', { value: s.n }, `Season ${s.n}`)));
    const episode = h('select', {});
    const fill = () => { const s = x.season_list.find((v) => String(v.n) === season.value) || x.season_list[0];
      if (String(s.n) !== season.value) season.value = s.n;
      episode.replaceChildren(...Array.from({ length: s.episodes }, (_, i) => h('option', { value: i + 1 }, `Episode ${i + 1}`))); };
    const paintUp = (next) => { status.textContent = cur ? `You are up to S${cur.season} E${cur.episode}` + (next ? `. Play starts at S${next.season} E${next.episode}.` : next === null ? '. That is the last episode.' : '')
      : 'Not set'; clear.hidden = !cur;
      if (bPart) { bPart.textContent = cur ? `Up to S${cur.season} E${cur.episode}` : 'Partly watched'; bPart.className = cur ? 'on' : ''; } };
    const busy = async (b, work) => { b.disabled = true; try { await work(); } catch (ex) { toast(ex.message, 5000); } finally { b.disabled = false; } };
    const save = h('button', { onclick: (e) => busy(e.currentTarget, async () => {
      const at = { season: +season.value, episode: +episode.value || 1 };
      const r = await api('/api/progress', { id: t.id, ...at });
      cur = at; paintUp(r.next); toast('Saved. This series now shows in Continue watching.'); }) }, 'Save');
    const clear = h('button', { class: 'ghost', onclick: (e) => busy(e.currentTarget, async () => {
      await api('/api/progress', { id: t.id, season: 0, episode: 0 }); cur = null; paintUp(); toast('Cleared'); }) }, 'Clear');
    season.onchange = fill;
    if (cur) season.value = cur.season;
    fill();
    if (cur) episode.value = cur.episode;
    // "Partly watched": a series you are part way through. It takes you to the episode picker below.
    bPart = h('button', { title: 'Say which episode you are up to', onclick: () => { upto.scrollIntoView({ behavior: 'smooth', block: 'center' }); season.focus({ preventScroll: true }); } });
    paintUp(undefined);
    upto = h('div', { class: 'upto' }, h('b', {}, 'Which episode are you up to?'), h('div', { class: 'inline' }, season, episode, save, clear), status);
  }
  const label = { watch: 'Watched in Remux', favorite: 'Favourite in Remux', watchlist: 'On your Remux watchlist', progress: 'In progress', abandon: 'Stopped early',
    rating: 'Rated in Remux', rewatch: 'Rewatched', onboard: 'You rated this', thumb: 'Your feedback', seen: 'You marked it as watched', manual_progress: 'You said you are up to' };
  // The trailer plays silently behind the top of the page; the sound button turns its sound on.
  const heroBg = h('div', { class: 'bgwrap' }), still = glowImg(t.backdrop);
  // On a phone the list of devices opens as a sheet over the page; on a wide screen it opens in the page, under the buttons.
  const playOn = () => {
    if (!matchMedia('(max-width: 760px)').matches) return showDevices(t, panel);
    const sheet = h('div', { class: 'devicepanel' });
    openModal(h('div', { class: 'dialog playsheet', role: 'dialog', 'aria-label': 'Play on' }, h('h2', {}, 'Play on…'), sheet,
      h('div', { class: 'actions' }, h('button', { onclick: () => closeModal() }, 'Close'))));
    showDevices(t, sheet);
  };
  let vid = null;
  const bSound = x.trailer && bgAllowed() ? h('button', { class: 'round', onclick: () => { setLoud(!LOUD); if (vid) vid.sound(LOUD); paintSoundBtn(bSound); } }) : null;
  if (bSound) paintSoundBtn(bSound);
  const bTrailer = x.trailer ? h('button', { onclick: () => { if (vid && vid.f && vid.f.isConnected) cineEnter(heroBg.parentNode, vid, { title: t.title, loud: true, restart: true }); else playTrailer(x.trailer, t.title); } }, 'Trailer') : null;
  put(main,
   h('section', { class: 'titletop' },
    h('div', { class: 'titlehero', style: (t.backdrop ? `--wide:url(${IMG}w1280${t.backdrop});` : '') + (t.poster ? `--poster:url(${IMG}w780${t.poster})` : '') }, heroBg),
    heroGlow(),
    h('div', { class: 'titlebody pad' },
      h('div', { class: 'posterbox' }, t.poster ? h('img', { src: IMG + 'w500' + t.poster, alt: '' }) : null),
      h('div', { class: 'info' },
        x.logo ? h('h1', { class: 'logoh' }, h('img', { src: IMG + 'w500' + x.logo, alt: t.title })) : h('h1', {}, t.title),
        t.tagline ? h('p', { class: 'tagline' }, t.tagline) : null,
        unreleased(t) ? h('p', { class: 'soon' }, `Not released yet. Expected ${day(t.date)}.`) : null,
        h('div', { class: 'facts' }, facts.map((f) => h('span', {}, String(f)))), scores,
        // Genres, then how it feels: tags for the scales where this title sits near one end.
        h('div', { class: 'chips small' }, t.genre_names.map((g) => h('span', { class: 'chip' }, g)),
          (t.feel_tags || []).map((f) => h('span', { class: 'chip feel', title: t.feel_estimated ? 'How it feels, estimated from its description' : 'How it feels' }, f))),
        fold(h('p', { class: 'overview' }, t.overview || 'No description available.')),
        h('div', { class: 'actions' },
          h('button', { class: 'primary', onclick: playOn }, 'Play on…'),
          CFG.buttons?.jellyfin ? h('button', { onclick: (e) => openInWeb(t, e.currentTarget, 'url', 'Open in Jellyfin') }, 'Open in Jellyfin') : null,
          CFG.buttons?.remux ? h('button', { onclick: (e) => openInWeb(t, e.currentTarget, 'remux_url', 'Open in Remux') }, 'Open in Remux') : null,
          CFG.buttons?.moonfin ? h('button', { onclick: (e) => openInMoonfin(t, e.currentTarget) }, 'Open in Moonfin') : null,
          bTrailer, h('span', { class: 'sep' }), bWant, bSeen, bLove, bLike, bDown, bPart, bSound),
        partsBox, progLine, panel))),
    h('div', { class: 'pad titlemore' },
        (x.audio || []).length ? h('div', { class: 'understood audio' }, h('span', {}, 'Audio known:'),
          x.audio.map((a) => h('span', { class: 'chip' }, a.name + (a.original ? ' (original)' : ''), h('small', {}, a.sources.join(', '))))) : null,
        universes, upto,
        h('dl', { class: 'credits' }, x.makers.length ? [h('dt', {}, t.type === 'tv' ? 'Created by' : 'Director'),
          h('dd', {}, x.makers.map((m, i) => [i ? ', ' : '', h('a', { class: 'link', href: `#/person/${m.id}` }, m.name)]))] : null,
          null)),
    h('section', { class: 'row' }, h('div', { class: 'rowhead' }, h('h2', {}, 'Your activity')), h('div', { class: 'pad rowbody' }, watchBox,
      x.activity.length ? h('ul', { class: 'activity' },
        x.activity.map((a) => h('li', {}, h('b', {}, label[a.source] || a.source), a.detail ? h('span', {}, a.detail) : null, h('time', {}, day(a.ts)))))
        : null)),
    x.cast.length ? h('section', { class: 'row' }, h('div', { class: 'rowhead' }, h('h2', {}, x.cast.some((p) => p.crew) ? 'Cast and crew' : 'Cast')),
      h('div', { class: 'strip' }, x.cast.map((p) => h('a', { class: 'person', href: `#/person/${p.id}` },
        p.photo ? h('img', { src: IMG + 'w185' + p.photo, alt: '', loading: 'lazy' }) : h('div', { class: 'nophoto' }, p.name[0]),
        h('div', { class: 'name' }, p.name), h('div', { class: 'sub' }, p.role))))) : null,
    (x.reviews || []).length || (x.reviews_more || {}).rt ? h('section', { class: 'row' }, h('div', { class: 'rowhead' }, h('h2', {}, 'Reviews'),
        (x.reviews || []).length ? h('span', {}, 'From viewers on TMDB') : null),
      h('div', { class: 'pad rowbody' },
        (x.reviews || []).length ? h('div', { class: 'reviews' }, x.reviews.map((r) => h('article', { class: 'review' },
          h('header', {}, h('b', {}, r.author), r.rating != null ? h('span', { class: 'mark' }, `${r.rating}/10`) : null, r.date ? h('time', {}, r.date) : null),
          fold(h('p', {}, r.text), 3),
          h('a', { href: r.url, target: '_blank', rel: 'noopener noreferrer' }, r.cut ? 'Read the full review' : 'Open on TMDB')))) : null,
        h('div', { class: 'actions morelinks' },
          x.reviews_more.tmdb ? h('a', { class: 'chip', href: x.reviews_more.tmdb, target: '_blank', rel: 'noopener noreferrer' }, 'See more reviews on TMDB') : null,
          x.reviews_more.rt ? h('a', { class: 'chip', href: x.reviews_more.rt, target: '_blank', rel: 'noopener noreferrer' }, 'See reviews on Rotten Tomatoes') : null))) : null,
    x.similar.length ? rowEl({ title: 'More like this', items: x.similar }) : null);
  if (bSound) { vid = takeOver(heroBg, x.trailer) || bgTrailer(heroBg, x.trailer, CFG.direct_trailers ? 250 : 200, () => LOUD); if (vid) vid.sound(LOUD); }
  CINE.vid = vid;
  progressMap().then((map) => {
    const p = map[`${t.type}:${t.id}`];
    if (!p || !(p.percent > 0)) return;
    const where = p.season != null && p.episode != null ? `S${p.season} E${p.episode} · ` : 'Watched ';
    put(progLine, h('span', { class: 'track' }, h('i', { style: `width:${Math.max(2, Math.min(100, p.percent))}%` })),
      h('span', { class: 'dim' }, `${where}${clock(p.position)}` + (p.duration ? ` of ${clock(p.duration)}` : '')));
    progLine.hidden = false;
  });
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
  // Connected TVs come first: they can be woken and started from here even when nothing is open on them.
  let tvs = null;
  try { tvs = (await api('/api/tv')).tvs; } catch { /* the open devices below still work */ }
  // Started and not finished: Play carries on from there, with "Play from beginning" under it.
  const resume = resumeOf(t, await progressMap());
  const on = (tvs || []).filter((tv) => tv.enabled);
  const tvBlock = on.length ? h('div', { class: 'devices tvdevices' }, on.map((tv) => tvPlayRow(t, tv, resume)))
    : tvs ? h('p', { class: 'hint tvhint' }, tvs.length ? [h('a', { class: 'link', href: '#/tvs' }, 'Switch on a connected TV'), ' to wake it and play from here']
      : [h('a', { class: 'link', href: '#/tvs' }, 'Connect a TV'), ' to wake it and play from here']) : null;
  const panelBody = h('div', {});
  put(panel, tvBlock, panelBody);
  panel = panelBody;
  panel.replaceChildren(spinner());
  try {
    // A connected TV's app is also an open device in Remux: it is already listed above, so not again here.
    const shown = new Set(on.flatMap((tv) => [...(tv.own || []), ...(tv.others || []).map((o) => o.session)]));
    const devices = (await api('/api/devices')).devices.filter((d) => !shown.has(d.id));
    if (!devices.length && on.length) return panel.replaceChildren();
    if (!devices.length) return panel.replaceChildren(h('p', { class: 'hint' },
      'No controllable devices found. Open your player app (Moonfin or the web player) on the device, sign in, then try again.'),
      h('button', { onclick: () => showDevices(t, panel.parentNode) }, 'Refresh devices'));
    panel.replaceChildren(h('div', { class: 'devices' }, devices.map((d) => {
      const send = (b, state, fromStart) => async () => {
        b.disabled = true; state.textContent = 'Starting…';
        try {
          const r = await api('/api/play', { type: t.type, id: t.id, session_id: d.id, ...(fromStart ? { from_start: true } : {}) });
          state.textContent = r.confirmed ? 'Playing' : 'Sent';
          toast(r.confirmed ? `Playing on ${d.device}` : `Sent to ${d.device}, but it has not started. Make sure the app is open there.`, 5000);
        } catch (ex) { state.textContent = 'Failed'; toast(ex.message, 5000); }
        b.disabled = false;
      };
      const state = h('span', { class: 'dim' }, d.playing ? `Now playing ${d.playing}` : resume ? `Resume from ${resumeAt(resume)}` : 'Play here');
      const b = h('button', {}, h('span', {}, `${d.device} · ${d.client}` + (d.other ? ` (${d.user || 'someone else'})` : '')), state);
      b.onclick = send(b, state, false);
      if (!resume) return b;
      const state0 = h('span', { class: 'dim' });
      const b0 = h('button', { class: 'ghost fromstart' }, h('span', {}, 'Play from beginning'), state0);
      b0.onclick = send(b0, state0, true);
      return [b, b0];
    })));
  } catch (ex) { panel.replaceChildren(h('p', { class: 'hint' }, ex.message)); }
}

// ------------------------------------------------------------------ discover
// Page-level switches between two views of one page are links, so each view has its own address.
const pageTabs = (base, opts, cur) => h('div', { class: 'segmented' }, opts.map(([k, l]) =>
  h('a', { href: base + k, class: k === cur ? 'on' : '', 'aria-current': k === cur ? 'page' : null }, l)));
// Moods for Discover and Group watch: [label, key, section]. Section 0 is how it should feel, section 1 is what it is about.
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
// Only the moods most people reach for show at first; "Show more" brings the rest. A chosen one never hides.
const COMMON = new Set(['chill', 'laugh', 'feelgood', 'moving', 'romantic', 'edge', 'action', 'scare',
  'crime', 'mystery', 'sitcom', 'romcom', 'true', 'scifi', 'fantasy', 'adventure', 'hero', 'animated']);
const MAX_MOODS = 3;   // every mood must match, so more than a few leaves nothing
// The mood chips, in their two sections with "Show more". onChange runs after every tap.
function moodPicker(onChange) {
  const chosen = new Set();
  const count = h('span', { class: 'moodcount' });
  let all = false;
  const more = h('button', { type: 'button', class: 'ghost moodmore', onclick: () => { all = !all; paint(); } });
  const btns = MOODS.map(([label], i) => {
    const b = h('button', { type: 'button', class: 'chip', 'aria-pressed': 'false', onclick: () => {
      if (!chosen.has(i) && chosen.size >= MAX_MOODS) return;
      chosen.has(i) ? chosen.delete(i) : chosen.add(i); pressed(b, chosen.has(i)); paint(); onChange(); } }, label);
    return b;
  });
  const paint = () => {
    const full = chosen.size >= MAX_MOODS;
    btns.forEach((c, j) => { c.disabled = full && !chosen.has(j); c.hidden = !all && !COMMON.has(MOODS[j][1]) && !chosen.has(j); });
    count.textContent = chosen.size ? `${chosen.size} of ${MAX_MOODS} chosen` : `Choose up to ${MAX_MOODS}`;
    more.textContent = all ? 'Show fewer' : `Show more (${MOODS.length - COMMON.size} more)`; more.setAttribute('aria-expanded', String(all));
  };
  const el = h('div', {}, ['How it should feel', 'What it is about'].map((label, sec) => h('div', { class: 'field moodsec' }, h('span', {}, label),
    h('div', { class: 'chips' }, btns.filter((_, i) => MOODS[i][2] === sec)))), more);
  paint();
  return { el, count, chosen, keys: () => [...chosen].map((i) => MOODS[i][1]), names: () => [...chosen].map((i) => MOODS[i][0]),
    clear: () => { chosen.clear(); btns.forEach((b) => pressed(b, false)); paint(); },
    // Shows a saved choice (mood keys) without running onChange.
    set: (keys) => { chosen.clear(); (keys || []).forEach((k) => { const i = MOODS.findIndex((m) => m[1] === k); if (i >= 0 && chosen.size < MAX_MOODS) chosen.add(i); });
      btns.forEach((b, i) => pressed(b, chosen.has(i))); paint(); } };
}
const moodLabel = (k) => (MOODS.find((m) => m[1] === k) || [k])[0];
// Say plainly when mood results are not everything that was asked for.
const moodNote = (r, names) => r.thin && r.message ? h('p', { class: 'moodnote' }, r.message) : r.all || !names.length ? null : h('p', { class: 'moodnote' },
  r.exact ? `Only ${r.exact} title${r.exact === 1 ? ' is' : 's are'} all of: ${names.join(', ')}. ` : `Nothing is all of: ${names.join(', ')}. `,
  (r.dropped || []).length ? `The rest match everything except "${r.dropped[0]}".` : 'Try removing a mood.');
// Whether titles already seen may come back: left out, ranked a little lower, or ranked as normal.
// The personal choice is remembered on this device; Group watch remembers its own per party.
const REWATCH = [['none', 'None', 'Leave out what you have seen'], ['less', 'Fewer', 'Allow them, ranked a little lower'], ['any', 'Allow', 'Allow them, ranked as normal']];
const isRewatch = (v) => REWATCH.some(([k]) => k === v);
const myRewatch = () => { try { const v = localStorage.getItem('swiftrecs_rewatch'); return isRewatch(v) ? v : 'none'; } catch { return 'none'; } };
const keepRewatch = (v) => { try { localStorage.setItem('swiftrecs_rewatch', v); } catch { /* private mode */ } };
function rewatchSeg(chosen, onPick) {
  let cur = chosen;
  const hint = h('small', { class: 'hint' });
  const say = (k) => { hint.textContent = (REWATCH.find(([x]) => x === k) || REWATCH[0])[2]; };
  const seg = segmented('Rewatches', REWATCH.map(([k, l]) => [k, l]), cur, (k) => { if (k === cur) return; cur = k; say(k); onPick(k); });
  [...seg.children].forEach((b, i) => { b.title = REWATCH[i][2]; });
  say(cur);
  return h('div', { class: 'rewatch' }, h('span', { class: 'rewatchlabel', 'aria-hidden': 'true' }, 'Rewatches'), seg, hint);
}
// A quiet "Seen" (or "Seen by 2") at the end of a poster's line, for titles that came back although someone has seen them.
const subOf = (it) => [it.year, it.audio_note || (it.type === 'tv' ? 'Series' : 'Movie')].filter(Boolean).join(' · ');
const withSeen = (it, base) => {
  const s = it.seen_by > 0 ? `Seen by ${it.seen_by}` : it.seen ? 'Seen' : null;
  return s ? [base || subOf(it), ' · ', h('span', { class: 'seenmark' }, s)] : base;
};
const seenOpts = (it) => (it.seen ? { note: withSeen(it, null) } : {});
async function viewDiscover(mode = 'mood') {
  const results = h('div', {});
  const tabs = pageTabs('#/discover/', [['mood', 'By mood'], ['filter', 'By filters']], mode);
  const show = (items, note) => results.replaceChildren(note || '', items.length ? gridEl(items, seenOpts)
    : empty('Nothing matched', 'Try loosening it a little.'));
  let form, rewatch = myRewatch();
  if (mode === 'mood') {
    // Tap-to-build mood: every tap refreshes the results, ordered by the person's own taste.
    const year = new Date().getFullYear();
    const GROUPS = [
      ['What to watch', 'type', [['Anything', {}], ['A movie', { type: 'movie' }], ['A series', { type: 'tv' }]]],
      ['How long', 'len', [['Any length', {}], ['Short (under 100 min)', { runtime_max: 100, type: 'movie' }], ['Under 2 hours', { runtime_max: 120, type: 'movie' }], ['Long and epic', { runtime_min: 150, type: 'movie' }]]],
      ['From when', 'era', [['Any time', {}], ['Brand new', { year_from: year - 2 }], ['2010s', { year_from: 2010, year_to: 2019 }], ['2000s', { year_from: 2000, year_to: 2009 }], ['90s', { year_from: 1990, year_to: 1999 }], ['Classics', { year_to: 1989 }]]],
      ['What kind', 'kind', [['Best for me', {}], ['Crowd favourites', { min_votes: 1500 }], ['Hidden gems', { max_votes: 2500, min_rating: 6.8 }], ['Critically loved', { min_rating: 7.6, min_votes: 300 }]]],
    ];
    const pick = { type: 0, len: 0, era: 0, kind: 0, langs: { ...Object.fromEntries(Object.keys(ME.langs || {}).map((l) => [l, 1])) } };
    let seq = 0, timer;
    const run = () => { clearTimeout(timer); timer = setTimeout(async () => {
      const mine = ++seq;
      const f = { moods: moods.keys(), sort: 'for_you', rewatch,
        langs: Object.keys(pick.langs).filter((l) => pick.langs[l]) };
      for (const [, key, opts] of GROUPS) Object.assign(f, opts[pick[key]][1]);
      if (pick.type) Object.assign(f, GROUPS[0][2][pick.type][1]);   // an explicit movie/series choice wins over a length default
      results.replaceChildren(spinner());
      try {
        const r = await api('/api/moodpick', f);
        if (mine !== seq) return;
        show(r.items, moodNote(r, moods.names()));
      } catch (ex) { if (mine === seq) results.replaceChildren(empty('Could not load picks', ex.message)); }
    }, 250); };
    const single = (key, opts) => h('div', { class: 'chips small' }, opts.map(([label], i) => {
      const b = h('button', { type: 'button', class: 'chip', onclick: () => {
        pick[key] = i; [...b.parentNode.children].forEach((c, j) => pressed(c, j === i)); run(); } }, label);
      pressed(b, pick[key] === i);
      return b;
    }));
    const moods = moodPicker(run);
    const langChips = chipSet(Object.entries(CFG.languages), pick.langs, (v) => (v ? 0 : 1));
    langChips.classList.add('small'); langChips.addEventListener('click', run);
    form = h('div', { class: 'moodform' }, h('h2', {}, 'What are you in the mood for? ', moods.count), moods.el,
      rewatchSeg(rewatch, (k) => { rewatch = k; keepRewatch(k); run(); }),
      h('div', { class: 'moodgrid' }, GROUPS.map(([label, key, opts]) => h('div', { class: 'field' }, h('span', {}, label), single(key, opts))),
        h('div', { class: 'field' }, h('span', {}, 'Language'), langChips)),
      h('p', { class: 'hint' }, 'Every mood you tap has to match, so more moods means fewer, more specific results. They are ordered by your taste.'));
    setTimeout(run, 0);
  } else {
    const f = { type: '', genres: {}, langs: {}, match: 'any', sort: 'for_you', rewatch };
    let ran = false;   // a change of rewatches reruns the search only once there are results to redo
    const sel = (key, opts) => { const s = h('select', { onchange: () => (f[key] = s.value) }, opts.map(([v, l]) => h('option', { value: v }, l))); return s; };
    const num = (key, ph) => { const i = h('input', { type: 'number', placeholder: ph, min: 1900, max: 2100, oninput: () => (f[key] = i.value) }); return i; };
    // A label only around a single input; a group of chips gets a plain box (a label would make its text press the first chip).
    const field = (label, ...c) => h(c.length === 1 && c[0].tagName !== 'DIV' ? 'label' : 'div', { class: 'field' }, h('span', {}, label), c);
    const again = rewatchSeg(rewatch, (k) => { f.rewatch = k; keepRewatch(k); if (ran) form.requestSubmit(); });
    form = h('form', { class: 'statcard filters', onsubmit: async (e) => {
      e.preventDefault(); ran = true;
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
      h('div', { class: 'inline formend' }, again, h('button', { class: 'primary', type: 'submit' }, 'Show results')));
  }
  shell(h('div', { class: 'pad' }, h('h1', { class: 'pagetitle' }, 'Discover'), tabs, form, results));
}

// ------------------------------------------------------------------ release tracker
// Every new and upcoming film (or series premiere) in the person's languages, small ones included, by week.
// Tracking a title puts it on the watchlist, so it stays here whatever the filters and shows up when it lands.
const REL = { window: 'released', type: 'movie', size: 'notable', sort: 'score', tracked: 0, langs: null };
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
  // One page: this week first, then back through the last weeks, then what is still to come. Two links jump between
  // the halves. (The server still answers per window; the two answers are put together here.)
  const jump = (id) => () => { const el = document.getElementById(id); if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' }); };
  const tabs = h('div', { class: 'chips small reljump' }, h('button', { type: 'button', class: 'chip', onclick: jump('rel-now') }, 'This week and before'),
    h('button', { type: 'button', class: 'chip', onclick: jump('rel-soon') }, 'Coming up'));
  let seq = 0;
  const render = (r) => {
    const langs = r.langs.map(langName).join(', ');
    const what = { movie: 'movies', tv: 'series premieres', both: 'movies and series premieres' }[r.type] || 'movies';
    const intro = h('p', { class: 'dim relintro' }, REL.tracked
      ? `${r.count} tracked title${r.count === 1 ? '' : 's'}, from the last 45 days and the next 90.`
      : `${r.count} ${what} in ${langs}, from the last 45 days and the next 90${r.size === 'all' ? ', small ones included' : ''}.`
        + (r.tracked_count ? ` ${r.tracked_count} tracked.` : ''));
    const note = r.partial.length ? h('p', { class: 'moodnote' }, r.partial.map((p) =>
      `${langName(p.lang)} has ${p.total.toLocaleString()} ${p.type === 'tv' ? 'series' : 'movies'} in this window, more than can be listed. Shown: the latest, plus the most visited. `).join(''),
      'Choose "Notable only" for a shorter list.') : null;
    let soon = false;
    const weeks = r.groups.flatMap((g, n) => {
      const grid = h('div', { class: 'grid' }, g.items.slice(0, REL_WEEK).map(relCard));
      const more = g.items.length > REL_WEEK ? h('div', { class: 'centerline' }, h('button', { type: 'button', onclick: (e) => {
        grid.append(...g.items.slice(REL_WEEK).map(relCard)); e.currentTarget.parentNode.remove(); } }, `Show all ${g.items.length}`)) : null;
      const sec = h('section', { class: 'relweek', id: n === 0 ? 'rel-now' : null }, h('h2', { class: 'section' }, g.label, h('small', {}, `${g.items.length} title${g.items.length === 1 ? '' : 's'}`)), grid, more);
      if (g.ahead && !soon) { soon = true; return [h('h2', { class: 'relsoon', id: 'rel-soon' }, 'Coming up'), sec]; }
      return [sec];
    });
    tabs.hidden = !soon || weeks.length < 3;
    put(results, intro, note, weeks.length ? weeks : empty(REL.tracked ? 'Nothing tracked here yet' : 'Nothing found',
      REL.tracked ? 'Use Track on any title to follow it until it comes out.' : 'Try another language or type.'));
  };
  const load = async () => {
    const mine = ++seq;
    put(results, spinner());
    const q = (window) => new URLSearchParams({ window, type: REL.type, size: REL.size, sort: REL.sort, tracked: String(REL.tracked),
      langs: Object.keys(REL.langs).filter((l) => REL.langs[l]).join(',') });
    try {
      const [past, next] = await Promise.all([api('/api/releases?' + q('released')), api('/api/releases?' + q('upcoming'))]);
      // This week has titles from both answers: those already out, then those out later this week.
      const groups = past.groups.map((g) => ({ ...g, items: [...g.items] }));
      const first = next.groups[0] && groups.find((g) => g.key === next.groups[0].key);
      if (first) first.items.push(...next.groups[0].items);
      const ahead = next.groups.slice(first ? 1 : 0).map((g) => ({ ...g, ahead: true }));
      // Nothing out yet this week: the week still leads the page, with what it will bring.
      if (!first && ahead[0] && ahead[0].label === 'This week') groups.unshift({ ...ahead.shift(), ahead: false });
      const r = { ...past, groups: [...groups, ...ahead], count: past.count + next.count, tracked_count: past.tracked_count + next.tracked_count, partial: [...past.partial, ...next.partial] };
      if (mine === seq) { render(r); if (win === 'upcoming') { win = null; jump('rel-soon')(); } }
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
    const send = e.currentTarget.querySelector('button');
    if (send.disabled) return;
    send.disabled = true;
    try { const r = await api('/api/catalogs/lists', { url: url.value }); toast(`List added with ${r.count} titles`); route(true); }
    catch (ex) { toast(ex.message, 5000); }
    finally { send.disabled = false; }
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
  const bio = fold(h('p', { class: 'overview bio' }, p.bio || 'No biography available.'), 3);
  const facts = [p.known_for, p.born ? `Born ${day(p.born)}` : null, p.died ? `Died ${day(p.died)}` : null, p.place].filter(Boolean);
  paint();
  main.replaceChildren(h('div', { class: 'pad personpage' },
    h('div', { class: 'personhead' }, p.photo ? h('img', { src: IMG + 'h632' + p.photo, alt: '' }) : h('div', { class: 'nophoto' }, p.name[0]),
      h('div', { class: 'info' }, h('h1', {}, p.name), h('div', { class: 'facts' }, facts.map((f) => h('span', {}, f))), bio,
        null)),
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
      h('button', { onclick: () => go('#/preferences') }, 'Edit preferences'), h('button', { onclick: () => { HOME_REFRESH = true; go('#/home'); } }, 'Rebuild my picks')),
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
  const count = h('p', { class: 'dim' }, items.length ? `${items.length} title${items.length === 1 ? '' : 's'} saved for later. Titles you added here leave the list when you mark them watched or not for you; titles from your Remux watchlist stay until you remove them in Remux.` : '');
  main.replaceChildren(h('div', { class: 'pad' }, h('h1', { class: 'pagetitle' }, 'Watchlist'), count,
    items.length ? byType(items, (it) => ({ wanted: true, locked: it.from === 'Remux', note: [it.year, it.from === 'Remux' ? 'from Remux' : `added ${monthYear(it.added)}`, it.state].filter(Boolean).join(' · ') }))
      : empty('Your watchlist is empty', 'Use the bookmark on any poster, or "Add to watchlist" on a title page.')));
}

// ------------------------------------------------------------------ group watch
// A few people choosing together. Each joins with an invite link; the server scores titles for whoever is watching
// tonight and says how well each suits each of them, never what anyone has watched or rated.
const groupLink = (code) => location.origin + location.pathname + '#/group/join/' + code;
const initial = (name) => ((name || '').trim()[0] || '?').toUpperCase();
const andList = (a) => (a.length < 2 ? a.join('') : `${a.slice(0, -1).join(', ')} and ${a[a.length - 1]}`);
const partyFaces = (names) => h('span', { class: 'partyfaces', 'aria-hidden': 'true' }, names.map((n) => h('span', { class: 'avatar sm', title: n }, initial(n))));
// A party has 2 to 8 seats. A server that does not say yet gets four, or one per person if more have joined.
const MAX_SEATS = 8;
const seatsOf = (p) => { const n = (p.members || []).length; return Math.max(p.seats > 0 ? p.seats : 4, n); };
const PLUS = 'M12 5v14M5 12h14';
const VETO_TITLE = "Removes it from this party's picks. Your own history and ratings do not change.";
const LINK = 'M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1';
// The day a temporary member's taste was taken, short ("3 Dec"); a server that does not say gets plain words.
const addedOn = (ts, me) => (ts > 100000 ? new Date(ts * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short' }) : me ? 'when you were added' : 'when they were added');
// A link to copy, as on the catalog card: where the clipboard is not allowed, Copy selects the link instead.
const copyLine = (url, label) => {
  const link = h('input', { type: 'text', readonly: true, value: url, 'aria-label': label, onclick: (e) => e.target.select() });
  return h('div', { class: 'copyline' }, link, h('button', { type: 'button', onclick: async () => {
    try { await navigator.clipboard.writeText(link.value); toast('Link copied'); } catch { link.select(); } } }, 'Copy'));
};
// Asks for a yes in place rather than in a window: the box holds the question, the action and Cancel until one is pressed.
function askInline(box, text, okLabel, run) {
  const before = [...box.childNodes];
  const ok = h('button', { type: 'button', class: 'primary', onclick: async () => {
    ok.disabled = true; try { await run(); } catch (ex) { toast(ex.message, 5000); ok.disabled = false; } } }, okLabel);
  const cancel = h('button', { type: 'button', class: 'ghost', onclick: () => { box.replaceChildren(...before); box.querySelector('button')?.focus(); } }, 'Cancel');
  box.replaceChildren(h('div', { class: 'askline', role: 'group' }, h('span', {}, text), ok, cancel));
  cancel.focus();
}
// How well a title suits each person watching: one small initial per person, tinted by how much they would like it.
// Pressing the line opens a small card with the names, the words and why the title was picked.
const FIT_WORD = { love: 'Loves it', like: 'Likes it', ok: 'Fine with it', no: 'Not for them' };
const fitLevel = (f) => (FIT_WORD[f.level] ? f.level : 'ok');
let FITPOP = null;
const closeFitPop = () => { const p = FITPOP; if (!p) return null; FITPOP = null; p.pop.remove(); p.btn.setAttribute('aria-expanded', 'false'); return p.btn; };
function fitPop(btn, it, fits, acts) {
  if (closeFitPop() === btn) return;
  const reasons = Array.isArray(it.reasons) ? it.reasons.filter(Boolean).slice(0, 3) : [];
  const pop = h('div', { class: 'fitpop', role: 'dialog', 'aria-label': `How ${it.title} suits each of you`, tabindex: '-1' }, h('b', {}, it.title),
    it.works_line || it.tag ? h('small', { class: 'hint' }, it.works_line || it.tag) : null,
    fits.length ? h('ul', {}, fits.map((f) => h('li', {}, h('span', { class: 'fit l-' + fitLevel(f), 'aria-hidden': 'true' }, initial(f.name)),
      h('span', { class: 'nm' }, f.name), h('small', {}, FIT_WORD[fitLevel(f)])))) : null,
    it.mood_line ? h('p', { class: 'fitmood' }, it.mood_line) : null,
    reasons.length ? h('ul', { class: 'fitreasons', 'aria-label': 'Why it was picked' }, reasons.map((r) => h('li', {}, r))) : it.why ? h('p', {}, it.why) : null,
    votesOf(it) ? h('p', {}, votesLine(it, true)) : null,
    it.seen_by ? h('p', { class: 'hint' }, `${it.seen_by} of you ${it.seen_by === 1 ? 'has' : 'have'} seen it`) : null,
    acts ? acts() : null);
  document.body.append(pop);
  const r = btn.getBoundingClientRect();
  let top = r.bottom + 6;
  if (top + pop.offsetHeight > innerHeight - 8) top = Math.max(8, r.top - pop.offsetHeight - 6);
  pop.style.left = Math.max(8, Math.min(r.left, innerWidth - pop.offsetWidth - 8)) + 'px'; pop.style.top = top + 'px';
  btn.setAttribute('aria-expanded', 'true'); FITPOP = { pop, btn };
  pop.focus({ preventScroll: true });
}
document.addEventListener('click', (e) => { if (FITPOP && !FITPOP.pop.contains(e.target) && !FITPOP.btn.contains(e.target)) closeFitPop(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && FITPOP) closeFitPop().focus(); });
['scroll', 'resize', 'hashchange'].forEach((ev) => window.addEventListener(ev, () => closeFitPop(), { passive: true, capture: true }));
// What the others said in "Your say": { want: [names], pass: [names] }. Short on the poster ("Sam and 2 others want this"),
// every name in the small card. (`votes` on a card is the rating count from TMDB, not this.)
const votesOf = (it) => {
  const v = it && it.party_votes;
  if (!v || typeof v !== 'object') return null;
  const want = Array.isArray(v.want) ? v.want : [], pass = Array.isArray(v.pass) ? v.pass : [];
  return want.length || pass.length ? { want, pass } : null;
};
function votesLine(it, full) {
  const v = votesOf(it);
  if (!v) return '';
  const few = (a) => (full || a.length <= 2 ? andList(a) : `${a[0]} and ${a.length - 1} others`);
  return [v.want.length ? `${few(v.want)} ${v.want.length === 1 ? 'wants' : 'want'} this` : '',
    v.pass.length ? `${few(v.pass)} passed` : ''].filter(Boolean).join(full ? '. ' : ', ') + (full ? '.' : '');
}
// `acts`, on a party's picks, adds the party-only votes to the small card (and the line shows even with nothing else to say).
function fitLine(it, present, acts) {
  let fits = (it && it.fits) || [];
  if (present && fits.some((f) => present.has(f.id))) fits = fits.filter((f) => present.has(f.id));
  const said = votesLine(it) || (!fits.length && acts ? 'Your say' : '');
  if (!fits.length && !said) return null;
  const b = h('button', { type: 'button', class: 'fits', 'aria-expanded': 'false', 'aria-haspopup': 'dialog',
    'aria-label': [fits.length ? `How ${it.title} suits each of you: ${fits.map((f) => `${f.name}, ${FIT_WORD[fitLevel(f)].toLowerCase()}`).join('; ')}` : `${it.title}`,
      said].filter(Boolean).join('. '),
    onclick: () => fitPop(b, it, fits, acts) },
    fits.map((f) => h('span', { class: 'fit l-' + fitLevel(f), title: `${f.name}: ${FIT_WORD[fitLevel(f)]}` }, initial(f.name))),
    said ? h('small', { class: 'fitvote' }, said) : null);
  return b;
}
// Posters in a party: the match as the badge, who it works for ("Works for 3 of 4") or else the tag ("Safe bet") as the
// line under the title, and the line of fits.
const groupOpts = (it) => { const note = withSeen(it, it.works_line || it.tag || null);
  // No personal quick buttons (watchlist, watched, not for me) on a party card: those change your own profile.
  return it.match == null ? { note, quick: false } : { quick: false, badge: `${Math.round(it.match)}%`, note, label: `Open ${it.title}, a ${Math.round(it.match)}% match for the party` }; };
const withFits = (root, present, acts) => {
  root.querySelectorAll('.card').forEach((c) => { const line = fitLine(c._it, present, acts && (() => acts(c._it, c))); if (line) c.querySelector('.name').after(line); });
  return root;
};
async function viewGroupList() {
  const main = shell(spinner());
  const { parties } = await api('/api/party');
  if (!main.isConnected) return;
  const partyCard = (p) => h('section', { class: 'statcard partycard' }, h('header', {}, h('h3', {}, p.name),
      p.owner ? h('span', {}, 'You are the host') : p.temp ? h('span', {}, 'Added by the host · temporary') : null),
    h('div', { class: 'partywho' }, partyFaces(p.members.map((m) => m.name)),
      h('small', {}, andList([...p.members].sort((x, y) => !!y.me - !!x.me).map((m) => (m.me ? 'You' : m.name))))),
    h('div', { class: 'actions partycardend' }, h('span', { class: 'hint' }, `${p.members.length} of ${seatsOf(p)} seats`),
      h('button', { type: 'button', 'aria-label': `Open ${p.name}`, onclick: () => go('#/group/' + encodeURIComponent(p.id)) }, 'Open')));
  const list = h('div', { class: 'partylist' });
  const paintList = () => put(list, parties.length ? parties.map(partyCard) : empty('No parties yet', 'Start one, then send the invite link to each person you watch with.'));
  const made = h('div', {});      // the invite link of a party just started
  const form = h('div', {});
  const newBtn = h('button', { type: 'button', class: 'primary', onclick: () => {
    const name = h('input', { type: 'text', maxlength: 60, placeholder: 'For example, Friday film night', 'aria-label': 'Party name', autocomplete: 'off' });
    const save = h('button', { type: 'submit', class: 'primary' }, 'Create');
    const err = h('div', { class: 'err', role: 'alert' });
    const close = () => { put(form); newBtn.hidden = false; newBtn.focus(); };
    put(form, h('form', { class: 'statcard narrow', onsubmit: async (e) => {
      e.preventDefault();
      if (!name.value.trim()) return name.focus();
      save.disabled = true; err.textContent = '';
      try {
        const p = await api('/api/party', { name: name.value.trim() });
        parties.unshift(p); paintList(); put(form); newBtn.hidden = false;
        put(made, cardBox(`Invite people to ${p.name}`, 'Send this link to each person you want in the party. They see who is in it before they join.',
          p.code ? copyLine(groupLink(p.code), 'Invite link') : null,
          h('div', { class: 'actions' }, h('button', { type: 'button', onclick: () => go('#/group/' + encodeURIComponent(p.id)) }, 'Open party'))));
        made.querySelector('input')?.focus();
      } catch (ex) { err.textContent = ex.message; save.disabled = false; }
    } }, h('header', {}, h('h3', {}, 'Start a party')), h('div', { class: 'copyline plain' }, name, save, h('button', { type: 'button', class: 'ghost', onclick: close }, 'Cancel')), err));
    newBtn.hidden = true; put(made); name.focus();
  } }, 'Start a party');
  paintList();
  put(main, h('div', { class: 'pad partypage' },
    h('div', { class: 'partyhead' }, h('h1', { class: 'pagetitle' }, 'Group watch'), newBtn),
    h('p', { class: 'dim partyintro' }, 'Pick something everyone will enjoy. Each person joins with an invite link, and nobody sees anyone else\'s history or ratings.'),
    form, made, list));
}
async function viewGroupJoin(code) {
  const main = shell(spinner());
  const back = () => h('div', { class: 'actions partyback' }, h('button', { type: 'button', onclick: () => go('#/group') }, 'Go to Group watch'));
  let inv;
  try { inv = code ? await api('/api/party/invite/' + encodeURIComponent(code)) : null; }
  catch (ex) { if (main.isConnected) put(main, h('div', { class: 'pad' }, empty('This invite link does not work', ex.message), back())); return; }
  if (!main.isConnected) return;
  if (!inv) return put(main, h('div', { class: 'pad' }, empty('This invite link does not work', 'Ask whoever sent it for a new one.'), back()));
  if (inv.member) return location.replace('#/group/' + encodeURIComponent(inv.id));
  const names = (inv.members || []).map((m) => (typeof m === 'string' ? m : m && m.name) || '');
  const seats = Math.max(inv.seats > 0 ? inv.seats : 4, names.length);
  const full = !!inv.full;
  const err = h('div', { class: 'err', role: 'alert' });
  const join = h('button', { type: 'button', class: 'primary', disabled: full, onclick: async () => {
    join.disabled = true; err.textContent = '';
    try { const p = await api('/api/party/join', { code }); toast(`You joined ${p.name}`); location.replace('#/group/' + encodeURIComponent(p.id)); }
    catch (ex) { err.textContent = ex.message; join.disabled = false; }
  } }, 'Join party');
  const notNow = h('button', { type: 'button', class: 'ghost', onclick: () => go('#/group') }, full ? 'Go to Group watch' : 'Not now');
  put(main, h('div', { class: 'pad' }, h('section', { class: 'statcard partyjoin', 'aria-labelledby': 'join-title' },
    h('span', { class: 'hint' }, 'Group watch invite'), h('h1', { id: 'join-title' }, inv.name),
    inv.owner_name ? h('p', {}, `${inv.owner_name} is the host.`) : null,
    names.length ? h('div', { class: 'partywho' }, partyFaces(names), h('small', {}, `In it: ${andList(names)}`)) : null,
    h('p', { class: 'hint' }, `${names.length} of ${seats} seats taken`),
    full ? h('p', { class: 'moodnote' }, 'All seats are taken. Ask the host to add a seat.')
      : h('p', { class: 'dim' }, 'People in this party will see how well each title suits you. They will not see what you have watched or rated.'),
    err, h('div', { class: 'actions' }, join, notNow))));
  (full ? notNow : join).focus();
}
// The open party page asks the server every 15 seconds whether anything changed; this stops it.
let GROUPPOLL = null;
async function viewGroup(id) {
  if (GROUPPOLL) GROUPPOLL();
  const main = shell(spinner());
  const path = '/api/party/' + encodeURIComponent(id);
  let party = await api(path);
  if (!main.isConnected) return;
  // Who is watching tonight and the rewatch choice are remembered per party on this device. At least two must be watching.
  const KEY = 'swiftrecs_group_' + id;
  const st = { type: 'all', rewatch: 'none', present: new Set(), tab: 'picks' };
  const fixPresent = () => {
    const ids = party.members.map((m) => m.id);
    [...st.present].forEach((x) => { if (!ids.includes(x)) st.present.delete(x); });
    if (st.present.size < 2) ids.forEach((x) => st.present.add(x));
  };
  try {   // a list of who is watching (as saved before), or { present, rewatch }
    const saved = JSON.parse(localStorage.getItem(KEY) || '[]');
    (Array.isArray(saved) ? saved : Array.isArray(saved && saved.present) ? saved.present : []).forEach((x) => st.present.add(x));
    if (saved && isRewatch(saved.rewatch)) st.rewatch = saved.rewatch;
  } catch { /* none saved */ }
  fixPresent();
  const remember = () => { try { localStorage.setItem(KEY, JSON.stringify({ present: [...st.present], rewatch: st.rewatch })); } catch { /* private mode */ } };
  const forget = () => { try { localStorage.removeItem(KEY); } catch { /* private mode */ } };
  let seq = 0, timer;
  let picksStale = false, sayStale = true;   // each tab reloads the next time it is shown
  const later = () => { clearTimeout(timer); timer = setTimeout(load, 300); };   // taps in quick succession make one request
  const picksChanged = () => { if (st.tab === 'picks') later(); else picksStale = true; };
  const isHost = (m) => (m.host != null ? !!m.host : !!(m.me && party.owner));
  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

  const title = h('h1', { class: 'pagetitle' }, party.name);
  const manage = h('div', { class: 'partymanage', id: 'party-manage', hidden: true });
  const manageBtn = h('button', { type: 'button', class: 'ghost disclose', 'aria-expanded': 'false', 'aria-controls': 'party-manage', onclick: () => {
    manage.hidden = !manage.hidden; manageBtn.setAttribute('aria-expanded', String(!manage.hidden)); if (!manage.hidden) { paintManage(); unfold(manage); } } }, 'Manage', icon(IC.chevron));

  // The lobby: one place per seat. A person's seat says whether they are watching tonight; an empty one is for inviting someone.
  const seats = h('div', { class: 'seats', role: 'list', 'aria-label': 'Seats' });
  const seatNote = h('p', { class: 'hint seatnote' });
  const inviteBox = h('div', { class: 'seatinvite' });   // the link to copy by hand where the clipboard is not allowed
  const addSeat = h('button', { type: 'button', class: 'ghost seatadd', onclick: () => setSeats(seatsOf(party) + 1, addSeat) }, icon(PLUS), 'Add a seat');
  const setSeats = async (n, btn) => {
    btn.disabled = true;
    const was = seatsOf(party);
    try { party = await api(path, { seats: n }); } catch (ex) { btn.disabled = false; return toast(ex.message, 5000); }
    paintSeats();
    const now = seatsOf(party);
    toast(now === was ? 'The seats did not change. Try again in a moment.' : now > was ? 'Seat added' : 'Seat removed');
    (addSeat.hidden ? seats.querySelector('.seat.open button') : addSeat)?.focus();
  };
  const invite = async () => {
    put(chooser);
    if (!party.code) return put(inviteBox, h('p', { class: 'hint' }, 'There is no invite link at the moment. Make a new one in Manage.'));
    const url = groupLink(party.code);
    try { await navigator.clipboard.writeText(url); put(inviteBox); toast('Invite link copied'); }
    catch { put(inviteBox, copyLine(url, 'Invite link')); const i = inviteBox.querySelector('input'); i.focus(); i.select(); }
  };
  // Someone the host sat in without an invite is "temporary": their taste stays as it was when they were added until they join.
  const tempLine = (m) => m.me ? `Using your history from ${addedOn(m.added, true)}. Sign in and join to bring it up to date; the host cannot do it for you.`
    : `Using their history from ${addedOn(m.added)}. Only they can bring it up to date, by signing in and joining; the host cannot do it for them.`;
  const seatOf = (m) => {
    const pick = party.members.length >= 2;     // with one person there is no one to leave out
    const here = !pick || st.present.has(m.id);
    const small = [m.me ? 'You' : null, m.temp ? 'Temporary' : null, m.votes > 0 ? plural(m.votes, 'vote') : null, here ? null : 'Not tonight'].filter(Boolean).join(' · ');
    const kids = [h('span', { class: 'avatar sm', 'aria-hidden': 'true' }, initial(m.name)),
      h('span', { class: 'seatwho' }, h('b', {}, h('span', { class: 'seatname' }, m.name), isHost(m) ? h('span', { class: 'seattag' }, 'Host') : null),
        small ? h('small', {}, small) : null)];
    const about = [m.temp ? tempLine(m) : null, pick ? (here ? 'Watching tonight. Press to change.' : 'Not watching tonight. Press to change.') : null].filter(Boolean).join(' ') || null;
    const inner = pick ? h('button', { type: 'button', class: 'seatmain', 'data-id': String(m.id), 'aria-pressed': String(here), title: about, onclick: () => {
        if (here && st.present.size <= 2) return toast('At least two of you need to be watching');
        here ? st.present.delete(m.id) : st.present.add(m.id);
        remember(); paintSeats(); [...seats.querySelectorAll('.seatmain[data-id]')].find((b) => b.dataset.id === String(m.id))?.focus(); picksChanged(); } }, kids)
      : h('div', { class: 'seatmain', title: about }, kids);
    // The host can send a temporary person the invite link straight from their seat.
    const send = m.temp && party.owner && !m.me ? h('button', { type: 'button', class: 'seatx', 'aria-label': `Copy invite link for ${m.name}`, title: 'Copy invite link',
      onclick: invite }, icon(LINK)) : null;
    return h('div', { class: 'seat' + (here ? '' : ' off') + (m.temp ? ' temp' : '') + (send ? ' withx' : ''), role: 'listitem' }, inner, send);
  };
  // Add someone: a small chooser of the people on this server who are not in the party yet.
  let canAdd = true;
  const chooser = h('div', { class: 'seatchooser', role: 'group', 'aria-label': 'Add someone to a seat' });
  const closeChooser = (focus) => { put(chooser); if (focus) (seats.querySelector('.seatadd2') || addSeat)?.focus(); };
  chooser.addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.stopPropagation(); closeChooser(true); } });
  const openChooser = async () => {
    put(inviteBox);
    put(chooser, h('section', { class: 'statcard' }, spinner()));
    let people;
    try { ({ people } = await api(path + '/people')); }
    catch (ex) { canAdd = false; closeChooser(); paintSeats(); if (!/not found/i.test(ex.message)) toast(ex.message, 5000); return; }
    if (!chooser.isConnected) return;
    const cancel = h('button', { type: 'button', class: 'ghost', onclick: () => closeChooser(true) }, people && people.length ? 'Cancel' : 'Close');
    put(chooser, h('section', { class: 'statcard' }, h('header', {}, h('h3', {}, 'Add someone')),
      people && people.length ? [
        h('p', { class: 'hint' }, 'They sit in as temporary, with their history as it is today. Only they can bring it up to date, by signing in and joining.'),
        h('div', { class: 'chips small' }, people.map((p) => {
          const b = h('button', { type: 'button', class: 'chip', onclick: async () => {
            chooser.querySelectorAll('button').forEach((x) => (x.disabled = true));
            const before = new Set(party.members.map((m) => m.id));
            try { party = await api(path, { add: p.id }); }
            catch (ex) { chooser.querySelectorAll('button').forEach((x) => (x.disabled = false)); return toast(ex.message, 5000); }
            party.members.forEach((m) => { if (!before.has(m.id)) st.present.add(m.id); });   // someone just sat in is watching tonight
            fixPresent(); remember(); closeChooser(); paintSeats(); sayStale = true; picksChanged();
            toast(`${p.name} added to the party`);
            (seats.querySelector('.seatadd2') || addSeat).focus();
          } }, p.name);
          return b;
        }))]
        : h('p', { class: 'hint' }, 'Everyone on this server is already here.'),
      h('div', { class: 'actions' }, cancel)));
    (chooser.querySelector('.chip') || cancel).focus();
  };
  const openSeat = (last) => {
    const ring = h('span', { class: 'avatar sm seatring', 'aria-hidden': 'true' }, party.owner ? icon(PLUS) : null);
    if (!party.owner) return h('div', { class: 'seat open', role: 'listitem' }, h('div', { class: 'seatmain' }, ring, h('span', { class: 'seatwho' }, h('b', {}, 'Open seat'))));
    const n = seatsOf(party);
    const drop = last && n - 1 >= Math.max(2, party.members.length) ? h('button', { type: 'button', class: 'seatx', 'aria-label': 'Remove this empty seat',
      title: 'Remove this empty seat', onclick: () => setSeats(n - 1, drop) }, icon(IC.x)) : null;
    // Two ways to fill it: copy the invite link, or sit someone from this server in straight away.
    return h('div', { class: 'seat open' + (drop ? ' withx' : ''), role: 'listitem' },
      h('div', { class: 'seatmain' }, ring, h('span', { class: 'seatacts' },
        h('button', { type: 'button', class: 'seatlink', title: 'Copy the invite link', onclick: invite }, 'Invite'),
        canAdd ? h('button', { type: 'button', class: 'seatlink seatadd2', 'aria-haspopup': 'true', onclick: openChooser }, 'Add someone') : null)), drop);
  };
  const paintSeats = () => {
    const n = seatsOf(party), open = Math.max(0, n - party.members.length);
    put(seats, party.members.map(seatOf), Array.from({ length: open }, (_, i) => openSeat(i === open - 1)));
    addSeat.hidden = !party.owner || n >= MAX_SEATS; addSeat.disabled = false;
    if (!open) put(chooser);
    seatNote.textContent = `${party.members.length} of ${n} seats taken.` + (party.members.length >= 2 ? ' Press a person to say whether they are watching tonight.' : '');
    // Everyone sees, in words, whose taste is out of date.
    put(tempNote, party.members.filter((m) => m.temp && !m.me).map((m) => h('p', { class: 'hint' }, `${m.name} is temporary. ${tempLine(m)}`)));
  };
  const tempNote = h('div', { class: 'seattemps' });
  // When I am the temporary one: say so, and offer to join properly (or leave).
  const host = () => (party.members.find(isHost) || {}).name || 'The host';
  const joinPrompt = () => {
    const me = party.members.find((m) => m.me) || {};
    const end = h('div', { class: 'actions' });
    const join = h('button', { type: 'button', class: 'primary', onclick: async () => {
      join.disabled = true;
      try { await api(path + '/accept', {}); } catch (ex) { join.disabled = false; return toast(ex.message, 5000); }
      toast(`You joined ${party.name}`); viewGroup(id);
    } }, 'Join');
    put(end, join, h('button', { type: 'button', class: 'ghost', onclick: () => askInline(end, 'Leave this party?', 'Leave party', async () => {
      await api(path + '/leave', {}); forget(); toast(`You left ${party.name}`); go('#/group'); }) }, 'Leave'));
    return h('section', { class: 'statcard partynotice' },
      h('p', {}, `${host()} added you to this party. Your picks here use your history from ${addedOn(me.added, true)}. Join to keep it up to date and to have your say. Only you can do this; the host cannot do it for you.`), end);
  };

  // Picks: who is watching, films or series, rewatches and moods shape the rows.
  const typeSeg = segmented('What to watch', [['all', 'All'], ['movie', 'Films'], ['tv', 'Series']], st.type, (k) => { st.type = k; sayStale = true; load(); });
  const again = rewatchSeg(st.rewatch, (k) => { st.rewatch = k; remember(); sayStale = true; load(); });
  // Mood: the moods are kept by the server, per person. Either the host picks the mood for everyone, or each person picks
  // their own and the picks blend them. Any mood that applies swaps the rows for one grid of titles that fit it.
  // An older server keeps no moods: then the chips are this device's alone, as before (moodLive false).
  const moodLive = !!(party.mood && typeof party.mood === 'object');
  const moodBox = h('div', { class: 'partymood', id: 'party-moods', hidden: true });
  const moodBtn = h('button', { type: 'button', class: 'ghost disclose', 'aria-expanded': 'false', 'aria-controls': 'party-moods', onclick: () => {
    moodBox.hidden = !moodBox.hidden; moodBtn.setAttribute('aria-expanded', String(!moodBox.hidden)); unfold(moodBox); } });
  const meOf = () => party.members.find((m) => m.me) || {};
  const moodMode = () => (party.mood && party.mood.mode === 'each' ? 'each' : 'host');
  const moodsOf = (mid) => { const e = ((party.mood && party.mood.moods) || []).find((x) => x && x.id === mid); return e && Array.isArray(e.moods) ? e.moods : []; };
  const hostId = () => (party.members.find(isHost) || {}).id;
  const iChoose = () => !party.temp && (moodMode() === 'each' || !!party.owner);
  const moodActive = () => (moodMode() === 'host' ? moodsOf(hostId()).length > 0 : party.members.some((m) => moodsOf(m.id).length > 0));
  const othersMoods = () => moodMode() === 'each' && party.members.some((m) => !m.me && moodsOf(m.id).length > 0);
  // What I chose, shown at once; the server hears it a moment later (taps in quick succession make one request).
  let moodTimer = null, moodSaving = false, moodPending = null;
  const setLocalMine = (keys) => {
    if (!party.mood) return;
    const me = meOf(), list = Array.isArray(party.mood.moods) ? party.mood.moods : (party.mood.moods = []);
    const e = list.find((x) => x && x.id === me.id);
    if (e) e.moods = keys; else list.push({ id: me.id, name: me.name, moods: keys });
  };
  const saveMoods = (keys, now) => {
    clearTimeout(moodTimer); moodPending = keys;
    const run = async () => {
      moodTimer = null; moodSaving = true;
      const sent = moodPending;
      try {
        const p = await api(path + '/mood', { moods: sent });
        adopt(p);
        if (moodTimer) setLocalMine(moodPending);   // a newer choice is on its way: keep showing it
      } catch (ex) {   // not saved: show what the server has
        toast(ex.message, 5000);
        try { adopt(await api(path)); } catch { /* the next check catches up */ }
        if (!moodTimer) panels.forEach((q) => { if (q.picker) q.picker.set(moodsOf(meOf().id)); });
      }
      moodSaving = false;
      if (!moodTimer) { moodPending = null; refreshMoods(); picksChanged(); }
    };
    if (now) return run();
    moodTimer = setTimeout(run, 600);
  };
  // Who chose what, in words: "Sam: Chill and easy, Feel-good · Alex: not chosen yet".
  const whoEl = () => h('ul', { class: 'moodwho', 'aria-label': 'Who chose which mood' }, party.members.map((m) => {
    const k = moodsOf(m.id);
    return h('li', {}, h('b', {}, m.me ? 'You' : m.name), ': ', k.length ? k.map(moodLabel).join(', ') : h('span', { class: 'dim' }, 'not chosen yet'));
  }));
  const hostLine = () => {
    const k = moodsOf(hostId());
    return h('p', { class: 'partymoodline' }, `${host()} is choosing the mood`, k.length ? [': ', h('b', {}, k.map(moodLabel).join(', '))] : '. Nothing chosen yet.');
  };
  // The same choice can be made on Picks and on Your say: each place is a panel, painted from the party.
  const panels = [];
  const paintPanel = (pn) => {
    const mode = moodMode();
    pn.picker = null; pn.mode = mode; pn.chooser = iChoose();
    const kids = [];
    if (pn.where === 'picks' && party.owner) {
      const seg = segmented('Who picks the mood', [['host', 'Host picks the mood'], ['each', 'Everyone picks their own']], mode, async (k) => {
        if (k === moodMode()) return;
        seg.querySelectorAll('button').forEach((b) => (b.disabled = true));
        try { adopt(await api(path, { mood_mode: k })); toast(k === 'each' ? 'Everyone picks their own mood now' : 'You pick the mood for everyone now'); }
        catch (ex) { toast(ex.message, 5000); }
        refreshMoods(true); picksChanged();
        pn.box.querySelector('.partymodeseg .on')?.focus();
      });
      seg.classList.add('partymodeseg');
      kids.push(seg);
    }
    if (iChoose()) {
      const pk = moodPicker(() => {
        const keys = pk.keys();
        setLocalMine(keys);
        panels.forEach((q) => { if (q !== pn && q.picker) q.picker.set(keys); });
        paintWho(); paintMoodBtn(); saveMoods(keys);
      });
      pk.set(moodsOf(meOf().id));
      pn.picker = pk;
      kids.push(h('div', { class: 'inline' }, h('span', {}, mode === 'host' ? 'You choose the mood for everyone watching.' : "Choose your mood. The picks blend everyone's."), pk.count), pk.el);
    } else if (mode === 'host') kids.push(hostLine());
    if (mode === 'each') kids.push(whoEl());
    if (party.temp && mode === 'each') kids.push(h('p', { class: 'hint' }, 'Join the party to choose your own mood.'));
    put(pn.box, kids);
  };
  const paintWho = () => panels.forEach((pn) => { const w = pn.box.querySelector('.moodwho'); if (w) w.replaceWith(whoEl()); });
  // After the party changed: a panel being used keeps its chips and only the words change; the others are painted again.
  const refreshMoods = (all) => {
    panels.forEach((pn) => {
      const same = pn.mode === moodMode() && pn.chooser === iChoose();   // a change of mode always paints the panel again
      if (!all && same && (moodTimer || moodSaving || pn.box.contains(document.activeElement))) {
        const w = pn.box.querySelector('.moodwho'); if (w) w.replaceWith(whoEl());
        const l = pn.box.querySelector('.partymoodline'); if (l) l.replaceWith(hostLine());
      } else paintPanel(pn);
    });
    paintMoodBtn();
  };
  const paintMoodBtn = () => {
    if (!moodLive) return put(moodBtn, 'Mood', moods.chosen.size ? h('small', {}, `${moods.chosen.size} chosen`) : null, icon(IC.chevron));
    const n = moodMode() === 'host' ? moodsOf(hostId()).length : party.members.filter((m) => moodsOf(m.id).length).length;
    const small = !n ? null : moodMode() === 'host' ? `${n} chosen` : `${n} of ${party.members.length} chosen`;
    put(moodBtn, 'Mood', small ? h('small', {}, small) : null, icon(IC.chevron));
    if (sayMoodBtn) put(sayMoodBtn, 'Your mood', small ? h('small', {}, small) : null, icon(IC.chevron));
    if (sayMood) {
      const readOnly = !iChoose() && moodMode() === 'host';
      sayMoodBtn.hidden = readOnly || party.temp; if (readOnly || party.temp) { sayMoodBox.hidden = true; sayMoodBtn.setAttribute('aria-expanded', 'false'); }
      put(sayMoodRO, readOnly && !party.temp ? hostLine() : null);
    }
  };
  // "Back to all picks": clears my moods. With others' moods still chosen the button says what it does.
  const clearMine = async (btn) => {
    btn.disabled = true;
    setLocalMine([]); panels.forEach((q) => q.picker && q.picker.set([]));
    paintWho(); paintMoodBtn();
    await saveMoods([], true);
  };
  // Legacy (older server): Discover's chips on this device only.
  const moods = moodPicker(() => { paintMoodBtn(); later(); });
  if (moodLive) panels.push({ where: 'picks', box: moodBox, picker: null });
  else put(moodBox, h('div', { class: 'inline' }, h('span', {}, 'Titles that fit the mood, scored for everyone watching.'), moods.count,
    h('button', { type: 'button', class: 'ghost moodmore', onclick: () => { moods.clear(); paintMoodBtn(); load(); } }, 'Clear moods')), moods.el);
  // On Your say: the same picker, so a guest can set their mood without opening Picks; in host mode only the line about the host.
  const sayMoodBox = moodLive ? h('div', { class: 'partymood', id: 'party-saymood', hidden: true }) : null;
  const sayMoodBtn = moodLive ? h('button', { type: 'button', class: 'ghost disclose', 'aria-expanded': 'false', 'aria-controls': 'party-saymood', onclick: () => {
    sayMoodBox.hidden = !sayMoodBox.hidden; sayMoodBtn.setAttribute('aria-expanded', String(!sayMoodBox.hidden)); unfold(sayMoodBox); } }) : null;
  const sayMoodRO = moodLive ? h('div', {}) : null;
  const sayMood = moodLive ? h('div', { class: 'partymoods partysaymood' }, sayMoodRO, sayMoodBtn, sayMoodBox) : null;
  if (moodLive) panels.push({ where: 'say', box: sayMoodBox, picker: null });
  panels.forEach(paintPanel);
  paintMoodBtn();
  // Party-only votes on a pick, inside its small card: for every member (a temporary one joins first). They never touch anyone's own ratings.
  const pickActs = party.temp ? null : (it, c) => h('div', { class: 'fitacts', role: 'group', 'aria-label': `Your say on ${it.title}, for this party only` },
    h('small', {}, 'For this party only'),
    h('div', { class: 'fitactsrow' },
      h('button', { type: 'button', class: 'partyvote', onclick: (e) => pickVote(it, c, 'want', e.currentTarget) }, "I'd watch it"),
      h('button', { type: 'button', class: 'partyvote', title: VETO_TITLE, onclick: (e) => pickVote(it, c, 'pass', e.currentTarget) }, 'Not for this party')));
  const pickVote = async (it, c, v, btn) => {
    btn.disabled = true;
    let r;
    try { r = await vote(it, v); } catch (ex) { btn.disabled = false; return toast(ex.message, 5000); }
    said(r, 1); sayStale = true;
    const opener = closeFitPop();
    if (v !== 'pass') { opener?.focus({ preventScroll: true }); return toast(`You'd watch "${it.title}". This party's picks will take it into account.`, 5000); }
    const parent = c.parentNode, before = c.nextElementSibling, next = before || c.previousElementSibling;
    c.remove();   // gone from this party's picks; the rest close up around it
    (next && (next.querySelector('.fits') || next.querySelector('.art')))?.focus({ preventScroll: true });
    loadVetoes();
    toast(`"${it.title}" removed from this party's picks`, 7000, ['Undo', async () => {
      try { said(await vote(it, null), -1); } catch (ex) { return toast(ex.message, 5000); }
      if (parent && parent.isConnected) (before && before.parentNode === parent) ? parent.insertBefore(c, before) : parent.append(c);
      loadVetoes();
    }]);
  };
  // Removed from this party: every title someone said "Not for this party" to, and by whom. Only the person who removed one can put it back.
  const vetoBox = h('div', { class: 'partyvetoes', id: 'party-vetoes', hidden: true });
  const vetoBtn = h('button', { type: 'button', class: 'ghost disclose', 'aria-expanded': 'false', 'aria-controls': 'party-vetoes', onclick: () => {
    vetoBox.hidden = !vetoBox.hidden; vetoBtn.setAttribute('aria-expanded', String(!vetoBox.hidden)); unfold(vetoBox); } }, 'Removed from this party', icon(IC.chevron));
  let tseq = 0;
  const loadVetoes = async () => {
    const mine = ++tseq;
    let items;
    try { ({ items } = await api(path + '/vetoes')); } catch { if (mine === tseq && vetoBtn.parentNode) vetoBtn.parentNode.hidden = true; return; }
    if (mine !== tseq || !vetoBtn.parentNode) return;
    items = items || [];
    vetoBtn.parentNode.hidden = !items.length;
    if (!items.length) { vetoBox.hidden = true; vetoBtn.setAttribute('aria-expanded', 'false'); }
    put(vetoBtn, `Removed from this party (${items.length})`, icon(IC.chevron));
    put(vetoBox, h('div', { class: 'list votelist' }, items.map(vetoRow)));
  };
  const vetoRow = (it) => {
    const by = Array.isArray(it.by) ? it.by : [];
    const back = it.mine ? h('button', { type: 'button', 'aria-label': `Put ${it.title} back in this party's picks`, onclick: async () => {
      back.disabled = true;
      try { said(await vote(it, null), -1); } catch (ex) { back.disabled = false; return toast(ex.message, 5000); }
      toast(`"${it.title}" is back in this party's picks`);
      sayStale = true; if (st.tab === 'picks') load(); else picksStale = true;
      await loadVetoes();
      (vetoBox.querySelector('button') || (vetoBtn.parentNode.hidden ? moodBtn : vetoBtn)).focus();
    } }, 'Put back') : null;
    const row = h('div', { class: 'listrow' },
      it.poster ? h('img', { src: IMG + 'w92' + it.poster, alt: '', loading: 'lazy' }) : h('span', { class: 'noimg' }),
      h('span', { class: 'grow' }, h('b', {}, h('a', { href: `#/title/${it.type}/${it.id}` }, it.title)),
        h('small', {}, [it.year, by.length ? `removed by ${andList(by)}` : 'removed'].filter(Boolean).join(' · '))),
      back ? h('div', { class: 'rowactions' }, back) : null);
    return row;
  };
  const ctl = h('div', { class: 'partyctl' },
    h('div', { class: 'partyopts' }, typeSeg, again),
    h('div', { class: 'partymoods' }, moodBtn, moodBox),
    h('div', { class: 'partymoods', hidden: true }, vetoBtn, vetoBox));
  const thin = h('div', { class: 'partythin' });
  const paintThin = (members) => put(thin, (members || []).filter((m) => m.thin && st.present.has(m.id)).map((m) => h('p', { class: 'hint' },
    m.me ? "You haven't rated much yet, so your side is a rough guess." : `${m.name} hasn't rated much yet, so their side is a rough guess.`)));
  const body = h('div', { class: 'partybody' });
  const alone = () => h('div', { class: 'pad' }, empty('Only you so far', party.owner ? 'Send the invite link to the people you watch with. Picks appear once someone joins.' : 'Picks appear once someone else joins.'),
    party.owner && party.code ? h('div', { class: 'partyalone' }, copyLine(groupLink(party.code), 'Invite link')) : null);
  // The party's top pick, as a banner like Home's: the picture, why it suits everyone, and the way to its page.
  const heroVote = async (it, v, btn) => {
    const undoing = v === 'want' && btn.getAttribute('aria-pressed') === 'true';
    btn.disabled = true;
    let r;
    try { r = await vote(it, undoing ? null : v); } catch (ex) { btn.disabled = false; return toast(ex.message, 5000); }
    said(r, undoing ? -1 : 1); sayStale = true;
    if (v === 'want') {
      btn.disabled = false; pressed(btn, !undoing); it.my_vote = undoing ? null : 'want';
      return toast(undoing ? `Vote on "${it.title}" cleared` : `You'd watch "${it.title}". This party's picks will take it into account.`, 5000);
    }
    loadVetoes();
    const back = () => load(true).then(() => body.querySelector('.partyhero .primary, .card .art')?.focus({ preventScroll: true }));
    back();
    toast(`"${it.title}" removed from this party's picks`, 7000, ['Undo', async () => {
      try { said(await vote(it, null), -1); } catch (ex) { return toast(ex.message, 5000); }
      loadVetoes(); back();
    }]);
  };
  const heroEl = (it) => {
    const reasons = (Array.isArray(it.reasons) ? it.reasons : []).filter(Boolean).slice(0, 3);
    const art = [it.backdrop ? `--wide:url(${IMG}w1280${it.backdrop})` : '', it.poster ? `--poster:url(${IMG}w780${it.poster})` : ''].filter(Boolean).join(';');
    const want = pickActs ? h('button', { type: 'button', class: 'partyvote', onclick: (e) => heroVote(it, 'want', e.currentTarget) }, "I'd watch it") : null;
    if (want) pressed(want, it.my_vote === 'want');
    const pass = pickActs ? h('button', { type: 'button', class: 'partyvote', title: VETO_TITLE, onclick: (e) => heroVote(it, 'pass', e.currentTarget) }, 'Not for this party') : null;
    const fits = fitLine(it, st.present, null);
    return h('section', { class: 'partyhero', 'aria-labelledby': 'party-hero-title' },
      h('div', { class: 'partyheroart', style: art, 'aria-hidden': 'true' }),
      h('div', { class: 'partyheroin' },
        it.poster ? h('img', { class: 'partyheroposter', src: IMG + 'w342' + it.poster, alt: '' }) : null,
        h('div', { class: 'partyherotext' },
          h('span', { class: 'kicker' }, 'Top pick for the party'),
          h('h2', { id: 'party-hero-title' }, it.title),
          h('div', { class: 'facts' }, [it.type === 'tv' ? 'Series' : 'Movie', it.year].filter(Boolean).map((f) => h('span', {}, String(f))),
            it.match != null ? h('span', { class: 'partymatch' }, `${Math.round(it.match)}% match`) : null, rateEl(it, 'inline')),
          it.works_line ? h('p', { class: 'partyworks' }, it.works_line) : it.tag ? h('p', { class: 'partyworks' }, it.tag) : null,
          reasons.length ? h('ul', { class: 'partyreasons', 'aria-label': 'Why it was picked' }, reasons.map((x) => h('li', {}, x)))
            : it.why ? h('p', { class: 'partyreasons' }, it.why) : null,
          fits),
        h('div', { class: 'actions partyheroacts', role: 'group', 'aria-label': `${it.title}, the party's top pick` },
          h('button', { type: 'button', class: 'primary', onclick: () => go(`#/title/${it.type}/${it.id}`) }, 'View details'), want, pass)));
  };
  // Mood results: the server's sentence on how well they fit, then one grid. Each poster says how it fits the mood.
  const moodResults = (r) => {
    const items = r.items || [];
    const mineSet = moodsOf(meOf().id).length > 0 && (moodMode() === 'each' || party.owner);
    const backBtn = mineSet ? h('button', { type: 'button', class: 'ghost', onclick: (e) => clearMine(e.currentTarget) },
      othersMoods() ? 'Clear my moods' : 'Back to all picks') : null;
    const used = (Array.isArray(r.moods_used) ? r.moods_used : []).filter((u) => u && Array.isArray(u.moods) && u.moods.length);
    let grid = null;
    if (items.length) {
      grid = withFits(gridEl(items, (it) => ({ ...groupOpts(it), note: withSeen(it, it.mood_line || it.works_line || it.tag || null) })), st.present, pickActs);
      grid.querySelectorAll('.card').forEach((c) => { const it = c._it;
        if (it.mood_line && it.works_line) c.querySelector('.sub')?.after(h('div', { class: 'sub partyworksub' }, it.works_line)); });
    }
    return h('div', { class: 'pad partymoodres' },
      h('div', { class: 'partymoodhead' }, h('h2', { class: 'partysummary' }, r.summary || 'Picks for the mood'), backBtn),
      used.length ? h('p', { class: 'hint' }, used.map((u) => `${u.name}: ${u.moods.map(moodLabel).join(', ')}`).join(' · ')) : null,
      grid || empty('Nothing matched', 'Try a different mood, or allow rewatches.'));
  };
  // A reload the person did not ask for (someone else changed something) keeps the page where it was: same height
  // while it swaps, the same scroll position, and each row scrolled as far as before.
  const keepPlace = (box, fn) => {
    const y = window.scrollY, tall = box.offsetHeight;
    const lefts = [...box.querySelectorAll('.row')].map((r) => [r.dataset.row || '', r.querySelector('.strip')?.scrollLeft || 0]);
    box.style.minHeight = tall + 'px';
    fn();
    [...box.querySelectorAll('.row')].forEach((r, i) => { const was = lefts.find(([k]) => k && k === r.dataset.row) || (!r.dataset.row && lefts[i]);
      const s = r.querySelector('.strip'); if (s && was && was[1]) s.scrollLeft = was[1]; });
    box.style.minHeight = '';
    if (box.offsetHeight < tall) box.style.minHeight = tall + 'px';
    if (window.scrollY !== y) window.scrollTo({ top: y, behavior: 'instant' });
  };
  const load = async (quiet) => {
    clearTimeout(timer);
    picksStale = false;
    const mine = ++seq;
    ctl.hidden = party.members.length < 2;
    if (party.members.length < 2) { paintThin([]); return put(body, alone()); }
    const present = [...st.present];
    if (!quiet) { body.style.minHeight = ''; put(body, h('div', { class: 'partywait', role: 'status' }, spinner(), h('p', { class: 'dim' }, 'Working out what suits all of you'))); }
    const show = (...kids) => (quiet ? keepPlace(body, () => put(body, ...kids)) : put(body, ...kids));
    try {
      const typeQ = st.type === 'all' ? {} : { type: st.type };
      if (moodLive && moodActive()) {
        let r = null;
        try { r = await api(path + '/moodpick', { present, rewatch: st.rewatch, ...typeQ }); }
        catch (ex) { if (!/nobody has chosen/i.test(ex.message)) throw ex; }   // then the usual rows
        if (mine !== seq || !body.isConnected) return;
        if (r) { if (r.members) paintThin(r.members); return show(moodResults(r)); }
      } else if (!moodLive && moods.chosen.size) {
        const r = await api(path + '/moodpick', { moods: moods.keys(), sort: 'for_you', langs: [], present, rewatch: st.rewatch, ...typeQ });
        if (mine !== seq || !body.isConnected) return;
        if (r.members) paintThin(r.members);
        return show(h('div', { class: 'pad' }, moodNote(r, moods.names()), r.items.length ? withFits(gridEl(r.items, groupOpts), st.present, pickActs)
          : empty('Nothing matched', 'Try removing a mood, or allow rewatches.')));
      }
      const r = await api(`${path}/recs?` + new URLSearchParams({ present: present.join(','), type: st.type, rewatch: st.rewatch }));
      if (mine !== seq || !body.isConnected) return;
      paintThin(r.members);
      const rows = (r.rows || []).filter((row) => row && Array.isArray(row.items) && row.items.length);
      show(r.hero ? heroEl(r.hero) : null,
        rows.map((row) => withFits(rowEl({ ...row, subtitle: row.why || row.subtitle }, groupOpts), st.present, pickActs)),
        rows.length || r.hero ? null : h('div', { class: 'pad' }, empty('Nothing to suggest yet', 'Try allowing rewatches, or a different mix of people.')));
    } catch (ex) {
      if (mine !== seq || !body.isConnected) return;
      if (quiet) picksStale = true;   // what is on screen stays; the next check tries again
      else put(body, h('div', { class: 'pad' }, empty('Could not load picks', ex.message)));
    }
  };

  // Your say: optional votes on titles from the others' picks. Each vote reshapes the party's picks.
  const ballot = h('div', { class: 'partyballot' });
  const votesBox = h('div', { class: 'partyvotes', id: 'party-votes', hidden: true });
  let voteCount = (party.members.find((m) => m.me) || {}).votes;
  const votesBtn = h('button', { type: 'button', class: 'ghost disclose', 'aria-expanded': 'false', 'aria-controls': 'party-votes', onclick: () => {
    votesBox.hidden = !votesBox.hidden; votesBtn.setAttribute('aria-expanded', String(!votesBox.hidden)); if (!votesBox.hidden) { loadVotes(); unfold(votesBox); } } });
  const paintCount = () => put(votesBtn, typeof voteCount === 'number' ? `Your votes (${voteCount})` : 'Your votes', icon(IC.chevron));
  const setCount = (n) => {
    if (typeof n !== 'number' || n < 0) return;
    voteCount = n; paintCount();
    const me = party.members.find((m) => m.me);
    if (me && me.votes !== n) { me.votes = n; if (!seats.contains(document.activeElement)) paintSeats(); }
  };
  // After a vote: the picks are out of date, and the count is the server's, or worked out here if it does not say.
  const said = (r, delta) => { picksStale = true; setCount(r && typeof r.votes === 'number' ? r.votes : typeof voteCount === 'number' ? voteCount + delta : undefined); };
  const vote = (it, v) => api(path + '/vote', { type: it.type, id: it.id, vote: v });
  const myVote = (it) => (it.my_vote === 'want' || it.my_vote === 'pass' ? it.my_vote : null);
  let bseq = 0, vseq = 0;
  const loadBallot = async (focus, quiet) => {
    sayStale = false;
    const mine = ++bseq;
    if (party.temp) return put(ballot, joinPrompt());   // a temporary member's votes would not count, so ask them to join first
    if (!quiet) { ballot.style.minHeight = ''; put(ballot, h('div', { class: 'partywait', role: 'status' }, spinner(), h('p', { class: 'dim' }, 'Finding titles to ask you about'))); }
    try {
      const r = await api(`${path}/ballot?` + new URLSearchParams({ type: st.type, rewatch: st.rewatch }));
      if (mine !== bseq || !ballot.isConnected) return;
      setCount(r.votes);
      if (quiet) keepPlace(ballot, () => paintBallot(r.items || [], false)); else paintBallot(r.items || [], focus);
    } catch (ex) {
      if (mine !== bseq || !ballot.isConnected) return;
      if (quiet) sayStale = true; else put(ballot, empty('Could not load titles', ex.message));
    }
  };
  const paintBallot = (items, focus) => {
    if (!items.length) return put(ballot, party.members.length < 2 ? empty('Nothing to vote on yet', 'Titles appear here once someone else joins the party.')
      : empty('You are all caught up', 'There is nothing new from the others right now. Check back after they have rated a few more.'));
    const grid = withFits(gridEl(items, (it) => ({ ...groupOpts(it), quick: false })), st.present);
    grid.classList.add('ballot');
    grid.querySelectorAll('.card').forEach((c) => c.append(ballotActs(c)));
    put(ballot, grid);
    if (focus) grid.querySelector('.ballotacts button')?.focus({ preventScroll: true });
  };
  const ballotActs = (c) => {
    const it = c._it;
    const press = async (v) => {
      btns.forEach((b) => (b.disabled = true));
      let r;
      try { r = await vote(it, v); } catch (ex) { btns.forEach((b) => (b.disabled = false)); return toast(ex.message, 5000); }
      said(r, 1);
      const hadFocus = c.contains(document.activeElement);
      const parent = c.parentNode, before = c.nextElementSibling, next = before || c.previousElementSibling;
      c.remove();   // the rest close up around it; nothing above moves
      if (next) { if (hadFocus) next.querySelector('.ballotacts button')?.focus({ preventScroll: true }); } else loadBallot(hadFocus);
      if (!votesBox.hidden) loadVotes();
      if (v === 'pass') loadVetoes();
      toast(v === 'want' ? `You'd watch "${it.title}"` : `"${it.title}" removed from this party's picks`, 6000, ['Undo', async () => {
        try { said(await vote(it, null), -1); } catch (ex) { return toast(ex.message, 5000); }
        btns.forEach((b) => (b.disabled = false));
        if (parent && parent.isConnected) (before && before.parentNode === parent) ? parent.insertBefore(c, before) : parent.append(c);
        else loadBallot();
        if (!votesBox.hidden) loadVotes();
        if (v === 'pass') loadVetoes();
      }]);
    };
    const btns = [h('button', { type: 'button', onclick: () => press('want') }, "I'd watch it"),
      h('button', { type: 'button', class: 'ghost partyvote', title: VETO_TITLE, onclick: () => press('pass') }, 'Not for this party')];
    return h('div', { class: 'ballotacts', role: 'group', 'aria-label': `Your say on ${it.title}` }, btns);
  };
  const loadVotes = async () => {
    const mine = ++vseq;
    if (!votesBox.firstChild) put(votesBox, spinner());
    try {
      const r = await api(path + '/votes');
      if (mine !== vseq || !votesBox.isConnected) return;
      const items = r.items || [];
      setCount(items.length);
      put(votesBox, items.length ? h('div', { class: 'list votelist' }, items.map(voteRow)) : h('p', { class: 'hint' }, 'You have not voted on anything yet.'));
    } catch (ex) { if (mine === vseq && votesBox.isConnected) put(votesBox, h('p', { class: 'hint' }, ex.message)); }
  };
  const voteRow = (it) => {
    let cur = myVote(it);
    const set = async (v) => {
      if (v === cur) return;
      const all = [want, pass, clear];
      all.forEach((b) => (b.disabled = true));
      try { said(await vote(it, v), v === null ? -1 : cur ? 0 : 1); } catch (ex) { all.forEach((b) => (b.disabled = false)); return toast(ex.message, 5000); }
      cur = v;
      if (v === null) {
        const next = row.nextElementSibling || row.previousElementSibling;
        row.remove();
        if (next) next.querySelector('.rowactions button')?.focus({ preventScroll: true });
        else { put(votesBox, h('p', { class: 'hint' }, 'You have not voted on anything yet.')); votesBtn.focus(); }
        sayStale = true;   // the title can come back to vote on
        return toast(`Vote on "${it.title}" cleared`);
      }
      all.forEach((b) => (b.disabled = false));
      pressed(want, cur === 'want'); pressed(pass, cur === 'pass');
      loadVetoes();
      toast(cur === 'want' ? `You'd watch "${it.title}"` : `"${it.title}" removed from this party's picks`);
    };
    const want = h('button', { type: 'button', onclick: () => set('want') }, "I'd watch it");
    const pass = h('button', { type: 'button', title: VETO_TITLE, onclick: () => set('pass') }, 'Not for this party');
    const clear = h('button', { type: 'button', class: 'ghost', 'aria-label': `Clear your vote on ${it.title}`, onclick: () => set(null) }, 'Clear');
    pressed(want, cur === 'want'); pressed(pass, cur === 'pass');
    const row = h('div', { class: 'listrow' },
      it.poster ? h('img', { src: IMG + 'w92' + it.poster, alt: '', loading: 'lazy' }) : h('span', { class: 'noimg' }),
      h('span', { class: 'grow' }, h('b', {}, h('a', { href: `#/title/${it.type}/${it.id}` }, it.title)), h('small', {}, subOf(it))),
      h('div', { class: 'rowactions', role: 'group', 'aria-label': `Your vote on ${it.title}` }, want, pass, clear));
    return row;
  };
  paintCount();

  // Two tabs for everyone: the picks, and the optional say on them.
  const picksPanel = h('div', { id: 'party-picks', role: 'tabpanel', 'aria-labelledby': 'party-tab-picks' }, h('div', { class: 'pad' }, ctl, thin), body);
  const sayPanel = h('div', { class: 'pad partysay', id: 'party-say', role: 'tabpanel', 'aria-labelledby': 'party-tab-say', hidden: true },
    h('p', { class: 'dim partyintro' }, `Optional. Say what you would watch from the others' picks and the party's picks update. Do nothing and the picks use what ${CFG.name} already knows about you.`),
    h('p', { class: 'partyonly' }, 'Votes only affect this party. They never change your own history, ratings or picks.'),
    party.temp ? null : sayMood, ballot, party.temp ? null : h('div', { class: 'partyvotesbox' }, votesBtn, votesBox));
  const TABS = [['picks', 'Picks', picksPanel], ['say', 'Your say', sayPanel]];
  const tabs = h('div', { class: 'segmented partytabs', role: 'tablist', 'aria-label': party.name },
    TABS.map(([k, label, panel]) => h('button', { type: 'button', role: 'tab', id: 'party-tab-' + k, 'aria-controls': panel.id, onclick: () => showTab(k) }, label)));
  tabs.addEventListener('keydown', (e) => {   // arrow keys move between the tabs, as in any tab list
    const i = TABS.findIndex(([k]) => k === st.tab);
    const to = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: TABS.length - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault(); showTab(TABS[(to + TABS.length) % TABS.length][0], true);
  });
  const showTab = (key, focus) => {
    const was = TABS.findIndex(([k]) => k === st.tab), now = TABS.findIndex(([k]) => k === key);
    st.tab = key;
    TABS.forEach(([k, , panel], i) => { const t = tabs.children[i], on = k === key;
      t.classList.toggle('on', on); t.setAttribute('aria-selected', String(on)); t.tabIndex = on ? 0 : -1; panel.hidden = !on; });
    if (was >= 0 && was !== now) panelIn(TABS[now][2], now > was ? 1 : -1);   // in from the side its tab is on
    if (focus) tabs.children[TABS.findIndex(([k]) => k === key)].focus();
    if (key === 'picks' && picksStale) load();
    if (key === 'say' && sayStale) loadBallot();
  };

  // Manage: the host renames, shares or renews the link and removes people; anyone can leave.
  const paintManage = () => {
    const nameIn = h('input', { type: 'text', value: party.name, maxlength: 60, 'aria-label': 'Party name', autocomplete: 'off' });
    const saveName = h('button', { type: 'submit' }, 'Save');
    const rename = h('form', { class: 'copyline plain', onsubmit: async (e) => {
      e.preventDefault();
      const name = nameIn.value.trim();
      if (!name || name === party.name) return;
      saveName.disabled = true;
      try { party = await api(path, { name }); title.textContent = party.name; tabs.setAttribute('aria-label', party.name); toast('Party renamed'); } catch (ex) { toast(ex.message, 5000); }
      saveName.disabled = false;
    } }, nameIn, saveName);
    const renew = h('button', { type: 'button', class: 'ghost', onclick: async () => {
      renew.disabled = true;
      try { party = await api(path, { renew_code: true }); put(inviteBox); paintManage(); toast('New link made'); manage.querySelector('.copyline:not(.plain) input')?.focus(); }
      catch (ex) { toast(ex.message, 5000); renew.disabled = false; }
    } }, 'New link');
    const people = h('div', { class: 'list' }, party.members.map((m) => {
      const acts = h('div', { class: 'rowactions' }, m.me ? null : h('button', { type: 'button', class: 'ghost', 'aria-label': `Remove ${m.name}`, onclick: () =>
        askInline(acts, `Remove ${m.name}?`, 'Remove', async () => {
          party = await api(path, { remove: m.id }); fixPresent(); remember(); paintSeats(); paintManage(); sayStale = true;
          st.tab === 'picks' ? load() : (picksStale = true); toast(`${m.name} removed from the party`); }) }, 'Remove'));
      return h('div', { class: 'listrow' }, h('span', { class: 'avatar sm', 'aria-hidden': 'true' }, initial(m.name)),
        h('span', { class: 'grow' }, h('b', {}, m.name), m.me || m.temp ? h('small', {}, [m.me ? 'You' : null, m.temp ? 'Temporary' : null].filter(Boolean).join(' · ')) : null), acts);
    }));
    const end = h('div', { class: 'actions' },
      h('button', { type: 'button', onclick: () => askInline(end, 'Leave this party? You would need a new invite to join again.', 'Leave party', async () => {
        await api(path + '/leave', {}); forget(); toast(`You left ${party.name}`); go('#/group'); }) }, 'Leave party'),
      party.owner ? h('button', { type: 'button', class: 'ghost', onclick: () => askInline(end, 'Delete this party for everyone? This cannot be undone.', 'Delete party', async () => {
        await api(path, undefined, 'DELETE'); forget(); toast(`${party.name} deleted`); go('#/group'); }) }, 'Delete party') : null);
    put(manage, h('section', { class: 'statcard' }, party.owner ? [
      h('div', { class: 'field partysec' }, h('span', {}, 'Name'), rename),
      h('div', { class: 'field partysec' }, h('span', {}, 'Invite link'), party.code ? copyLine(groupLink(party.code), 'Invite link') : null,
        h('div', { class: 'inline' }, renew, h('span', { class: 'hint' }, 'The old link stops working when you make a new one.'))),
      h('div', { class: 'field partysec' }, h('span', {}, 'People'), people)] : null,
    h('div', { class: 'partysec' }, end)));
  };
  paintSeats();
  put(main, h('div', { class: 'pad partypage' }, h('div', { class: 'partyhead' }, title, manageBtn), party.temp ? joinPrompt() : null, manage,
    h('div', { class: 'lobby' }, seats, h('div', { class: 'seatfoot' }, seatNote, addSeat), tempNote, inviteBox, chooser), tabs), picksPanel, sayPanel);
  // The host has the main screen, so Picks comes first for them; everyone else starts on Your say. Someone the host sat
  // in starts on Picks, under the prompt to join. Nothing about the tab is remembered between visits.
  showTab(party.owner || party.temp ? 'picks' : 'say');
  load();
  loadVetoes();

  // Live: while the page is open and on screen, ask every 15 seconds whether anything changed (`rev`). When it did, the
  // seats, counts and moods change in place, and the picks and the say reload: the one on screen straight away, unless
  // it is in use (a small card open, or focus inside it), in which case it waits for the next check.
  let lastRev = party.rev, seatsDirty = false;
  function adopt(p) {
    if (!p || !Array.isArray(p.members)) return;
    const before = new Set(party.members.map((m) => m.id));
    party = p;
    if (p.rev !== undefined) lastRev = p.rev;
    const joined = party.members.filter((m) => !before.has(m.id));
    joined.forEach((m) => st.present.add(m.id));   // someone who just joined is watching tonight
    fixPresent();
    if (joined.length) remember();
    title.textContent = party.name; tabs.setAttribute('aria-label', party.name);
    paintSeatsSafely();
    const me = party.members.find((m) => m.me);
    if (me && typeof me.votes === 'number' && me.votes !== voteCount) { voteCount = me.votes; paintCount(); }
    if (!manage.hidden && !manage.contains(document.activeElement)) paintManage();
    refreshMoods();
  }
  function paintSeatsSafely() {
    const f = document.activeElement;
    const fid = seats.contains(f) && f.dataset && f.dataset.id;
    if (chooser.firstChild || (seats.contains(f) && !fid)) { seatsDirty = true; return; }   // in use: next time
    seatsDirty = false;
    paintSeats();
    if (fid) [...seats.querySelectorAll('.seatmain[data-id]')].find((b) => b.dataset.id === fid)?.focus({ preventScroll: true });
  }
  const inUse = (box) => !!(FITPOP && box.contains(FITPOP.btn)) || (box.contains(document.activeElement) && document.activeElement !== box);
  const freshen = () => {
    if (seatsDirty) paintSeatsSafely();
    if (st.tab === 'picks' && picksStale && !inUse(body) && !moodTimer && !moodSaving) load(true);
    if (st.tab === 'say' && sayStale && !party.temp && !inUse(ballot)) loadBallot(false, true);
  };
  if (party.rev === undefined) return;   // an older server: no live updates
  const EVERY = 15000;
  let pollT = null, lastAsk = Date.now(), asking = false;
  const ask = async () => {
    pollT = null;
    if (!main.isConnected) return stop();
    if (document.hidden || asking) return;
    asking = true; lastAsk = Date.now();
    let p = null;
    try { p = await api(path); }
    catch (ex) { if (/not found|not in this party|no longer/i.test(ex.message)) { asking = false; return stop(); } }
    asking = false;
    if (!main.isConnected) return stop();
    if (p && p.rev !== undefined && p.rev !== lastRev) {
      // A change made on this page (a seat, a rename) already brought the party back with its new rev: nothing to do.
      if (p.rev === party.rev) lastRev = p.rev; else { adopt(p); picksStale = true; sayStale = true; }
    }
    freshen();
    clearTimeout(pollT); pollT = document.hidden ? null : setTimeout(ask, EVERY);
  };
  const onVis = () => {
    if (!main.isConnected) return stop();
    clearTimeout(pollT); pollT = null;
    if (!document.hidden && !asking) pollT = setTimeout(ask, Math.max(0, EVERY - (Date.now() - lastAsk)));
  };
  const onHash = () => setTimeout(() => { if (!main.isConnected) stop(); }, 0);
  function stop() {
    clearTimeout(pollT); pollT = null;
    document.removeEventListener('visibilitychange', onVis); window.removeEventListener('hashchange', onHash);
    if (GROUPPOLL === stop) GROUPPOLL = null;
  }
  GROUPPOLL = stop;
  document.addEventListener('visibilitychange', onVis); window.addEventListener('hashchange', onHash);
  pollT = setTimeout(ask, EVERY);
}

const _normTitle = (s) => (s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();

// ------------------------------------------------------------------ back up and restore
// One file with the person's own answers, watchlist, parts and languages, in the same format as the browser
// extension's backups, so either can load the other's. Restoring only adds: nothing here is removed or sent to Remux.
// Everything read from a file is shown as text only.
const BACKUP_MAX = 8 * 1024 * 1024;
const BACKUP_SKIPS = [
  ['damaged', (n) => `${n.toLocaleString()} damaged ${n === 1 ? 'entry was' : 'entries were'} left out`],
  ['unseen', (n) => `${n.toLocaleString()} "Haven't seen" ${n === 1 ? 'answer' : 'answers'}: SwiftRecs keeps no record of those`],
  ['older', (n) => `${n.toLocaleString()} where your own answer here is newer, so yours is kept`],
  ['same', (n) => `${n.toLocaleString()} already here`],
  ['from_remux', (n) => `${n.toLocaleString()} from your Remux history, which SwiftRecs reads from Remux itself`],
  ['not_answered', (n) => `${n.toLocaleString()} ${n === 1 ? 'title' : 'titles'} only watched, not rated`],
  ['tvs', (n) => `${n.toLocaleString()} ${n === 1 ? 'TV' : 'TVs'}: set TVs up on the TVs page`],
  ['settings', () => 'Your languages here are kept'],
  ['unknown', (n) => `${n.toLocaleString()} ${n === 1 ? 'part or language' : 'parts or languages'} SwiftRecs does not have`],
];
const backupSkips = (skipped = {}) => BACKUP_SKIPS.filter(([k]) => skipped[k] > 0).map(([k, say]) => say(skipped[k]));
// "212 ratings (180 new)" for each kind the file has. upd: also say how many would be (or were) updated.
function backupCounts(counts, added = {}, updated = {}) {
  const kinds = [['ratings', 'rating', 'ratings'], ['watchlist', 'watchlist title', 'watchlist titles'], ['aspects', 'part singled out', 'parts singled out'],
    ['viewings', 'logged viewing', 'logged viewings'], ['signals', 'history entry', 'history entries']];
  const out = kinds.filter(([k]) => counts[k] > 0).map(([k, one, many]) => {
    const n = counts[k], a = added[k] || 0, u = updated[k] || 0;
    return `${n.toLocaleString()} ${n === 1 ? one : many} (${a.toLocaleString()} new${u ? `, ${u.toLocaleString()} updated` : ''})`;
  });
  if (counts.settings) out.push(added.settings ? 'your languages' : 'languages');
  return out.join(', ');
}
function backupCard(onDone) {
  const area = h('div', { class: 'backupsum', 'aria-live': 'polite' });
  const file = h('input', { type: 'file', accept: '.json,application/json', class: 'filepick', id: 'backup-file' });
  const fail = (msg) => put(area, h('p', { class: 'err', role: 'alert' }, msg));
  const preview = async (text) => {
    put(area, spinner());
    let r;
    try { r = await api('/api/backup/preview', { text }); } catch (ex) { return fail(ex.message); }
    const from = r.from || {};
    const made = from.created ? `, made ${day(from.created)}` : '';
    const what = [from.app || 'an unnamed app', from.appVersion].filter(Boolean).join(' ');
    const fresh = Object.values(r.new || {}).some((n) => n > 0) || Object.values(r.updated || {}).some((n) => n > 0);
    const skips = backupSkips(r.skipped);
    const box = h('div', { class: 'actions', style: 'margin-top:10px' });
    if (fresh) box.append(h('button', { type: 'button', class: 'primary', onclick: () => askInline(box, 'Add these to your profile? Nothing here is removed.', 'Import', async () => {
      const res = await api('/api/backup/import', { text, confirm: true });
      const added = Object.values(res.added || {}).reduce((a, b) => a + b, 0), upd = Object.values(res.updated || {}).reduce((a, b) => a + b, 0);
      toast(`Imported ${added.toLocaleString()} new and ${upd.toLocaleString()} updated. Your picks will rebuild.`, 6000);
      file.value = '';
      put(area, h('p', {}, h('b', {}, 'Imported. '), backupCounts(r.counts, res.added, res.updated) + '.'),
        backupSkips(res.skipped).length ? h('ul', {}, backupSkips(res.skipped).map((s) => h('li', {}, s))) : null);
      if (onDone) await onDone();
    }) }, 'Import'));
    box.append(h('button', { type: 'button', class: 'ghost', onclick: () => { file.value = ''; put(area); file.focus(); } }, fresh ? 'Cancel' : 'Close'));
    put(area, h('p', {}, h('b', {}, `From ${what}${made}: `), backupCounts(r.counts, r.new, r.updated) + '.'),
      fresh ? null : h('p', { class: 'dim' }, 'Everything in this file is already here.'),
      skips.length ? h('ul', { 'aria-label': 'Left out' }, skips.map((s) => h('li', {}, s))) : null, box);
    box.querySelector('button')?.focus();
  };
  file.onchange = async () => {
    const f = file.files[0];
    if (!f) return;
    if (f.size > BACKUP_MAX) return fail('This file is too large to be a backup (over 8 MB).');
    let text;
    try { text = await f.text(); } catch { return fail('The file could not be read.'); }
    preview(text);
  };
  return h('section', { class: 'statcard narrow' }, h('header', {}, h('h3', {}, 'Back up and restore')),
    h('p', { class: 'hint' }, 'Works with the SwiftRecs browser extension too. Importing only adds to what is here; nothing is removed, and nothing is sent to Remux.'),
    h('div', { class: 'actions', style: 'margin-top:10px' }, h('a', { class: 'pillbtn', href: '/api/backup', download: '' }, 'Download backup')),
    h('label', { for: 'backup-file', class: 'hint', style: 'display:block;margin-top:14px' }, 'Restore from a file'), file, area);
}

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
  const bkBox = backupCard(async () => { d = await api('/api/import'); draw(); });
  const draw = () => {
    paintTabs(); paintGrid();
    main.replaceChildren(h('div', { class: onboarding ? '' : 'pad' },
      onboarding ? [h('h1', {}, 'Here is what we found on your server'), wizardSteps(3)] : h('h1', { class: 'pagetitle' }, 'Imported from your server'),
      h('p', { class: 'dim' }, 'These were read from your account. Tap a poster to say how you felt, or leave them as they are. Your own rating always wins over what was imported.'),
      h('section', { class: 'statcard narrow' }, h('header', {}, h('h3', {}, 'Favourites')),
        h('div', { class: 'switches' },
          sw('fav_import', 'Import my favourites', 'Keeps your favourites in step with your server and counts each one as "Liked".'),
          d.prefs.fav_import ? sw('fav_watched', 'Treat favourites as watched', 'On: favourites are left out of your picks. Off: a favourite you have not watched can still be recommended.') : null)),
      // Group watch: whether a party's rows may name a title this person rated highly ("Because Sam liked Heat").
      'party_titles' in d.prefs ? h('section', { class: 'statcard narrow' }, h('header', {}, h('h3', {}, 'Group watch')),
        h('div', { class: 'switches' },
          sw('party_titles', 'Let my parties name titles I liked', "Off: a party only sees how well each title fits you. On: rows such as 'Because Sam liked Heat' may name a title you rated highly."))) : null,
      nfBox,
      d.groups.find((g) => g.id === 'netflix')?.items.length ? h('div', { class: 'actions', style: 'margin-top:10px' }, h('button', { class: 'ghost', onclick: async () => {
        if (!await confirmBox('Remove everything imported from Netflix?', 'Those titles stop counting as watched. Ratings you gave them yourself are kept.', 'Remove')) return;
        const r = await api('/api/import/netflix/remove', {}); toast(`Removed ${r.removed} Netflix titles`); d = await api('/api/import'); draw(); } }, 'Remove my Netflix import')) : null,
      bkBox,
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
    section('Imported from your server', 'Favourites, watched titles and your watchlist are read from your account. Choose how favourites are used, whether your Group watch parties may name titles you liked, and rate what was imported.',
      h('div', { class: 'actions' }, h('button', { onclick: () => go('#/import') }, 'Review imported titles'))),
    section('Titles you have rated', `${p.profile.liked || 0} liked and ${p.profile.disliked || 0} disliked titles also shape your picks.`,
      h('div', { class: 'actions' }, h('button', { onclick: () => go('#/taste/rate') }, 'Rate more titles'), h('button', { onclick: () => go('#/taste/history') }, 'Rate from my history'),
        h('button', { onclick: () => go('#/taste') }, 'See my taste'))),
    lookCard(false),
    motionCard(),
    ratingsCard(false),
    catalogCard(),
    h('div', { class: 'savebar' }, status, save)));
}

// Which ratings show on posters and title pages. For a person: their own choice, or the server's. For an admin
// (forAll): what everyone sees unless they chose their own.
// The look of the pages: the one SwiftRecs has always had, or the artwork-first minimal one. It is a word on the
// page's root that the style sheet reads, so switching needs no reload.
const LOOKS = [['classic', 'Classic'], ['minimal', 'Minimal']];
const applyLook = () => { document.documentElement.dataset.look = (ME && ME.look) || CFG.look || 'minimal'; };
function lookCard(forAll) {
  const body = h('div', {});
  const draw = () => {
    const own = !forAll && ME.look;
    const cur = forAll ? CFG.look : (ME.look || CFG.look);
    const save = async (look) => {
      try {
        if (forAll) CFG.look = (await api('/api/admin/look', { look })).look;
        else ME.look = (await api('/api/prefs/look', { look })).look;
        applyLook(); draw(); toast(look ? 'Look changed' : 'Now following the server setting');
      } catch (ex) { toast(ex.message, 5000); }
    };
    put(body, h('div', { class: 'chips' }, LOOKS.map(([k, label]) => h('button', { class: 'chip' + (cur === k ? ' s2' : ''), 'aria-pressed': cur === k ? 'true' : 'false', onclick: () => save(k) }, label))),
      forAll ? null : h('p', { class: 'hint' }, own ? 'This is your own choice.' : 'You are following the server setting. Press a look to make your own choice.'),
      own ? h('div', { class: 'actions' }, h('button', { class: 'ghost', onclick: () => save(null) }, 'Use the server setting')) : null);
  };
  draw();
  return cardBox('Look', forAll ? 'The look everyone gets unless they choose their own under Preferences. Minimal puts the artwork first: taller pictures, a floating menu, fewer lines and boxes.'
    : 'Classic is the look SwiftRecs has always had. Minimal puts the artwork first: taller pictures, a floating menu, fewer lines and boxes.', body);
}
// Animations, on this device. The device's own setting is not followed, so this switch is the only one.
function motionCard() {
  const box = h('input', { type: 'checkbox' }); box.checked = !MOTION.calm;
  box.onchange = () => {
    try { if (box.checked) localStorage.removeItem('swiftrecs_motion'); else localStorage.setItem('swiftrecs_motion', 'off'); } catch {}
    MOTION.calm = !box.checked; document.documentElement.classList.toggle('motion-off', MOTION.calm);
    toast(box.checked ? 'Animations are on' : 'Animations are off');
  };
  return cardBox('Animations', 'Pages slide, posters grow into their pages and previews open with a movement. This is kept for this device only, and does not follow the "reduce motion" setting of the device itself.',
    switchEl(box, 'Animations', 'Off keeps short fades only. Trailers still play.'));
}
function ratingsCard(forAll) {
  const body = h('div', {});
  const draw = () => {
    const own = !forAll && ME.ratings;
    const cur = forAll ? CFG.ratings : (ME.ratings || CFG.ratings);
    const save = async (list) => {
      try {
        if (forAll) CFG.ratings = (await api('/api/admin/ratings', { ratings: list })).ratings;
        else ME.ratings = (await api('/api/prefs/ratings', { ratings: list })).ratings;
        draw(); toast(list ? 'Saved. Pages you open from now on use it.' : 'Now following the server setting');
      } catch (ex) { toast(ex.message, 5000); }
    };
    put(body, h('div', { class: 'chips' }, RATINGS.map(([k, label]) => { const on = cur.includes(k);
        return h('button', { class: 'chip' + (on ? ' s2' : ''), 'aria-pressed': on ? 'true' : 'false', onclick: () => save(RATINGS.map((r) => r[0]).filter((r) => (r === k ? !on : cur.includes(r)))) }, label); })),
      forAll ? null : h('p', { class: 'hint' }, own ? 'This is your own choice.' : 'You are following the server setting. Press a rating to make your own choice.'),
      own ? h('div', { class: 'actions' }, h('button', { class: 'ghost', onclick: () => save(null) }, 'Use the server setting')) : null);
  };
  draw();
  return cardBox(forAll ? 'Ratings shown' : 'Ratings', forAll ? 'Which ratings everyone sees on posters and title pages, unless they choose their own under Preferences.'
    : 'Which ratings you see on posters and title pages. IMDb and Metacritic only appear on a title\'s page.', body);
}

// Your picks and watchlist as catalogs in Remux, Stremio or any app that reads add-on links. Off until switched on.
function catalogCard() {
  const body = h('div', {});
  const box = h('input', { type: 'checkbox' });
  const draw = (d) => {
    box.checked = d.enabled;
    if (!d.enabled) return put(body);
    const link = h('input', { type: 'text', readonly: true, value: d.url, 'aria-label': 'Your catalog link', onclick: (ev) => ev.target.select() });
    const copy = h('button', { type: 'button', onclick: async () => { try { await navigator.clipboard.writeText(d.url); toast('Link copied'); } catch { link.select(); } } }, 'Copy');
    const renew = h('button', { class: 'ghost', onclick: async () => {
      if (!await confirmBox('Make a new link?', 'The current link stops working. Anywhere you added it, you will need to add the new one.', 'Make a new link')) return;
      try { draw(await api('/api/addon', { enabled: true, renew: true })); toast('New link made'); } catch (ex) { toast(ex.message, 5000); } } }, 'Make a new link');
    put(body, h('div', { class: 'copyline' }, link, copy),
      h('p', { class: 'hint' }, `Adds ${d.catalogs.length} catalogs: your top film and series picks, and your film and series watchlist. In Remux or Stremio, add this link where add-ons are added. SwiftRecs changes nothing there itself.`),
      h('p', { class: 'hint' }, 'Anyone with this link can see these lists, so keep it to yourself. The app you add it to must be able to reach this address.'),
      h('div', { class: 'actions' }, renew));
  };
  box.onchange = async () => {
    box.disabled = true;
    try { draw(await api('/api/addon', { enabled: box.checked })); toast(box.checked ? 'Catalog link switched on' : 'Catalog link switched off'); }
    catch (ex) { box.checked = !box.checked; toast(ex.message, 5000); }
    box.disabled = false;
  };
  api('/api/addon').then(draw).catch(() => {});
  return cardBox('Catalogs for other apps', 'Show your picks and watchlist as catalogs in Remux, Stremio and other apps that read add-on links.',
    h('div', { class: 'switches' }, switchEl(box, 'Catalog link', 'A private link to your lists. Switch it off and the link stops working.')), body);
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
      link('#/group', 'Group watch', 'Pick something everyone watching with you will enjoy'),
      link('#/import', 'Imported from your server', 'Favourites, watched titles and watchlist read from your account'),
      link('#/history', 'History', 'Everything you have watched and rated'),
      link('#/home/stats', 'Stats', 'Hours, streaks and what you watch most'),
      link('#/home/following', 'Your stuff', 'New episodes and the franchises you follow'),
      link('#/tvs', 'TVs', 'Connect a TV so SwiftRecs can switch it on and play on it'),
      link('#/remote', 'Remote', 'Pause, skip and change the volume of what is playing'),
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
      lookCard(true),
      ratingsCard(true),
      box('Trailers', 'Trailers behind title pages and hovered posters can be fetched by this server and played as plain video: they start at once and nothing is drawn over them. The terms of YouTube do not allow for this, so it is your choice. Switched off, or whenever a trailer cannot be fetched, the YouTube player is used, which takes a few seconds to appear.',
        h('div', { class: 'switches' }, (() => { const sw = h('input', { type: 'checkbox', checked: !!CFG.direct_trailers, onchange: async () => {
          try { CFG.direct_trailers = (await api('/api/admin/direct-trailers', { on: sw.checked })).direct_trailers; sw.checked = !!CFG.direct_trailers; toast(`Plain video trailers: ${CFG.direct_trailers ? 'on' : 'off'}`); }
          catch (ex) { sw.checked = !sw.checked; toast(ex.message, 5000); } } });
          return switchEl(sw, 'Play trailers as plain video', 'Uses the yt-dlp library on this server'); })())),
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

// ------------------------------------------------------------------ connected TVs
const tvPath = (id, what) => `/api/tv/${encodeURIComponent(id)}/${what}`;
// Which app a TV opens, by name when it is one of the known apps.
const appName = (apps, id) => (apps || []).find((a) => a.id === id)?.name || id;
// A choice of app: the known ones, plus "Other…" to type an app's ID.
function appPicker(apps, current) {
  const known = apps.some((a) => a.id === current);
  const sel = h('select', { 'aria-label': 'App to open on the TV' }, apps.map((a) => h('option', { value: a.id }, a.name)), h('option', { value: '' }, 'Other…'));
  const other = h('input', { type: 'text', placeholder: 'App ID, for example org.jellyfin.androidtv', 'aria-label': 'App ID', autocomplete: 'off', value: known ? '' : current || '' });
  sel.value = known || !current ? (current || apps[0]?.id || '') : '';
  const sync = () => { other.hidden = sel.value !== ''; };
  sel.onchange = () => { sync(); if (!other.hidden) other.focus(); };
  sync();
  return { el: h('div', { class: 'apppick' }, sel, other), value: () => (sel.value || other.value.trim()) };
}

async function viewTVs() {
  const main = shell(spinner());
  let d;
  try { d = await api('/api/tv'); } catch (ex) { return put(main, empty('Could not load your TVs', ex.message)); }
  const [toks, adm] = await Promise.all([api('/api/tokens').catch(() => null), ME.is_admin ? api('/api/admin/tvs').catch(() => null) : null]);
  const connect = h('button', { class: 'primary', onclick: () => connectTV(d, () => route(true)) }, 'Connect a TV');
  put(main, h('div', { class: 'pad tvpage' },
    h('h1', { class: 'pagetitle' }, 'TVs'),
    h('p', { class: 'dim' }, 'Connect your TV once, and SwiftRecs can switch it on, open your player app and start a title on it, so you do not need the TV remote.'),
    cardBox('Your TVs', null,
      d.tvs.length ? h('div', { class: 'list' }, d.tvs.map((tv) => tvRow(tv, d)))
        : empty('No TVs connected yet', 'A connected TV is an Android TV or Apple TV on your home network. You pair it once with a code shown on the TV. After that, "Play on…" can wake it and start a title on it.'),
      h('div', { class: 'actions' }, connect)),
    adm ? sharedTVsCard(adm) : null,
    toks ? tokensCard(toks.tokens) : null));
}

function tvRow(tv, d) {
  const apps = d.apps[tv.kind] || [];
  const nameEl = h('b', {}), meta = h('small', {});
  const paint = () => {
    put(nameEl, tv.name, tv.shared ? h('span', { class: 'role' }, 'Shared') : null);
    meta.textContent = [tv.kind_name, tv.app ? `Opens ${appName(apps, tv.app)}` : 'No app chosen', tv.adb ? 'Network debugging on' : null].filter(Boolean).join(' · ');
  };
  paint();
  const edit = h('div', { class: 'tvedit', hidden: true });
  const closeEdit = () => { edit.hidden = true; put(edit); };
  const update = async (body, done) => { const r = await api(tvPath(tv.id, 'update'), body); Object.assign(tv, r.tv); paint(); closeEdit(); toast(done); };
  const sw = h('input', { type: 'checkbox', checked: !!tv.enabled, onchange: async () => {
    try { await api(tvPath(tv.id, 'update'), { enabled: sw.checked }); tv.enabled = sw.checked;
      toast(sw.checked ? `${tv.name} now shows under "Play on…"` : `${tv.name} no longer shows under "Play on…"`); }
    catch (ex) { sw.checked = !sw.checked; toast(ex.message, 5000); } } });
  const rename = () => {
    const input = h('input', { type: 'text', value: tv.name, maxlength: 60, 'aria-label': 'TV name', autocomplete: 'off' });
    const save = h('button', { class: 'primary', type: 'submit' }, 'Save');
    put(edit, h('form', { class: 'copyline plain', onsubmit: async (e) => {
      e.preventDefault(); save.disabled = true;
      try { await update({ name: input.value }, 'Renamed'); } catch (ex) { toast(ex.message, 5000); save.disabled = false; }
    } }, input, save, h('button', { type: 'button', class: 'ghost', onclick: closeEdit }, 'Cancel')));
    edit.hidden = false; input.focus(); input.select();
  };
  const chooseApp = async () => {
    put(edit, h('p', { class: 'hint' }, 'Looking for apps…')); edit.hidden = false;
    let list = apps, current = tv.app;
    try { const r = await api(tvPath(tv.id, 'apps')); list = r.apps; current = r.current; } catch (ex) { toast(ex.message, 5000); }
    const pick = appPicker(list, current);
    const save = h('button', { class: 'primary', type: 'submit' }, 'Save');
    put(edit, h('form', { class: 'tvform', onsubmit: async (e) => {
      e.preventDefault();
      if (!pick.value()) return toast("Type the app's ID first");
      save.disabled = true;
      try { await update({ app: pick.value() }, 'App saved'); } catch (ex) { toast(ex.message, 5000); save.disabled = false; }
    } }, h('div', { class: 'field' }, h('span', {}, 'App to open on the TV'), pick.el),
      h('p', { class: 'hint' }, 'SwiftRecs opens this app before it starts a title. It must be signed in to your Remux server.'),
      h('div', { class: 'actions' }, save, h('button', { type: 'button', class: 'ghost', onclick: closeEdit }, 'Cancel'))));
  };
  const remove = async () => {
    if (!await confirmBox(`Remove ${tv.name}?`, tv.shared ? 'Everyone it is shared with loses it too. To use it again, connect it again with a code shown on the TV.'
      : 'SwiftRecs forgets this TV. To use it again, connect it again with a code shown on the TV.', 'Remove TV')) return;
    try { await api(tvPath(tv.id, 'delete'), {}); toast(`${tv.name} removed`); route(true); } catch (ex) { toast(ex.message, 5000); }
  };
  // Apple TV only: which of the TV's profiles is this person's, so a wake does not stop on "who is watching".
  const chooseProfile = async () => {
    const body = h('div', { class: 'radiolist' }, h('p', { class: 'hint' }, 'Looking for profiles…'));
    const err = h('div', { class: 'err', role: 'alert' });
    const save = h('button', { class: 'primary', type: 'submit', disabled: true }, 'Save');
    const group = `tvprof-${tv.id}`;
    openModal(h('form', { class: 'dialog', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'prof-title', onsubmit: async (e) => {
      e.preventDefault();
      const picked = body.querySelector('input:checked');
      if (!picked) return;
      err.textContent = ''; save.disabled = true;
      try { await api(tvPath(tv.id, 'profile'), { id: picked.value || null }); closeModal();
        toast(picked.value ? `Profile saved for ${tv.name}` : `${tv.name} now decides the profile itself`); }
      catch (ex) { err.textContent = ex.message; save.disabled = false; }
    } }, h('h2', { id: 'prof-title' }, 'Your Apple TV profile'),
      h('p', { class: 'dim' }, 'SwiftRecs picks this profile when it wakes the TV, so it does not stop on the who-is-watching screen.'),
      body, err, h('div', { class: 'actions' }, h('button', { type: 'button', class: 'ghost', onclick: closeModal }, 'Cancel'), save)));
    let r;
    try { r = await api(tvPath(tv.id, 'profiles')); } catch (ex) { put(body); err.textContent = ex.message; return; }
    const option = (value, label) => h('label', {}, h('input', { type: 'radio', name: group, value, checked: (r.mine || '') === value }), h('span', {}, label));
    put(body, r.profiles.map((p) => option(p.id, p.name)), option('', 'Let the TV decide'));
    save.disabled = false;
  };
  // Android TV only: an optional, more reliable way to open apps and wake the TV. It needs one setting on the TV.
  const dbg = h('input', { type: 'checkbox', checked: !!tv.adb, onchange: async () => {
    if (!dbg.checked) {
      try { await api(tvPath(tv.id, 'adb'), { on: false }); tv.adb = false; paint(); toast('Network debugging is off for this TV'); }
      catch (ex) { dbg.checked = true; toast(ex.message, 5000); }
      return;
    }
    dbg.checked = false;      // it only turns on once the TV has agreed
    const err = h('div', { class: 'err', role: 'alert' });
    const go = h('button', { class: 'primary', type: 'submit' }, 'Connect');
    openModal(h('form', { class: 'dialog', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'dbg-title', onsubmit: async (e) => {
      e.preventDefault(); err.textContent = ''; go.disabled = true; go.textContent = 'Waiting for the TV…';
      try { await api(tvPath(tv.id, 'adb'), { on: true }); tv.adb = true; dbg.checked = true; paint(); closeModal(); toast(`Network debugging is on for ${tv.name}`); }
      catch (ex) { err.textContent = ex.message; go.disabled = false; go.textContent = 'Try again'; }
    } }, h('h2', { id: 'dbg-title' }, 'Turn on network debugging'),
      h('p', { class: 'dim' }, 'This lets SwiftRecs open any app on this TV directly and wake it more reliably. Do this once on the TV:'),
      h('ol', { class: 'steplist' },
        h('li', {}, 'Open Settings, then Device Preferences, then About.'),
        h('li', {}, 'Press OK on "Build" seven times, until it says you are a developer.'),
        h('li', {}, 'Go back one screen, open Developer options and switch on Network debugging.'),
        h('li', {}, 'Press Connect below. The TV asks "Allow debugging?": tick Always allow and press OK.')),
      h('p', { class: 'hint' }, 'Only switch this on for a TV on a home network you trust. You can switch it off again here or on the TV at any time.'),
      err, h('div', { class: 'actions' }, h('button', { type: 'button', class: 'ghost', onclick: closeModal }, 'Cancel'), go)));
  } });
  return h('div', { class: 'listrow tvrow' },
    h('span', { class: 'tvicon' }, icon(IC.tv)),
    h('span', { class: 'grow' }, nameEl, meta),
    tv.can_edit || tv.profile_choice ? h('div', { class: 'rowactions' },
      tv.profile_choice ? h('button', { class: 'ghost', onclick: chooseProfile }, 'Apple TV profile') : null,
      tv.can_edit ? [h('button', { class: 'ghost', onclick: rename }, 'Rename'), h('button', { class: 'ghost', onclick: chooseApp }, 'Change app'),
        h('button', { class: 'ghost', onclick: remove }, 'Remove')] : null) : null,
    h('div', { class: 'tvopts' }, switchEl(sw, 'Show this TV when I play something',
      tv.shared && !tv.can_edit ? 'An admin shared this TV with you. Switch it on to see it under "Play on…" and on the remote.' : 'It is listed under "Play on…" on title pages and on the remote.'),
      tv.can_edit && tv.kind === 'androidtv' ? switchEl(dbg, 'Open apps with network debugging',
        'Optional and more reliable. Without it, SwiftRecs opens the app through its link or its Play Store page.') : null),
    edit);
}

// The two-step "Connect a TV" window. Values typed so far are kept when something fails or the person starts again.
function connectTV(d, onDone) {
  const kinds = Object.entries(d.kinds);
  const st = { kind: kinds[0][0], host: '', shared: false, pair: null, found: '', hint: '', name: '', app: '', seen: null };
  const box = h('form', { class: 'dialog tvwizard', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'tvw-title' });
  const steps = (n) => h('div', { class: 'steps', 'aria-hidden': 'true' }, [1, 2].map((i) => h('i', { class: i <= n ? 'on' : '' })));
  const cancel = () => h('button', { type: 'button', class: 'ghost', onclick: closeModal }, 'Cancel');
  const HELP = {
    androidtv: 'On the TV, open Settings, then Network, and choose your network: the IP address is listed there. Fire TV is not supported.',
    samsungtv: 'On the TV, open Settings, then General (or Connection), then Network, then Network Status, then IP Settings. After you press Next, the TV asks whether to allow SwiftRecs: choose Allow with the TV remote. Samsung TVs from 2016 onwards are supported.',
    appletv: 'On the Apple TV, open Settings, then Network: the IP address is listed there. If no code appears, open Settings, AirPlay and HomeKit on the Apple TV and set Allow Access to Anyone on the Same Network.',
  };
  const step1 = () => {
    const ip = h('input', { type: 'text', id: 'tvw-ip', inputmode: 'decimal', placeholder: 'For example 192.168.1.50', value: st.host, autocomplete: 'off', 'aria-describedby': 'tvw-help' });
    const help = h('p', { class: 'hint', id: 'tvw-help' });
    const who = h('p', { class: 'hint' });
    const paint = () => {
      help.textContent = `${HELP[st.kind] || ''} The TV must be switched on for this step.`;
      who.textContent = st.shared ? 'You choose who else can use it, under Shared TVs on the TVs page.' : 'Only you can use it.';
    };
    const err = h('div', { class: 'err', role: 'alert' });
    const next = h('button', { class: 'primary', type: 'submit' }, 'Next');
    box.onsubmit = async (e) => {
      e.preventDefault(); st.host = ip.value.trim(); err.textContent = '';
      if (!st.host) { err.textContent = "Enter the TV's IP address"; return ip.focus(); }
      next.disabled = true; next.textContent = st.kind === 'samsungtv' ? 'Press Allow on the TV…' : 'Contacting the TV…';
      try {
        const r = await api('/api/tv/pair/start', { kind: st.kind, host: st.host, shared: st.shared });
        Object.assign(st, { pair: r.pair, found: r.found || '', hint: r.hint, needsCode: r.code !== false, name: st.name || r.found || d.kinds[st.kind] });
        step2();
      } catch (ex) { err.textContent = ex.message; next.disabled = false; next.textContent = 'Next'; }
    };
    // TVs the server can see on the home network: tap one and its kind and address are filled in.
    const seen = h('div', { class: 'field' });
    const look = async (again) => {
      if (st.seen && !again) return showSeen();
      put(seen, h('span', {}, 'TVs on your network'), h('p', { class: 'hint tvseen-wait' }, h('i', { class: 'spin-sm' }), 'Looking for TVs…'));
      try { st.seen = (await api('/api/tv/discover')).tvs; } catch (ex) { st.seen = []; }
      if (box.isConnected && !st.pair) showSeen();
    };
    const showSeen = () => put(seen, h('span', {}, 'TVs on your network'),
      st.seen.length ? h('div', { class: 'devices tvseen' }, st.seen.map((t) => h('button', { type: 'button', class: t.host === st.host ? 'on' : '', disabled: t.connected,
        onclick: () => { st.kind = t.kind; st.host = t.host; st.name = t.name; st.app = ''; step1(); } },
        h('span', {}, t.name), h('span', { class: 'dim' }, t.connected ? 'Already connected' : `${d.kinds[t.kind]} · ${t.host}`))))
        : h('p', { class: 'hint' }, 'None found. Make sure the TV is switched on, or type its address below.'),
      h('button', { type: 'button', class: 'ghost small', onclick: () => look(true) }, 'Look again'));
    put(box, h('h2', { id: 'tvw-title' }, 'Connect a TV'), steps(1), seen,
      h('div', { class: 'field' }, h('span', {}, 'What kind of TV is it?'), segmented('Kind of TV', kinds, st.kind, (k) => { st.kind = k; st.app = ''; paint(); })),
      ME.is_admin ? h('div', { class: 'field' }, h('span', {}, 'Who can use it?'),
        segmented('Who can use it', [['me', 'Just for me'], ['shared', 'Shared']], st.shared ? 'shared' : 'me', (k) => { st.shared = k === 'shared'; paint(); }), who) : null,
      h('label', { class: 'field', for: 'tvw-ip' }, h('span', {}, "TV's IP address"), ip), help,
      err, h('div', { class: 'actions' }, cancel(), next));
    paint();
    look();
    if (!st.host) ip.focus(); else next.focus();
  };
  const step2 = () => {
    const apps = d.apps[st.kind] || [];
    const code = h('input', { type: 'text', id: 'tvw-code', inputmode: st.kind === 'appletv' ? 'numeric' : 'text', maxlength: 12, autocomplete: 'one-time-code', 'aria-describedby': 'tvw-hint' });
    const name = h('input', { type: 'text', id: 'tvw-name', value: st.name, maxlength: 60, autocomplete: 'off' });
    const pick = appPicker(apps, st.app || apps[0]?.id || '');
    const hint = h('p', { class: 'dim', id: 'tvw-hint' }, st.hint);
    const err = h('div', { class: 'err', role: 'alert' });
    const done = h('button', { class: 'primary', type: 'submit' }, 'Connect');
    const keep = () => { st.name = name.value; st.app = pick.value(); };
    box.onsubmit = async (e) => {
      e.preventDefault(); keep(); err.textContent = '';
      if (st.needsCode && !code.value.trim()) { err.textContent = 'Type the code shown on the TV'; return code.focus(); }
      done.disabled = true; done.textContent = 'Connecting…';
      try {
        const r = await api('/api/tv/pair/finish', { pair: st.pair, code: code.value, name: st.name, app: st.app });
        if (r.more) {   // an Apple TV asks for a second code: same pairing, new code on screen
          st.hint = r.hint; hint.textContent = r.hint; code.value = ''; code.focus();
          done.disabled = false; done.textContent = 'Connect';
          return;
        }
        onDone();
        if (st.kind !== 'androidtv') return step3(r.tv);   // these TVs can list their apps once connected
        closeModal(); toast(`${r.tv.name} is connected`);
      } catch (ex) { err.textContent = ex.message; done.disabled = false; done.textContent = 'Connect'; code.select(); }
    };
    put(box, h('h2', { id: 'tvw-title' }, st.needsCode ? 'Type the code' : 'Name this TV'), steps(2), hint,
      st.found ? h('p', { class: 'connline' }, h('i', { class: 'dot' }), `Found ${st.found}`) : null,
      st.needsCode ? h('label', { class: 'field', for: 'tvw-code' }, h('span', {}, 'Code on the TV'), code) : null,
      h('label', { class: 'field', for: 'tvw-name' }, h('span', {}, 'Name'), name),
      st.kind !== 'androidtv' ? null : h('div', { class: 'field' }, h('span', {}, 'App to open on the TV'), pick.el),
      err, h('div', { class: 'actions' }, h('button', { type: 'button', class: 'ghost', onclick: () => { keep(); st.pair = null; step1(); } }, 'Start again'), done));
    (st.needsCode ? code : name).focus();
  };
  const step3 = async (tv) => {
    const title = h('h2', { id: 'tvw-title' }, 'Choose the app');
    box.onsubmit = (e) => e.preventDefault();
    put(box, title, h('p', { class: 'hint tvseen-wait' }, h('i', { class: 'spin-sm' }), `${tv.name} is connected. Reading its apps…`));
    const known = new Set((d.apps[st.kind] || []).map((a) => a.id));
    let apps = d.apps[st.kind] || [];
    try { const r = await api(`/api/tv/${tv.id}/apps`); if (r.apps.length) apps = r.apps; } catch (ex) { /* keep the known ones */ }
    if (!box.isConnected) return;
    // Apps that can be told what to play come first and say so.
    const list = [...apps.filter((a) => known.has(a.id)).map((a) => ({ id: a.id, name: `${a.name} (can start titles)` })), ...apps.filter((a) => !known.has(a.id))];
    const pick = appPicker(list, list[0]?.id || '');
    const err = h('div', { class: 'err', role: 'alert' });
    const done = h('button', { class: 'primary', type: 'submit' }, 'Done');
    box.onsubmit = async (e) => {
      e.preventDefault(); err.textContent = ''; done.disabled = true;
      try { await api(`/api/tv/${tv.id}/update`, { app: pick.value() }); closeModal(); toast(`${tv.name} is connected`); onDone(); }
      catch (ex) { err.textContent = ex.message; done.disabled = false; }
    };
    put(box, title, h('p', { class: 'dim' }, `Which app should open on ${tv.name}?`),
      h('div', { class: 'field' }, h('span', {}, 'App to open on the TV'), pick.el),
      h('p', { class: 'hint' }, 'Apps marked "can start titles" begin playing what you chose. With any other app, SwiftRecs switches the TV on, opens the app and works as its remote, and you pick the title on the TV.'),
      err, h('div', { class: 'actions' }, done));
  };
  openModal(box);
  step1();
}

// Admins: who may use each shared TV.
function sharedTVsCard(adm) {
  const note = adm.personal ? ` People have also connected ${adm.personal} TV${adm.personal === 1 ? '' : 's'} of their own, which only they can use.` : '';
  return cardBox('Shared TVs', `Choose who can use each shared TV. Each person still has to switch it on for themselves on their TVs page.${note}`,
    adm.tvs.length ? adm.tvs.map((tv) => {
      const have = new Map(tv.access.map((a) => [a.user_id, a.enabled]));
      const boxes = adm.people.map((p) => {
        const cb = h('input', { type: 'checkbox', checked: have.has(p.id), 'aria-label': `${p.name} can use ${tv.name}` });
        return [p.id, cb, h('label', { class: 'listrow pick' }, cb, h('span', { class: 'grow' }, h('b', {}, p.name),
          have.has(p.id) ? h('small', {}, have.get(p.id) ? 'Switched on' : 'Not switched on yet') : null))];
      });
      const save = h('button', { onclick: async () => {
        save.disabled = true;
        try { await api(`/api/admin/tv/${encodeURIComponent(tv.id)}/access`, { users: boxes.filter(([, cb]) => cb.checked).map(([id]) => id) }); toast(`Saved who can use ${tv.name}`); }
        catch (ex) { toast(ex.message, 5000); }
        save.disabled = false;
      } }, 'Save');
      return h('div', { class: 'sharedtv' }, h('div', { class: 'inline' }, h('b', {}, tv.name), tv.kind_name),
        h('div', { class: 'list' }, boxes.map((b) => b[2])), h('div', { class: 'actions' }, save));
    }) : h('p', { class: 'hint' }, 'No shared TVs yet. To share one, choose "Shared" when you connect it.'));
}

// Access tokens let Home Assistant see and control this person's TVs.
function tokensCard(tokens) {
  const list = h('div', {}), shown = h('div', {});
  const reload = async () => { try { paintList((await api('/api/tokens')).tokens); } catch (ex) { toast(ex.message, 5000); } };
  const paintList = (toks) => put(list, toks.length ? h('div', { class: 'list' }, toks.map((t) => h('div', { class: 'listrow' },
    h('span', { class: 'grow' }, h('b', {}, t.name), h('small', {}, `Created ${day(t.created)} · ${t.last_used ? 'last used ' + dayTime(t.last_used) : 'not used yet'}`)),
    h('button', { class: 'ghost', onclick: async () => {
      if (!await confirmBox(`Delete "${t.name}"?`, 'Anything using this token, such as Home Assistant, stops working until you give it a new one.', 'Delete token')) return;
      try { await api('/api/tokens/delete', { id: t.id }); toast('Token deleted'); put(shown); reload(); } catch (ex) { toast(ex.message, 5000); }
    } }, 'Delete')))) : h('p', { class: 'hint' }, 'No tokens yet.'));
  paintList(tokens);
  const name = h('input', { type: 'text', value: 'Home Assistant', maxlength: 60, 'aria-label': 'Token name', autocomplete: 'off' });
  const create = h('button', { class: 'primary', type: 'submit' }, 'Create token');
  const form = h('form', { class: 'copyline plain', onsubmit: async (e) => {
    e.preventDefault(); create.disabled = true;
    try {
      const r = await api('/api/tokens', { name: name.value.trim() || 'Home Assistant' });
      const value = h('input', { type: 'text', readonly: true, value: r.token, 'aria-label': 'Your new token', onclick: (ev) => ev.target.select() });
      const copy = h('button', { type: 'button', onclick: async () => { try { await navigator.clipboard.writeText(r.token); toast('Token copied'); } catch { value.select(); } } }, 'Copy');
      put(shown, h('div', { class: 'moodnote tokenbox', role: 'status' }, h('b', {}, 'Copy this token now. It will not be shown again.'),
        h('div', { class: 'copyline' }, value, copy),
        h('p', { class: 'hint' }, 'Paste it into Home Assistant. If you lose it, delete it here and create a new one.')));
      reload();
    } catch (ex) { toast(ex.message, 5000); }
    create.disabled = false;
  } }, name, create);
  return cardBox('Home Assistant', 'Home Assistant can show your TVs and what is playing, and control them, using an access token. A token works like a password for these controls, so keep it private.',
    list, form, shown,
    h('p', { class: 'hint' }, 'Setup steps are in ', h('a', { class: 'link', href: 'https://github.com/daivikpatel9/SwiftRecs/blob/main/docs/HOME-ASSISTANT.md', target: '_blank', rel: 'noopener' }, 'docs/HOME-ASSISTANT.md on GitHub'), '.'));
}

// Follows a "play on this TV" job until it ends, passing each stage's label to onStage. Returns the last answer.
async function tvJobWait(job, onStage) {
  let r = null;
  for (let i = 0, misses = 0; i < 150 && ME; i++) {   // a cold TV can take about a minute
    await new Promise((res) => setTimeout(res, i < 20 ? 500 : 1000));   // quick at first: a TV that is on answers in a second or two
    try { r = await api(`/api/tv/job/${encodeURIComponent(job)}`); misses = 0; } catch (ex) { if (++misses > 4) throw ex; continue; }
    if (r.finished) break;
    onStage(r.label);
  }
  return r;
}

// One connected TV under "Play on…": wake it, open the app and start the title, with live progress.
// Below it, any other player app already open on that TV, as a smaller option that plays there straight away.
// With `resume` (progress worth carrying on from), the main action says where it resumes and "Play from beginning" sits under it.
function tvPlayRow(t, tv, resume = null) {
  const msg = h('p', { class: 'err', role: 'alert', hidden: true });
  // When a play does not go through (or the app cannot be told what to play), the TV's remote appears here, so the
  // person can finish the job by hand without fetching the real one.
  const rescue = h('div', { class: 'tvrescue' });
  const remote = () => put(rescue, h('p', { class: 'dim' }, `Use ${tv.name} from here:`), tvControls(tv.id));
  const remoteLink = () => put(rescue, h('a', { class: 'link', href: '#/remote' }, `Open the remote for ${tv.name}`));
  let busy = false;
  const option = (cls, label, idle, extra) => {
    const state = h('span', { class: 'dim' }, idle);
    const b = h('button', { class: cls, onclick: async () => {
      if (busy) return;
      busy = true; b.setAttribute('aria-busy', 'true'); msg.hidden = true; put(rescue);
      put(state, h('i', { class: 'spin-sm' }), 'Starting…');
      let r = null;
      try {
        const { job } = await api(tvPath(tv.id, 'play'), { type: t.type, id: t.id, ...extra });
        r = await tvJobWait(job, (label) => put(state, h('i', { class: 'spin-sm' }), label));
        const byHand = /cannot be told/.test(r?.message || '');
        if (r?.ok) { put(state, byHand ? 'App opened' : 'Playing'); toast(r.message || `Playing on ${tv.name}`, 5000); npSoon(); if (byHand) remote(); else remoteLink(); }
        else { put(state, r?.finished ? r.label : 'Could not play'); msg.textContent = r?.message || 'The TV took too long to answer. Try again.'; msg.hidden = false; remote(); }
      } catch (ex) { put(state, 'Could not play'); msg.textContent = ex.message; msg.hidden = false; remote(); }
      busy = false; b.removeAttribute('aria-busy');
    } }, label, state);
    return b;
  };
  const main = option('', h('span', {}, `${tv.name} · ${tv.kind_name}`), resume ? `Resumes at ${resumeAt(resume)}` : 'Wake and play', {});
  const fromStart = resume ? option('ghost tvother', h('span', {}, 'Play from beginning'), '', { from_start: true }) : null;
  const others = (tv.others || []).map((o) => option('ghost tvother',
    h('span', {}, `Use ${o.client || 'another app'} (open now)`, o.mine ? null : h('small', { class: 'dim' }, ` signed in as ${o.user || 'someone else'}`)),
    resume ? 'Resume' : 'Play', { session: o.session }));
  return h('div', { class: 'tvplay' }, main, fromStart, ...others, msg, rescue);
}

async function tvCommand(id, command) {
  try { return await api(tvPath(id, 'command'), { command }); } catch (ex) { toast(ex.message, 5000); return null; }
}
// Play/pause, skip and stop as key presses on the TV itself. For apps that never tell Remux what they are playing,
// so the full player never appears for them.
function tvMediaKeys(id) {
  const b = (command, label, d, cls = '') => h('button', { class: 'rbtn ' + cls, 'aria-label': label, title: label, onclick: () => tvCommand(id, command) }, icon(d));
  return h('div', { class: 'transport tvmedia', role: 'group', 'aria-label': 'Playback' },
    b('rewind', 'Rewind', IC.rewind), b('play_pause', 'Play or pause', IC.play, 'primary'), b('forward', 'Fast forward', IC.forward), b('stop', 'Stop', IC.stop));
}
// Power, arrows, OK, Back and Home for one TV.
function tvControls(id, after) {
  const send = async (command) => { const r = await tvCommand(id, command); if (r && after) after(command); };
  const b = (command, label, d, cls = '') => h('button', { class: 'rbtn ' + cls, 'aria-label': label, title: label, onclick: () => send(command) }, icon(d));
  return h('div', { class: 'tvctl' },
    h('div', { class: 'tvside' }, b('power', 'Power', IC.power)),
    h('div', { class: 'dpad', role: 'group', 'aria-label': 'Arrows' }, b('up', 'Up', IC.up, 'up'), b('left', 'Left', IC.left, 'left'),
      h('button', { class: 'rbtn ok', 'aria-label': 'OK', onclick: () => send('select') }, 'OK'), b('right', 'Right', IC.right, 'right'), b('down', 'Down', IC.down, 'down')),
    h('div', { class: 'tvside' }, b('back', 'Back', IC.back), b('home', 'Home', IC.home)));
}

// ------------------------------------------------------------------ now playing
// What the person's devices are playing. Polled every 5 seconds while the tab is visible; progress moves on locally in between.
const NP = { list: [], pick: null, timer: null, tick: null, soon: null, el: null, onupdate: null };
const clock = (s) => { s = Math.max(0, Math.round(s || 0)); const hr = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = String(s % 60).padStart(2, '0');
  return hr ? `${hr}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`; };
const npPos = (p) => (p.paused || !p._at ? p.position || 0 : Math.min(p.duration || Infinity, (p.position || 0) + (Date.now() - p._at) / 1000));
const npEpisode = (p) => (p.season != null && p.episode != null ? `S${p.season} E${p.episode}` : null);
const npTitle = (p) => (p.series ? [p.series, npEpisode(p), p.title].filter(Boolean).join(' · ') : p.title);
const npCurrent = () => NP.list.find((p) => p.session === NP.pick) || NP.list[0] || null;
function npSet(list) {
  const now = Date.now();
  NP.list = (list || []).map((p) => ({ ...p, _at: now }));
  npPaint();
}
async function npPoll() {
  if (!ME) return npStop();
  if (document.visibilityState !== 'visible') return;
  try { npSet((await api('/api/nowplaying')).playing); } catch { /* Remux unreachable: keep what is shown, try again next time */ }
}
function npStart() {
  if (!ME || NP.timer || document.visibilityState !== 'visible') return;
  npPoll(); NP.timer = setInterval(npPoll, 5000);
}
function npStop() {
  clearInterval(NP.timer); clearTimeout(NP.soon); NP.timer = null; NP.list = []; npPaint();
}
const npSoon = () => { clearTimeout(NP.soon); NP.soon = setTimeout(npPoll, 1500); };   // look again shortly after a command
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') npStart();
  else { clearInterval(NP.timer); NP.timer = null; }
});
function npPaint() {
  npBar().paint();
  if (NP.onupdate) NP.onupdate();
  const moving = NP.list.some((p) => !p.paused);
  if (moving && !NP.tick) NP.tick = setInterval(() => { NP.el?.progress(); if (NP.onupdate) NP.onupdate(); }, 1000);
  if (!moving && NP.tick) { clearInterval(NP.tick); NP.tick = null; }
}
// Sends a playback command. Pause, play and skips show at once and are put back if the device refuses.
async function npSend(p, command, value) {
  if (!p) return;
  const snap = { position: npPos(p), paused: p.paused };
  const now = Date.now();
  if (command === 'play_pause') { command = p.paused ? 'play' : 'pause'; Object.assign(p, { position: snap.position, _at: now, paused: !p.paused }); }
  if (command === 'forward' || command === 'rewind') Object.assign(p, { position: Math.max(0, Math.min(p.duration || Infinity, snap.position + (command === 'forward' ? 30 : -10))), _at: now });
  if (command === 'seek') Object.assign(p, { position: value, _at: now });
  if (command === 'mute') p.muted = !p.muted;
  npPaint();
  try { await api('/api/nowplaying/command', value === undefined ? { session: p.session, command } : { session: p.session, command, value }); }
  catch (ex) {
    Object.assign(p, { position: snap.position, paused: snap.paused, _at: Date.now() }); if (command === 'mute') p.muted = !p.muted;
    npPaint(); toast(ex.message, 5000);
  }
  npSoon();
}
// The compact bar: above the tab bar on phones, at the bottom of the window on wider screens. Tapping it opens the remote.
function npBar() {
  if (NP.el) return NP.el;
  const thumb = h('span', { class: 'npthumb' });
  const title = h('b', {}), sub = h('small', {});
  const line = h('i', {});
  const play = h('button', { class: 'ghost iconbtn', onclick: () => npSend(npCurrent(), 'play_pause') });
  const fwd = h('button', { class: 'ghost iconbtn npskip', 'aria-label': 'Forward 30 seconds', title: 'Forward 30 seconds', onclick: () => npSend(npCurrent(), 'forward') }, icon(IC.forward), h('small', {}, '30'));
  const open = clickable(h('div', { class: 'npmain', onclick: () => { const p = npCurrent(); if (p) go('#/remote/' + encodeURIComponent(p.session)); } }, thumb, h('span', { class: 'grow' }, title, sub)), 'Open the remote');
  const el = h('div', { class: 'npbar', role: 'region', 'aria-label': 'Now playing', hidden: true }, open, play, fwd, h('span', { class: 'npline' }, line));
  el.progress = () => { const p = npCurrent(); line.style.width = p && p.duration ? `${Math.min(100, (npPos(p) / p.duration) * 100)}%` : '0'; };
  el.paint = () => {
    const p = npCurrent();
    const show = !!(ME && p && HEAD && HEAD.head.isConnected && !(location.hash || '').startsWith('#/remote'));
    el.hidden = !show; document.body.classList.toggle('hasnp', show);
    if (!show) return;
    if (thumb.dataset.p !== (p.poster || '')) { thumb.dataset.p = p.poster || ''; put(thumb, p.poster ? h('img', { src: IMG + 'w92' + p.poster, alt: '' }) : icon(IC.tv)); }
    title.textContent = npTitle(p); title.title = npTitle(p);
    sub.textContent = p.device + (NP.list.length > 1 ? ` · ${NP.list.length - 1} more playing` : '');
    if (play.dataset.paused !== String(p.paused)) {
      play.dataset.paused = String(p.paused); put(play, icon(p.paused ? IC.play : IC.pause));
      play.setAttribute('aria-label', p.paused ? 'Play' : 'Pause'); play.title = p.paused ? 'Play' : 'Pause';
    }
    el.progress();
  };
  document.body.append(el);
  NP.el = el;
  return el;
}

// ------------------------------------------------------------------ remote
async function viewRemote(want) {
  const root = h('div', { class: 'pad remotepage' }, spinner());
  shell(root);
  if (want) NP.pick = want;
  try { npSet((await api('/api/nowplaying')).playing); } catch { /* fall back to the TVs below */ }
  let key = null, player = null;
  const paint = (force) => {
    if (!root.isConnected) { if (NP.onupdate === onUpdate) NP.onupdate = null; return; }
    const cur = npCurrent();
    const k = cur ? NP.list.map((p) => p.session).join('|') + '#' + cur.session : 'none';
    if (!force && k === key) return player?.update();
    if (player?.dragging()) return;   // never pull the slider out from under a finger
    key = k; player = null;
    if (!cur) return remoteTVs(root, () => key === 'none' && root.isConnected);
    if (NP.pick !== cur.session) NP.pick = cur.session;
    player = remotePlayer(cur.session);
    put(root, NP.list.length > 1 ? segmented('Choose a device', NP.list.map((p) => [p.session, p.device || 'Device']), cur.session, (s) => {
      NP.pick = s; history.replaceState(null, '', '#/remote/' + encodeURIComponent(s)); paint(true); }) : null, player, remoteReopens(cur.tv));
    player.update();
  };
  const onUpdate = () => paint();
  NP.onupdate = onUpdate;
  paint(true);
}

function remotePlayer(session) {
  const cur = () => NP.list.find((p) => p.session === session);
  const p0 = cur();
  const poster = h('div', { class: 'bigposter' });
  const title = h('h1', {}), sub = h('p', { class: 'dim' }), where = h('p', { class: 'hint' }), link = h('span', {});
  const slider = h('input', { type: 'range', min: 0, max: 1, step: 1, value: 0, 'aria-label': 'Position' });
  const elapsed = h('span', {}), left = h('span', {});
  let dragging = false;
  const times = (pos, dur) => { slider.style.setProperty('--pct', dur ? `${Math.min(100, (pos / dur) * 100)}%` : '0%'); elapsed.textContent = clock(pos); left.textContent = dur ? '-' + clock(dur - pos) : ''; slider.setAttribute('aria-valuetext', `${clock(pos)} of ${clock(dur)}`); };
  slider.addEventListener('input', () => { dragging = true; times(+slider.value, cur()?.duration || 0); });
  slider.addEventListener('change', () => { dragging = false; npSend(cur(), 'seek', Math.round(+slider.value)); });
  const btn = (command, label, d, cls = '', extra = null) => h('button', { class: 'rbtn ' + cls, 'aria-label': label, title: label, onclick: () => npSend(cur(), command) }, icon(d), extra);
  const play = h('button', { class: 'rbtn big primary', onclick: () => npSend(cur(), 'play_pause') });
  const mute = btn('mute', 'Mute', IC.mute);
  const vol = h('span', { class: 'hint' });
  const el = h('section', { class: 'remote' },
    poster, h('div', { class: 'remotetitle' }, title, sub, where, link),
    h('div', { class: 'seek' }, slider, h('div', { class: 'times' }, elapsed, left)),
    h('div', { class: 'transport' }, btn('rewind', 'Back 10 seconds', IC.rewind, '', h('small', {}, '10')), play, btn('forward', 'Forward 30 seconds', IC.forward, '', h('small', {}, '30'))),
    h('div', { class: 'transport' }, btn('previous', 'Previous', IC.prev), btn('stop', 'Stop', IC.stop), btn('next', 'Next', IC.next)),
    h('div', { class: 'transport' }, btn('volume_down', 'Volume down', IC.voldown), mute, btn('volume_up', 'Volume up', IC.volup)), vol,
    p0?.tv ? h('section', { class: 'statcard tvremote' }, h('header', {}, h('h3', {}, 'TV remote')), tvControls(p0.tv),
      h('div', { class: 'actions' }, tvRestartButton({ id: p0.tv, name: p0.device }, true), tvRestartButton({ id: p0.tv, name: p0.device }))) : null);
  el.dragging = () => dragging;
  el.update = () => {
    const p = cur();
    if (!p) return;
    if (poster.dataset.p !== (p.poster || '')) { poster.dataset.p = p.poster || ''; put(poster, p.poster ? h('img', { src: IMG + 'w342' + p.poster, alt: '' }) : icon(IC.tv)); }
    title.textContent = p.series || p.title;
    sub.textContent = p.series ? [npEpisode(p), p.title].filter(Boolean).join(' · ') : '';
    sub.hidden = !p.series;
    where.textContent = p.device ? `On ${p.device}` : '';
    const href = p.type && p.id ? `#/title/${p.type}/${p.id}` : '';
    if (link.dataset.href !== href) { link.dataset.href = href; put(link, href ? h('a', { class: 'link', href }, 'Open title page') : null); }
    const pos = npPos(p);
    if (!dragging) { slider.max = Math.max(1, p.duration || 0); slider.value = Math.round(pos); times(pos, p.duration); }
    slider.disabled = !p.duration;
    if (play.dataset.paused !== String(p.paused)) {
      play.dataset.paused = String(p.paused); put(play, icon(p.paused ? IC.play : IC.pause));
      play.setAttribute('aria-label', p.paused ? 'Play' : 'Pause'); play.title = p.paused ? 'Play' : 'Pause';
    }
    mute.classList.toggle('on', !!p.muted); mute.setAttribute('aria-pressed', String(!!p.muted));
    vol.textContent = p.muted ? 'Muted' : p.volume != null ? `Volume ${p.volume}%` : '';
  };
  return el;
}

// What a TV was last playing before the app was left: one button puts it back on, a little before where it stopped.
function tvReopenRow(tv, last, slot) {
  const name = last.series ? [last.series, npEpisode(last)].filter(Boolean).join(' · ') : last.title;
  const stopped = `Stopped at ${clock(last.position)}`;
  const sub = h('small', {}, stopped);
  const msg = h('p', { class: 'err', role: 'alert', hidden: true });
  const b = h('button', { class: 'primary', onclick: async () => {
    if (slot.dataset.busy) return;
    slot.dataset.busy = '1'; b.disabled = true; b.setAttribute('aria-busy', 'true'); msg.hidden = true;
    put(sub, h('i', { class: 'spin-sm' }), 'Starting…');
    try {
      const { job } = await api(tvPath(tv.id, 'reopen'), {});
      const r = await tvJobWait(job, (label) => put(sub, h('i', { class: 'spin-sm' }), label));
      if (r?.ok) { put(sub, 'Playing'); toast(r.message || `Playing on ${tv.name}`, 5000); npSoon(); }
      else { put(sub, stopped); msg.textContent = r?.message || 'The TV took too long to answer. Try again.'; msg.hidden = false; }
    } catch (ex) { put(sub, stopped); msg.textContent = ex.message; msg.hidden = false; }
    delete slot.dataset.busy; b.disabled = false; b.removeAttribute('aria-busy');
  } }, 'Reopen stream');
  return h('div', { class: 'reopen' }, h('span', { class: 'grow' }, h('b', { title: name }, name), sub), b, msg);
}

// "Restart app": close the TV's app, open it again and carry on where it was. For when the app stops responding.
function tvRestartButton(tv, stream) {
  const path = stream ? 'reopen' : 'restart';
  const b = h('button', { title: stream ? 'Load the stream again from where it is now' : 'Close the app on the TV, open it again and carry on where you were', onclick: async () => {
    if (b.disabled) return;
    const label = b.textContent;
    b.disabled = true; b.setAttribute('aria-busy', 'true');
    try {
      const { job } = await api(tvPath(tv.id, path), {});
      const r = await tvJobWait(job, (l) => { b.textContent = l + '…'; });
      toast(r?.ok ? (r.message || (stream ? 'The stream was restarted' : 'The app was restarted')) : (r?.message || 'The TV took too long to answer. Try again.'), 6000);
      npSoon();
    } catch (ex) { toast(ex.message, 6000); }
    b.textContent = label; b.disabled = false; b.removeAttribute('aria-busy');
  } }, stream ? 'Restart stream' : 'Restart app');
  return b;
}

// Under the player: "Reopen stream" for any TV that is not playing but has something to go back to, so the button is
// there even while another device is playing.
function remoteReopens(playingTv) {
  const box = h('div', { class: 'reopens' });
  api('/api/tv/states').then((r) => {
    if (!box.isConnected) return;
    // Every other connected TV keeps its own remote here, whether or not its app says what it is playing.
    put(box, (r.tvs || []).filter((s) => s.id !== playingTv).map((s) => {
      const slot = h('div', {});
      if (s.last) put(slot, tvReopenRow(s, s.last, slot));
      return h('section', { class: 'statcard tvremote' }, h('header', {}, h('h3', {}, s.name), h('span', {}, s.on === false ? 'Off' : 'On')), slot,
        tvControls(s.id), tvMediaKeys(s.id),
        h('div', { class: 'actions' }, h('button', { onclick: async (e) => { const b = e.currentTarget; b.disabled = true; if (await tvCommand(s.id, 'open_app')) toast(`Opening the app on ${s.name}`); b.disabled = false; } }, 'Open app'), tvRestartButton(s)));
    }));
  }).catch(() => { /* the player above still works */ });
  return box;
}

// Nothing playing: the person's TVs as plain remotes, with their state filled in once the TVs answer.
async function remoteTVs(root, current) {
  put(root, spinner());
  let tvs = [];
  try { tvs = (await api('/api/tv')).tvs.filter((tv) => tv.enabled); } catch { /* shown as no TVs */ }
  if (!current()) return;
  if (!tvs.length) return put(root, h('h1', { class: 'pagetitle' }, 'Remote'),
    empty('Nothing is playing', 'When something plays on one of your devices, you can pause it, skip and change the volume here.'),
    h('div', { class: 'centerline' }, h('a', { class: 'link', href: '#/tvs' }, 'Connect a TV to use this page as its remote')));
  const rows = new Map(), slots = new Map();
  const paintState = (s) => {
    const r = rows.get(s.id); if (!r) return;
    const text = s.state === 'playing' || s.state === 'paused' ? `${s.state === 'playing' ? 'Playing' : 'Paused'}${s.title ? ': ' + (s.series || s.title) : ''}`
      : s.state === 'idle' ? 'On' : s.state === 'off' ? 'Off' : s.error || 'Not answering';
    put(r, h('i', { class: 'dot' + (s.on ? '' : ' off') }), text);
    const slot = slots.get(s.id);
    if (slot && !slot.dataset.busy) put(slot, s.last ? tvReopenRow(s, s.last, slot) : null);
  };
  const refresh = (id) => setTimeout(async () => { try { paintState(await api(tvPath(id, 'state'))); } catch { /* keep the last state */ } }, 4000);
  put(root, h('h1', { class: 'pagetitle' }, 'Remote'), h('p', { class: 'dim' }, 'Nothing is playing right now. You can still use your TVs from here.'),
    tvs.map((tv) => {
      const state = h('p', { class: 'connline' }, h('i', { class: 'spin-sm' }), 'Checking…');
      const slot = h('div', {});
      rows.set(tv.id, state); slots.set(tv.id, slot);
      return h('section', { class: 'statcard tvremote' }, h('header', {}, h('h3', {}, tv.name), h('span', {}, tv.kind_name)), state, slot,
        tvControls(tv.id, (c) => { if (c === 'power') refresh(tv.id); }), tvMediaKeys(tv.id),
        h('div', { class: 'actions' }, h('button', { onclick: async (e) => { const b = e.currentTarget; b.disabled = true; if (await tvCommand(tv.id, 'open_app')) toast(`Opening the app on ${tv.name}`); b.disabled = false; } }, 'Open app'), tvRestartButton(tv)));
    }));
  try { (await api('/api/tv/states')).tvs.forEach(paintState); }
  catch (ex) { rows.forEach((r) => put(r, h('i', { class: 'dot off' }), ex.message)); }
}

// ------------------------------------------------------------------ router + boot
function route(force) {
  const seq = ++ROUTESEQ;
  let opened;
  try { opened = routeTo(force); } catch (ex) { opened = Promise.reject(ex); }
  if (opened && typeof opened.catch === 'function') opened.catch((ex) => {
    console.error(ex);
    if (seq !== ROUTESEQ || !ME || !document.querySelector('.spinner')) return;   // only a page still waiting to appear
    shell(empty('Could not load this page', (ex && ex.message) || 'Try again in a moment.'));
  });
}
function routeTo(force) {
  if (!ME) return;
  SEARCHSEQ++;
  const [, page = 'home', a, b] = (location.hash || '#/home').split('/');
  if (page === 'home' && a === 'releases') return location.replace('#/releases');   // the old "Release tracker" tab
  if (page === 'home') return viewHome(a || 'foryou');
  if (page === 'discover') return viewDiscover(a || 'mood');
  if (page === 'catalogs') return viewCatalogs(a, b);
  if (page === 'watchlist') return viewWatchlist();
  if (page === 'group') { let c = b; try { c = b && decodeURIComponent(b); } catch { /* used as typed */ } return a === 'join' ? viewGroupJoin(c || '') : a ? viewGroup(a) : viewGroupList(); }
  if (page === 'releases') return viewReleases(a);
  if (page === 'import') return viewImport();
  if (page === 'franchise' && a && b) return viewFranchise(a, b);
  if (page === 'person' && a) return viewPerson(a);
  if (page === 'history') return viewHistory();
  if (page === 'taste') return a === 'history' ? viewRateHistory() : a === 'rate' ? viewRateMore() : viewTaste();
  if (page === 'admin') return viewAdmin();
  if (page === 'profile') return viewProfile();
  if (page === 'preferences') return viewPreferences();
  if (page === 'tvs') return viewTVs();
  if (page === 'remote') { let s = null; try { s = a ? decodeURIComponent(a) : null; } catch { s = a; } return viewRemote(s); }
  if (page === 'title' && a && b) return viewTitle(a, b);
  if (page === 'search' && a) { let q = a; try { q = decodeURIComponent(a); } catch { /* shown as typed */ } return viewSearch(q); }
  viewHome('foryou');
}
window.addEventListener('hashchange', () => route());
// Rows of posters can be dragged sideways with a mouse. The wheel is left alone, so it always scrolls the page.
(() => {
  let strip = null, x0 = 0, left0 = 0, moved = false;
  document.addEventListener('pointerdown', (e) => {
    moved = false;
    if (e.pointerType !== 'mouse' || e.button !== 0) return;
    const s = e.target.closest && e.target.closest('.strip');
    if (!s || s.scrollWidth <= s.clientWidth) return;
    strip = s; x0 = e.clientX; left0 = s.scrollLeft;
  });
  document.addEventListener('pointermove', (e) => {
    if (!strip) return;
    const dx = e.clientX - x0;
    if (!moved && Math.abs(dx) < 6) return;       // a click with a slightly unsteady hand is still a click
    if (!moved) { moved = true; strip.classList.add('dragging'); const sel = window.getSelection(); if (sel) sel.removeAllRanges(); }
    strip.scrollLeft = left0 - dx;
  });
  const end = () => { if (!strip) return; strip.classList.remove('dragging'); strip = null; };
  document.addEventListener('pointerup', end);
  document.addEventListener('pointercancel', end);
  // The click that ends a drag must not open the poster it happened to end on.
  document.addEventListener('click', (e) => { if (!moved) return; moved = false; e.stopPropagation(); e.preventDefault(); }, true);
  document.addEventListener('dragstart', (e) => { if (e.target.closest && e.target.closest('.strip')) e.preventDefault(); });
})();
async function start() {
  try { ME = await api('/api/me'); } catch { return; }
  applyLook(); npStart();
  // People with no history and no answers yet go through the taste setup first.
  if (!ME.onboarded && ME.signals < 5) viewOnboarding(1); else route();
}
(async () => {
  try { CFG = await (await fetch('/api/config')).json(); document.title = CFG.name; applyLook(); } catch {}
  if (!CFG.configured) return viewSetup();
  const r = await fetch('/api/me');
  if (r.status === 401) viewLogin(); else start();
})();
