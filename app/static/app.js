// Single-page interface: sign in, taste setup, recommendation rows, title sheet with remote play.
const IMG = 'https://image.tmdb.org/t/p/';
const $app = document.getElementById('app');
const $modal = document.getElementById('modal');
const $toast = document.getElementById('toast');
let CFG = { name: 'Picks', languages: {} };
let ME = null;

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') el.className = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid.nodeType ? kid : document.createTextNode(kid));
  return el;
}
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (r.status === 401 && path !== '/api/login') { ME = null; viewLogin(); throw new Error('signed out'); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || 'Something went wrong');
  return data;
}
function toast(msg, ms = 3200) {
  $toast.textContent = msg; $toast.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => ($toast.hidden = true), ms);
}
const spinner = () => h('div', { class: 'spinner' });
const brand = () => { const m = CFG.name.match(/^(.*?)([A-Z][a-z]+)$/) || [0, CFG.name, '']; return [m[1], h('span', {}, m[2])]; };

function poster(it, onclick, extra) {
  return h('div', { class: 'poster ' + (extra?.cls || ''), onclick, title: it.title },
    it.poster ? h('img', { src: IMG + 'w342' + it.poster, alt: it.title, loading: 'lazy' }) : null,
    h('div', { class: 'tag' }, it.type === 'tv' ? 'Series' : 'Movie'),
    h('div', { class: 'cap' }, it.title + (it.year ? ` (${it.year})` : '')),
    extra?.kids || null);
}

// ------------------------------------------------------------------ sign in
function viewLogin() {
  const user = h('input', { type: 'text', placeholder: 'Remux username', autocomplete: 'username' });
  const pass = h('input', { type: 'password', placeholder: 'Password', autocomplete: 'current-password' });
  const err = h('div', { class: 'err' });
  const btn = h('button', { class: 'primary', type: 'submit' }, 'Sign in');
  const form = h('form', { class: 'card', onsubmit: async (e) => {
    e.preventDefault(); btn.disabled = true; err.textContent = '';
    try { await api('/api/login', { username: user.value, password: pass.value }); await start(); }
    catch (ex) { err.textContent = ex.message; btn.disabled = false; }
  } }, h('h1', {}, brand()), h('div', { class: 'dim' }, 'Sign in with your streaming account. No new account needed.'), user, pass, err, btn);
  $app.replaceChildren(h('div', { class: 'center' }, form));
  user.focus();
}

// ------------------------------------------------------------------ connection setup (first run, or admin)
async function viewSetup(editing = false) {
  const cur = editing ? await api('/api/settings') : {};
  const f = (ph, val = '', type = 'text') => h('input', { type, placeholder: ph, value: val, autocomplete: 'off' });
  const url = f('Remux address, e.g. http://192.168.1.10:3020', cur.remux_url);
  const key = f(cur.has_remux_api_key ? 'Remux API key (saved - leave blank to keep)' : 'Remux API key', '', 'password');
  const tm = f(cur.has_tmdb_api_key ? 'TMDB API key (saved - leave blank to keep)' : 'TMDB API key (free)', '', 'password');
  const ext = f('Optional: Remux address from outside your home', cur.remux_external_url !== cur.remux_url ? cur.remux_external_url : '');
  const err = h('div', { class: 'err' });
  const btn = h('button', { class: 'primary', type: 'submit' }, 'Test and save');
  const form = h('form', { class: 'card', style: 'width:min(520px,100%)', onsubmit: async (e) => {
    e.preventDefault(); btn.disabled = true; err.textContent = ''; btn.textContent = 'Checking...';
    try {
      const r = await api('/api/setup', { remux_url: url.value, remux_api_key: key.value, tmdb_api_key: tm.value, remux_external_url: ext.value });
      CFG.configured = true; toast(`Connected. Found ${r.users} Remux users.`);
      editing ? viewHome() : viewLogin();
    } catch (ex) { err.textContent = ex.message; }
    btn.disabled = false; btn.textContent = 'Test and save';
  } }, h('h1', {}, brand()), h('div', { class: 'dim' }, editing ? 'Connection settings' : 'Welcome. Connect SwiftRecs to your Remux server to get started.'),
    url, h('div', { class: 'note' }, 'Create the API key in the Remux dashboard under API keys. It lets SwiftRecs read watch history for every user.'), key,
    h('div', { class: 'note' }, 'A free TMDB key supplies posters, details and discovery.'), tm, ext, err, btn,
    editing ? h('button', { class: 'ghost', type: 'button', onclick: () => viewHome() }, 'Cancel') : null);
  $app.replaceChildren(h('div', { class: 'center' }, form));
}

// ------------------------------------------------------------------ taste setup
async function viewOnboarding(step = 1) {
  const steps = h('div', { class: 'steps' }, [1, 2, 3].map((i) => h('i', { class: i <= step ? 'on' : '' })));
  const wrap = h('div', { class: 'wizard' });
  const bar = h('div', { class: 'bar' });
  $app.replaceChildren(wrap, bar);

  if (step === 1) {
    const langs = { ...(ME.langs || {}) };
    const chips = Object.entries(CFG.languages).map(([code, name]) => {
      const chip = h('div', { class: 'chip', onclick: () => {
        langs[code] = langs[code] === 1 ? 0 : langs[code] === 0.5 ? 1 : 0.5; paint(); } });
      const paint = () => {
        const v = langs[code] || 0;
        chip.className = 'chip' + (v === 1 ? ' s2' : v === 0.5 ? ' s1' : '');
        chip.replaceChildren(name, v ? h('small', {}, v === 1 ? 'a lot' : 'sometimes') : '');
      };
      paint(); return chip;
    });
    wrap.append(h('h1', {}, `Hi ${ME.name}, what do you watch in?`), steps,
      h('div', { class: 'dim' }, 'Tap once for "sometimes", twice for "a lot". This sets how your rows are mixed.'),
      h('div', { class: 'chips' }, chips));
    bar.append(h('span', { class: 'dim' }, 'Step 1 of 3'), h('button', { class: 'primary', onclick: async () => {
      const picked = Object.fromEntries(Object.entries(langs).filter(([, v]) => v > 0));
      if (!Object.keys(picked).length) return toast('Pick at least one language');
      await api('/api/profile/languages', { langs: picked }); ME.langs = picked; viewOnboarding(2);
    } }, 'Next'));
  }

  if (step === 2) {
    const picked = new Set(ME.groups || []);
    const box = h('div', { class: 'groups' }, spinner());
    wrap.append(h('h1', {}, 'What are you usually in the mood for?'), steps,
      h('div', { class: 'dim' }, 'Pick as many as you like.'), box);
    bar.append(h('button', { class: 'ghost', onclick: () => viewOnboarding(1) }, 'Back'), h('button', { class: 'primary', onclick: async () => {
      await api('/api/profile/groups', { groups: [...picked] }); ME.groups = [...picked]; viewOnboarding(3);
    } }, 'Next'));
    const { groups } = await api('/api/onboarding/groups');
    box.replaceChildren(...groups.map((g) => {
      const el = h('div', { class: 'group' + (picked.has(g.key) ? ' on' : ''), onclick: () => {
        picked.has(g.key) ? picked.delete(g.key) : picked.add(g.key); el.classList.toggle('on'); } },
        h('div', { class: 'ex' }, g.examples.map((e) => h('img', { src: IMG + 'w185' + e.poster, alt: e.title, loading: 'lazy' }))),
        h('b', {}, g.label));
      return el;
    }));
  }

  if (step === 3) {
    let count = 0;
    const counter = h('span', { class: 'dim' });
    const paintCount = () => (counter.textContent = count ? `${count} rated - more means better picks` : 'Rate a few you have seen');
    const grid = h('div', { class: 'grid' });
    const search = h('input', { type: 'search', placeholder: 'Search for a favourite...' });
    const more = h('button', { onclick: () => load() }, 'Show me more');
    const ratable = (it) => {
      let state = null;
      const el = poster(it, () => { if (!el.querySelector('.votes')) el.append(votes); });
      const set = async (value) => {
        votes.remove(); if (!state && value !== 'clear') count++; if (state && value === 'clear') count--;
        state = value === 'clear' ? null : value; paintCount();
        el.className = 'poster ' + (state || '');
        el.querySelector('.mark')?.remove();
        if (state) el.append(h('div', { class: 'mark' }, { love: 'Loved', ok: 'Fine', no: 'No' }[state]));
        await api('/api/rate', { type: it.type, id: it.id, value, source: 'onboard' });
      };
      const btn = (label, v) => h('button', { onclick: (e) => { e.stopPropagation(); set(v); } }, label);
      const votes = h('div', { class: 'votes' }, btn('Loved it', 'love'), btn('It was fine', 'ok'), btn('Not for me', 'no'), btn("Haven't seen", 'clear'));
      return el;
    };
    const load = async () => {
      more.disabled = true;
      const { items, rated } = await api('/api/onboarding/titles');
      count = rated; paintCount();
      grid.replaceChildren(...items.map(ratable)); more.disabled = false; window.scrollTo({ top: 0 });
    };
    let timer;
    search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(async () => {
      if (!search.value.trim()) return load();
      const { items } = await api('/api/search?q=' + encodeURIComponent(search.value));
      grid.replaceChildren(...items.map(ratable));
    }, 350); });
    wrap.append(h('h1', {}, 'Tap the ones you have seen'), steps,
      h('div', { class: 'dim' }, 'Say how you felt about each. "Show me more" adapts to what you loved.'),
      h('div', { style: 'margin-top:14px' }, search), grid, h('div', { style: 'margin-top:18px;text-align:center' }, more));
    bar.append(h('button', { class: 'ghost', onclick: () => viewOnboarding(2) }, 'Back'), counter,
      h('button', { class: 'primary', onclick: async () => { await api('/api/onboarding/done', {}); ME.onboarded = true; viewHome(true); } }, 'See my picks'));
    grid.append(spinner()); await load();
  }
}

// ------------------------------------------------------------------ home
function header() {
  const search = h('input', { type: 'search', placeholder: 'Search any movie or series' });
  let timer;
  search.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => {
    search.value.trim() ? viewSearch(search.value) : viewHome(); }, 400); });
  return h('header', { class: 'top' }, h('div', { class: 'brand', onclick: () => viewHome() }, brand()), search,
    h('button', { onclick: viewProfile }, 'My taste'),
    ME?.is_admin ? h('button', { onclick: () => viewSetup(true) }, 'Settings') : null,
    h('button', { class: 'ghost', onclick: async () => { await api('/api/logout', {}); ME = null; viewLogin(); } }, 'Sign out'));
}
let HEAD = null;
function shell(...content) {
  HEAD = HEAD || header();
  const main = h('main', {}, content);
  $app.replaceChildren(HEAD, main);
  return main;
}
async function viewHome(refresh = false) {
  const main = shell(spinner());
  try {
    const { rows } = await api('/api/recs' + (refresh ? '?refresh=1' : ''));
    if (!rows.length) return main.replaceChildren(h('div', { class: 'empty' }, 'No picks yet. Open "My taste" and rate a few titles.'));
    main.replaceChildren(...rows.map((row) => h('section', { class: 'row' }, h('h2', {}, row.title),
      row.subtitle ? h('div', { class: 'sub' }, row.subtitle) : null,
      h('div', { class: 'strip' }, row.items.map((it) => poster(it, () => openTitle(it)))))));
  } catch (ex) { main.replaceChildren(h('div', { class: 'empty' }, ex.message)); }
}
async function viewSearch(q) {
  const main = shell(spinner());
  const { items } = await api('/api/search?q=' + encodeURIComponent(q));
  main.replaceChildren(h('div', { class: 'pad' }, h('h2', {}, `Results for "${q}"`),
    items.length ? h('div', { class: 'grid' }, items.map((it) => poster(it, () => openTitle(it)))) : h('div', { class: 'empty' }, 'Nothing found')));
}

// ------------------------------------------------------------------ title sheet + remote play
function closeModal() { $modal.hidden = true; $modal.replaceChildren(); }
$modal.addEventListener('click', (e) => { if (e.target === $modal) closeModal(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeModal(); });

async function openTitle(it) {
  const body = h('div', { class: 'body' }, spinner());
  const sheet = h('div', { class: 'sheet' },
    h('div', { class: 'hero', style: it.backdrop ? `background-image:url(${IMG}w780${it.backdrop})` : '' },
      h('button', { class: 'x', onclick: closeModal, 'aria-label': 'Close' }, 'X')), body);
  $modal.replaceChildren(sheet); $modal.hidden = false;
  const t = await api(`/api/title/${it.type}/${it.id}`);
  const meta = [t.year, t.type === 'tv' ? (t.seasons ? `${t.seasons} season${t.seasons > 1 ? 's' : ''}` : 'Series') : (t.runtime ? `${t.runtime} min` : 'Movie'),
    (CFG.languages[t.lang] || t.lang.toUpperCase()), t.genre_names.join(', '), t.vote ? `${t.vote.toFixed(1)} / 10` : null].filter(Boolean).join('  |  ');
  const people = [t.directors.length ? `By ${t.directors.join(', ')}` : null, t.cast.length ? `With ${t.cast.join(', ')}` : null].filter(Boolean).join('. ');
  const panel = h('div', {});
  let mine = t.mine.thumb ?? t.mine.onboard;
  const up = h('button', {}, 'More like this'), down = h('button', {}, 'Not for me');
  const paint = () => { up.className = mine > 0.5 ? 'on-good' : ''; down.className = mine < 0 ? 'on-bad' : ''; };
  const vote = async (value) => {
    const cur = mine > 0.5 ? 'love' : mine < 0 ? 'no' : null;
    const next = cur === value ? 'clear' : value;
    await api('/api/rate', { type: t.type, id: t.id, value: next, source: 'thumb' });
    mine = next === 'love' ? 1 : next === 'no' ? -0.8 : undefined; paint();
    toast(next === 'clear' ? 'Feedback removed' : 'Got it - your picks will adjust');
  };
  up.onclick = () => vote('love'); down.onclick = () => vote('no'); paint();
  body.replaceChildren(h('h1', {}, t.title), h('div', { class: 'meta' }, meta),
    it.why ? h('div', { class: 'why' }, it.why) : null,
    h('div', {}, t.overview || 'No description available.'), people ? h('div', { class: 'note' }, people) : null,
    h('div', { class: 'actions' },
      h('button', { class: 'primary', onclick: () => showDevices(t, panel) }, 'Play on...'),
      h('button', { onclick: (e) => openInRemux(t, e.target) }, 'Open in Remux'), up, down), panel);
}
async function openInRemux(t, btn) {
  btn.disabled = true; btn.textContent = 'Finding it...';
  try { const { url } = await api('/api/resolve', { type: t.type, id: t.id }); window.open(url, '_blank'); }
  catch (ex) { toast(ex.message, 5000); }
  btn.disabled = false; btn.textContent = 'Open in Remux';
}
async function showDevices(t, panel) {
  panel.replaceChildren(spinner());
  try {
    const { devices } = await api('/api/devices');
    if (!devices.length) return panel.replaceChildren(h('div', { class: 'note' },
      'No controllable devices found. Open your player app (Moonfin, Swiftfin or the web player) on the device, sign in, then try again.'),
      h('button', { onclick: () => showDevices(t, panel) }, 'Refresh devices'));
    panel.replaceChildren(h('div', { class: 'devices' }, devices.map((d) => {
      const b = h('button', { onclick: async () => {
        b.disabled = true; b.lastChild.textContent = 'Starting...';
        try {
          const r = await api('/api/play', { type: t.type, id: t.id, session_id: d.id });
          b.lastChild.textContent = r.confirmed ? 'Playing' : 'Sent';
          toast(r.confirmed ? `Playing on ${d.device}` : `Sent to ${d.device}, but it has not started. Make sure the app is open on that device.`, 5000);
        } catch (ex) { b.lastChild.textContent = 'Failed'; toast(ex.message, 5000); }
        b.disabled = false;
      } }, h('span', {}, `${d.device} - ${d.client}` + (d.user && d.user !== ME.name ? ` (${d.user})` : '')),
        h('span', { class: 'dim' }, d.playing ? `Now: ${d.playing}` : 'Play here'));
      return b;
    })));
  } catch (ex) { panel.replaceChildren(h('div', { class: 'note' }, ex.message)); }
}

// ------------------------------------------------------------------ taste profile page
async function viewProfile() {
  const main = shell(spinner());
  const p = await api('/api/profile');
  const meter = (label, v, max = 1) => h('div', { class: 'meter' }, h('span', {}, label),
    h('span', {}, h('i', { class: v < 0 ? 'neg' : '', style: `width:${Math.round(Math.min(1, Math.abs(v) / max) * 100)}%` })),
    h('span', { class: 'dim' }, max === 1 && v <= 1 && v >= 0 && label in {} ? '' : (Math.round(v * 100) + '%')));
  const label = { onboard: 'You said', thumb: 'Feedback', watch: 'Watched', favorite: 'Favourite', abandon: 'Stopped early',
    progress: 'In progress', rating: 'Rated', watchlist: 'Watchlist', rewatch: 'Rewatched' };
  const titles = p.titles.map((t) => poster(t, () => openTitle(t), {
    cls: t.weight >= 0.8 ? 'love' : t.weight < 0 ? 'no' : 'ok',
    kids: h('div', { class: 'mark' }, label[t.source] || t.source) }));
  main.replaceChildren(h('div', { class: 'pad' },
    h('h1', {}, `${ME.name}'s taste`),
    h('div', { class: 'dim' }, `${p.profile.liked || 0} liked, ${p.profile.disliked || 0} disliked. Built from what you told us and what you watch.`),
    h('div', { class: 'actions', style: 'margin-top:14px' },
      h('button', { class: 'primary', onclick: () => viewOnboarding(3) }, 'Rate more titles'),
      h('button', { onclick: () => viewOnboarding(1) }, 'Change languages and moods'),
      h('button', { onclick: () => viewHome(true) }, 'Rebuild my picks')),
    h('div', { class: 'cols' },
      h('div', { class: 'box' }, h('h3', {}, 'Language mix'), p.profile.languages?.length
        ? p.profile.languages.map((l) => meter(l.name, l.share)) : h('div', { class: 'dim' }, 'Not set yet')),
      h('div', { class: 'box' }, h('h3', {}, 'Genres'), p.profile.genres?.length
        ? p.profile.genres.slice(0, 12).map((g) => meter(g.name, g.score)) : h('div', { class: 'dim' }, 'Not enough data yet'))),
    h('h2', { style: 'margin-top:26px' }, 'What this is based on'),
    titles.length ? h('div', { class: 'grid' }, titles) : h('div', { class: 'empty' }, 'Nothing yet')));
}

// ------------------------------------------------------------------ boot
async function start() {
  try { ME = await api('/api/me'); } catch { return; }
  HEAD = null;
  // Skip the setup for people who already have a watch history to learn from.
  if (!ME.onboarded && ME.signals < 5) viewOnboarding(1); else viewHome();
}
(async () => {
  try { CFG = await (await fetch('/api/config')).json(); document.title = CFG.name; } catch {}
  if (!CFG.configured) return viewSetup();
  const r = await fetch('/api/me');
  if (r.status === 401) viewLogin(); else start();
})();
