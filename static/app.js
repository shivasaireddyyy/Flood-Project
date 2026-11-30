const $ = s => document.querySelector(s);
let loc = null, last = null, timer = null, features = [];

async function api(path, opts) {
  const r = await fetch((window.API_BASE || '') + path, opts);
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch {} throw new Error(m); }
  return r.json();
}
function toast(m) { const t = $('#toast'); t.textContent = m; t.hidden = false; setTimeout(() => t.hidden = true, 3500); }
function setLoc(l) { loc = l; $('#locLabel').textContent = l.name; $('#results').innerHTML = ''; }
function needLoc() { if (!loc) { toast('Set your location first.'); return false; } return true; }
function color(l) { return { Low: '#30a14e', Moderate: '#ff9500', High: '#ff6b00', Severe: '#ff3b30' }[l]; }
function panel(html) { const p = $('#panel'); p.innerHTML = html; p.hidden = false; p.scrollIntoView({ behavior: 'smooth' }); }
const dir = p => `https://www.google.com/maps/dir/?api=1&destination=${p.lat},${p.lon}`;

$('#btnGps').onclick = () => navigator.geolocation
  ? navigator.geolocation.getCurrentPosition(
      p => setLoc({ lat: p.coords.latitude, lon: p.coords.longitude, name: 'My location' }),
      () => toast('Location is blocked. Search for a place instead.'))
  : toast('This browser has no location support.');

$('#searchForm').onsubmit = async e => {
  e.preventDefault();
  try {
    const r = await api('/api/geocode?q=' + encodeURIComponent($('#q').value));
    $('#results').innerHTML = r.length ? '' : '<p class="muted">No places found.</p>';
    r.forEach(p => { const b = document.createElement('button'); b.textContent = p.name; b.onclick = () => setLoc(p); $('#results').append(b); });
  } catch (err) { toast(err.message); }
};

document.querySelectorAll('.tile').forEach(t => t.onclick = () => ({ risk, safe, alerts, sos: sosPanel, data })[t.dataset.panel]());

async function assess() {
  last = await api(`/api/risk?lat=${loc.lat}&lon=${loc.lon}`);
  return last;
}
async function risk() {
  if (!needLoc()) return;
  panel('<p class="muted">Checking weather and river data…</p>');
  try {
    const r = await assess();
    panel(`<h2>Flood risk</h2><div class="score ${r.level}">${r.score}<small style="font-size:20px"> / 100</small></div>
      <b class="${r.level}">${r.level}</b><div class="bar"><i style="width:${r.score}%;background:${color(r.level)}"></i></div>
      ${Object.entries(r.factors).map(([k, v]) => `<div class="kv"><span>${k}</span><b>${v}</b></div>`).join('')}
      ${r.alerts.map(a => `<div class="alert">${a}</div>`).join('')}`);
    if (r.sos) startSos(true);
  } catch (e) { panel(`<p>${e.message}</p>`); }
}
async function alerts() {
  if (!needLoc()) return;
  try {
    const r = last || await assess();
    panel(`<h2>Alerts</h2><b class="${r.level}">${r.level} risk (${r.score}/100)</b>${r.alerts.map(a => `<div class="alert">${a}</div>`).join('')}`);
    if (r.sos) startSos(true);
  } catch (e) { panel(`<p>${e.message}</p>`); }
}
async function safe() {
  if (!needLoc()) return;
  panel('<p class="muted">Finding safe houses…</p>');
  try {
    let r = await api(`/api/nearby?lat=${loc.lat}&lon=${loc.lon}&kind=shelter&radius=15000`);
    if (!r.length) r = await api(`/api/nearby?lat=${loc.lat}&lon=${loc.lon}&kind=shelter&radius=40000`);
    panel(`<h2>Nearby safe houses</h2>${r.length ? r.map(p => `<div class="item"><b>${p.name}</b><small>${p.km} km away${p.type ? ' · ' + p.type : ''}</small>
      <a href="${dir(p)}" target="_blank">Directions</a>${p.phone ? `<a href="tel:${p.phone}">Call</a>` : ''}</div>`).join('')
      : '<p>No shelters found within 40 km in the map data. Contact your local disaster management office or call 112.</p>'}`);
  } catch (e) { panel(`<p>${e.message}</p>`); }
}
function sosPanel() {
  if (!needLoc()) return;
  panel('<h2>SOS</h2><button class="bigsos" id="sosNow">Send SOS now</button><p class="muted">Logs your location and shows the nearest police stations to call. Sends automatically when risk is Severe.</p><div id="sosOut"></div>');
  $('#sosNow').onclick = () => sendSos(false);
}
function startSos(auto) {
  if (timer) return;
  let n = 10; $('#count').textContent = n; $('#sosBar').hidden = false;
  timer = setInterval(() => { n--; $('#count').textContent = n; if (n <= 0) { stopSos(); sendSos(true); } }, 1000);
}
function stopSos() { clearInterval(timer); timer = null; $('#sosBar').hidden = true; }
$('#cancelSos').onclick = () => { stopSos(); toast('SOS cancelled.'); };

async function sendSos(auto) {
  try {
    const r = await api('/api/sos', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lat: loc.lat, lon: loc.lon, score: last ? last.score : 0, auto }) });
    const msg = encodeURIComponent(`FLOOD SOS. I need help at https://maps.google.com/?q=${loc.lat},${loc.lon}`);
    panel(`<h2>SOS sent</h2><p>Your location was logged. Now alert people directly:</p>
      <div class="item"><a href="tel:112">Call 112</a><a href="sms:112?body=${msg}">Text 112 my location</a></div>
      ${r.stations.map(s => `<div class="item"><b>${s.name}</b><small>${s.km} km away</small><a href="${dir(s)}" target="_blank">Directions</a>${s.phone ? `<a href="tel:${s.phone}">Call</a>` : ''}</div>`).join('')}`);
  } catch (e) { toast(e.message); }
}

function data() {
  panel(`<h2>Your own dataset</h2><p class="muted">Upload any CSV with a flood column (1/0, yes/no, or a probability). Numeric columns become inputs.</p>
    <div class="row"><input type="file" id="csv" accept=".csv"><input id="target" placeholder="Target column (optional)"></div>
    <p><button class="pill" id="train">Train model</button></p><div id="trainOut"></div>`);
  $('#train').onclick = async () => {
    const f = $('#csv').files[0]; if (!f) return toast('Choose a CSV file first.');
    const fd = new FormData(); fd.append('file', f); fd.append('target', $('#target').value);
    $('#trainOut').innerHTML = '<p class="muted">Training…</p>';
    try {
      const r = await api('/api/train', { method: 'POST', body: fd }); features = r.features;
      $('#trainOut').innerHTML = `<p><b>${r.metric}: ${r.score}</b> on ${r.rows} rows. Target: ${r.target}</p>
        ${features.map(k => `<div class="field"><label>${k}</label><input type="number" step="any" data-k="${k}" value="${r.defaults[k]}"></div>`).join('')}
        <p><button class="pill" id="pred">Predict</button></p><div id="predOut"></div>`;
      $('#pred').onclick = async () => {
        const values = {}; document.querySelectorAll('[data-k]').forEach(i => values[i.dataset.k] = i.value);
        try {
          const p = await api('/api/predict-model', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ values }) });
          $('#predOut').innerHTML = `<div class="score ${p.level}">${p.score}<small style="font-size:20px"> / 100</small></div><b class="${p.level}">${p.level}</b>`;
        } catch (e) { toast(e.message); }
      };
    } catch (e) { $('#trainOut').innerHTML = `<p>${e.message}</p>`; }
  };
}
