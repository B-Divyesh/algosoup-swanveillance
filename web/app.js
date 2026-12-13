/* Swanveillance console. Plain JS, no build step.
   All text that comes from map data or the model is escaped before it touches the DOM. */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const safeUrl = (u) => {
    if (typeof u !== 'string' || !u.trim()) return '';
    try {
      const x = new URL(u, location.origin); // base lets our own /evidence/... paths resolve
      return x.protocol === 'http:' || x.protocol === 'https:' ? x.href : '';
    } catch (e) { return ''; }
  };
  const fmtM = (m) => (m == null ? '' : `${Math.round(m)} m`);
  const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || `${one}s`)}`;
  const pct = (c) => `${Math.round((c || 0) * 100)}%`;
  const params = new URLSearchParams(location.search);

  // Never fail silently: a script error is shown on screen.
  window.addEventListener('error', (e) => {
    const box = document.getElementById('boot-lines');
    const boot = document.getElementById('boot');
    if (!box || !boot) return;
    const l = document.createElement('div');
    l.className = 'l'; l.style.opacity = 1; l.style.color = '#ff4d5e'; l.style.display = 'block';
    l.textContent = `ERROR: ${e.message || 'script error'}${e.filename ? ` (${e.filename.split('/').pop()}:${e.lineno})` : ''}`;
    box.appendChild(l);
    boot.classList.remove('gone');
  });
  if (params.get('hold')) {
    // Dev aid for headless screenshots: a parser-blocking script delays the load event.
    document.write(`<script src="/api/hold?s=${encodeURIComponent(params.get('hold'))}"><\/script>`);
  }

  // The five official test sites from the Swans brief come first, then extra demo sites.
  const SITES = [
    ['#1 Austin TX · South Congress Ave (commercial)', 30.2496, -97.7494],
    ['#2 Phoenix AZ · Camelback Rd & 16th St (commercial)', 33.5093, -112.0475],
    ['#3 Atlanta GA · Peachtree St, Midtown (commercial)', 33.7815, -84.3836],
    ['#4 Houston TX · W 14th St, Heights (residential)', 29.7966, -95.3985],
    ['#5 Columbus OH · Arden Rd, Clintonville (residential)', 40.0384, -83.0153],
    ['Las Vegas NV · Las Vegas Blvd & Flamingo Rd', 36.1147, -115.1728],
    ['Miami FL · Biscayne Blvd & NE 36th St', 25.8100, -80.1895],
    ['Los Angeles CA · Sunset Blvd & Vine St', 34.0981, -118.3267],
    ['Philadelphia PA · Broad St & Girard Ave', 39.9712, -75.1599],
  ];

  const STAGES = [
    ['map', 'MAP DATA'], ['addresses', 'MAILING ADDRESSES'], ['public', 'PUBLIC TRAFFIC CAMERAS'],
    ['imagery', 'STREET-LEVEL PHOTOS'], ['vision', 'CAMERA DETECTION'],
  ];

  const state = {
    id: null, version: 0, data: null, status: 'idle', tab: 'businesses', sel: null, config: {},
    feedCount: 0, orbit: true, three: true, sat: false, picking: false, userMoved: false, evIndex: 0,
    pollTimer: null, mapReady: false, counters: {}, items: [], crash: null, seenCams: new Set(),
  };

  // ------------------------------------------------------------------ geodesy
  const R = 6371008.8;
  const rad = (d) => (d * Math.PI) / 180;
  const deg = (r) => (r * 180) / Math.PI;
  function dest(lat, lon, brg, d) {
    const p1 = rad(lat), l1 = rad(lon), b = rad(brg), a = d / R;
    const p2 = Math.asin(Math.sin(p1) * Math.cos(a) + Math.cos(p1) * Math.sin(a) * Math.cos(b));
    const l2 = l1 + Math.atan2(Math.sin(b) * Math.sin(a) * Math.cos(p1), Math.cos(a) - Math.sin(p1) * Math.sin(p2));
    return [deg(l2), deg(p2)];
  }
  function distBrg(lat1, lon1, lat2, lon2) {
    const p1 = rad(lat1), p2 = rad(lat2), dl = rad(lon2 - lon1);
    const a = Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
    const d = 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
    const y = Math.sin(dl) * Math.cos(p2), x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
    return [d, (deg(Math.atan2(y, x)) + 360) % 360];
  }
  const circle = (lat, lon, r, n = 96) => Array.from({ length: n + 1 }, (_, i) => dest(lat, lon, (i * 360) / n, r));
  function sector(lat, lon, r, from, to, steps = 6) {
    const pts = [[lon, lat]];
    for (let i = 0; i <= steps; i++) pts.push(dest(lat, lon, from + ((to - from) * i) / steps, r));
    pts.push([lon, lat]);
    return pts;
  }
  const fc = (features) => ({ type: 'FeatureCollection', features });
  const feat = (type, coordinates, properties = {}) => ({ type: 'Feature', properties, geometry: { type, coordinates } });
  const EMPTY = fc([]);

  // ------------------------------------------------------------------ map
  // Basemap: OpenFreeMap's dark vector style (free, no key). If it cannot be reached,
  // fall back to Esri's dark grey raster tiles.
  const FALLBACK_STYLE = {
    version: 8,
    sources: { base: { type: 'raster', tileSize: 256, maxzoom: 16, tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}'], attribution: 'Esri, HERE, Garmin, © OpenStreetMap contributors' } },
    layers: [{ id: 'bg', type: 'background', paint: { 'background-color': '#04060a' } }, { id: 'base', type: 'raster', source: 'base' }],
  };
  const map = new maplibregl.Map({
    container: 'map',
    style: 'https://tiles.openfreemap.org/styles/dark',
    center: [-98.5, 39.3], zoom: 3.5, pitch: 0, maxPitch: 70, attributionControl: { compact: true },
    preserveDrawingBuffer: params.has('hold'), // only needed so headless screenshots capture the canvas
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: true, visualizePitch: true }), 'bottom-right');

  let ticking = false;
  function addOverlays() {
    if (map.getSource('ring')) return;
    if (map.getLayer('building')) map.setPaintProperty('building', 'fill-opacity', 0.25);
    map.addSource('sat', { type: 'raster', tileSize: 256, maxzoom: 19, tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'], attribution: 'Imagery © Esri and its data providers' });
    map.addLayer({ id: 'sat', type: 'raster', source: 'sat', layout: { visibility: state.sat ? 'visible' : 'none' }, paint: { 'raster-saturation': -0.45, 'raster-brightness-max': 0.72 } });
    for (const id of ['ring', 'scope', 'beam', 'pulse', 'buildings', 'cone', 'rays', 'coverage', 'cflow', 'replayline', 'frames', 'tracers', 'bases', 'stems', 'pillar']) {
      map.addSource(id, { type: 'geojson', data: EMPTY });
    }
    // Ground plane first, then everything extruded, so 3D shapes sit in front of what is on the ground.
    map.addLayer({ id: 'beam', type: 'fill', source: 'beam', paint: { 'fill-color': '#35e1d0', 'fill-opacity': ['get', 'o'] } });
    map.addLayer({ id: 'ring-fill', type: 'fill', source: 'ring', paint: { 'fill-color': '#35e1d0', 'fill-opacity': 0.035 } });
    map.addLayer({ id: 'scope', type: 'line', source: 'scope', paint: { 'line-color': '#35e1d0', 'line-width': ['get', 'w'], 'line-opacity': ['get', 'o'] } });
    map.addLayer({ id: 'ring', type: 'line', source: 'ring', paint: { 'line-color': '#35e1d0', 'line-width': 1.4, 'line-opacity': 0.8, 'line-dasharray': [3, 2] } });
    map.addLayer({ id: 'pulse', type: 'line', source: 'pulse', paint: { 'line-color': '#ff4d5e', 'line-width': 1.6, 'line-opacity': ['get', 'o'] } });
    map.addLayer({ id: 'cone', type: 'fill', source: 'cone', paint: { 'fill-color': ['get', 'c'], 'fill-opacity': ['get', 'o'] } });
    map.addLayer({
      id: 'bld-line', type: 'line', source: 'buildings',
      paint: { 'line-color': ['match', ['get', 'role'], 'premises', '#f5a623', 'selected', '#ffd27a', 'tenant', '#35e1d0', '#2b3a52'], 'line-width': ['match', ['get', 'role'], 'premises', 1.6, 'selected', 2.2, 0.7], 'line-opacity': 0.9 },
    });
    map.addLayer({ id: 'rays', type: 'line', source: 'rays', paint: { 'line-color': '#f5a623', 'line-width': ['case', ['get', 'sel'], 2, 1], 'line-opacity': ['case', ['get', 'sel'], 0.95, 0.4], 'line-dasharray': [2, 2] } });
    map.addLayer({ id: 'coverage', type: 'line', source: 'coverage', paint: { 'line-color': ['get', 'c'], 'line-width': ['get', 'w'], 'line-opacity': ['get', 'o'], 'line-blur': 0.4 } });
    map.addLayer({ id: 'cflow', type: 'circle', source: 'cflow', paint: { 'circle-radius': 3, 'circle-color': ['get', 'c'], 'circle-blur': 0.3, 'circle-opacity': ['get', 'o'] } });
    map.addLayer({ id: 'replayline', type: 'line', source: 'replayline', paint: { 'line-color': '#ffffff', 'line-width': 3, 'line-opacity': 0.9, 'line-blur': 0.6 } });
    map.addLayer({
      id: 'frames', type: 'circle', source: 'frames',
      paint: {
        'circle-pitch-alignment': 'map',
        'circle-radius': ['match', ['get', 's'], 'scanning', 5.5, 'hit', 4.5, 3],
        'circle-color': ['match', ['get', 's'], 'scanning', '#ffffff', 'hit', '#f5a623', 'clear', '#3b4860', 'error', '#ff4d5e', '#8492a8'],
        'circle-opacity': 0.9, 'circle-stroke-color': '#04060a', 'circle-stroke-width': 1,
      },
    });
    map.addLayer({ id: 'bases', type: 'circle', source: 'bases', paint: { 'circle-pitch-alignment': 'map', 'circle-radius': ['get', 'r'], 'circle-color': ['get', 'c'], 'circle-opacity': 0.85, 'circle-stroke-color': '#04060a', 'circle-stroke-width': 1 } });
    map.addLayer({ id: 'tracers', type: 'circle', source: 'tracers', paint: { 'circle-radius': 3.6, 'circle-color': '#ffd27a', 'circle-blur': 0.35, 'circle-opacity': ['get', 'o'] } });
    map.addLayer({
      id: 'bld-3d', type: 'fill-extrusion', source: 'buildings',
      paint: {
        'fill-extrusion-color': ['match', ['get', 'role'], 'premises', '#f5a623', 'selected', '#ffd27a', 'tenant', '#15414a', '#18212f'],
        'fill-extrusion-height': ['get', 'h'], 'fill-extrusion-base': 0, 'fill-extrusion-opacity': state.sat ? 0.55 : 0.8,
      },
    });
    map.addLayer({ id: 'stems', type: 'fill-extrusion', source: 'stems', paint: { 'fill-extrusion-color': ['get', 'c'], 'fill-extrusion-height': ['get', 'h'], 'fill-extrusion-base': 0, 'fill-extrusion-opacity': 0.9 } });
    map.addLayer({ id: 'pillar', type: 'fill-extrusion', source: 'pillar', paint: { 'fill-extrusion-color': '#ff4d5e', 'fill-extrusion-height': ['get', 'h'], 'fill-extrusion-base': 0, 'fill-extrusion-opacity': 0.4 } });
    state.mapReady = true;
    renderMap();
    if (!ticking) { ticking = true; requestAnimationFrame(tick); }
  }
  map.on('style.load', addOverlays);
  let fallbackTried = false;
  setTimeout(() => {
    if (!state.mapReady && !fallbackTried) { fallbackTried = true; map.setStyle(FALLBACK_STYLE); }
  }, 8000);

  if (params.has('hold')) { // dev aid: report what the GL canvas is doing
    setTimeout(() => {
      const c = map.getCanvas();
      // Headless Firefox leaves WebGL out of its screenshot, so mirror the canvas into an <img>.
      const mirror = () => { try { let im = document.getElementById('gl-mirror'); if (!im) { im = document.createElement('img'); im.id = 'gl-mirror'; im.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;pointer-events:none'; c.parentNode.insertBefore(im, c.nextSibling); } map.triggerRepaint(); map.once('render', () => { im.src = c.toDataURL('image/jpeg', 0.9); }); } catch (e) { /* dev only */ } };
      mirror(); setInterval(mirror, 700);
    }, Number(params.get('mirror') || 5000));
  }
  const stopOrbit = (e) => { if (e && e.originalEvent) { state.userMoved = true; state.replaying = false; } };
  ['dragstart', 'rotatestart', 'pitchstart', 'zoomstart'].forEach((ev) => map.on(ev, stopOrbit));
  map.on('mousemove', (e) => {
    const { lat, lng } = e.lngLat;
    let txt = `${lat.toFixed(5)}, ${lng.toFixed(5)}`;
    const site = state.data && state.data.site;
    if (site) {
      const [d, b] = distBrg(site.lat, site.lon, lat, lng);
      txt += `   R ${String(Math.round(d)).padStart(3, '0')} m   BRG ${String(Math.round(b)).padStart(3, '0')}°`;
    }
    $('hud-readout').textContent = txt;
  });
  map.on('click', (e) => {
    if (!state.picking) return;
    setPicking(false);
    $('coord').value = `${e.lngLat.lat.toFixed(6)}, ${e.lngLat.lng.toFixed(6)}`;
    $('coord').classList.remove('bad');
    placeCrash(e.lngLat.lat, e.lngLat.lng);
  });

  // ------------------------------------------------------------------ beacons
  // Every marker is a "beacon": a thin extruded stem drawn in the 3D scene, plus a head
  // (a small DOM element) that is re-projected from lon/lat/height on every rendered frame.
  // That keeps heads glued to rooftops and stems while the camera orbits, with no
  // whole-pixel snapping.
  const overlay = document.createElement('div');
  overlay.id = 'beacons';
  map.getContainer().appendChild(overlay);
  const beacons = new Map();
  const COLORS = { business: '#35e1d0', lead: '#35e1d0', public: '#a594ff', premises: '#f5a623', street: '#a594ff' };

  function project3d(lon, lat, h) {
    const t = map.transform;
    const m = t && t.pixelMatrix;
    if (!m || !t.worldSize) { const p = map.project([lon, lat]); return [p.x, p.y, 1, 1]; }
    const c = maplibregl.MercatorCoordinate.fromLngLat([lon, lat]);
    const x = c.x * t.worldSize, y = c.y * t.worldSize;
    const w = m[3] * x + m[7] * y + m[11] * h + m[15];
    return [(m[0] * x + m[4] * y + m[8] * h + m[12]) / w, (m[1] * x + m[5] * y + m[9] * h + m[13]) / w, w, t.cameraToCenterDistance || w];
  }

  function positionHeads() {
    if (!beacons.size) return;
    const box = map.getContainer();
    const W = box.clientWidth, H = box.clientHeight;
    for (const b of beacons.values()) {
      const [x, y, w, c2c] = project3d(b.lon, b.lat, b.h);
      const visible = w > 0 && x > -60 && y > -60 && x < W + 60 && y < H + 60;
      if (!visible) { if (b.visible !== false) { b.el.style.display = 'none'; b.visible = false; } continue; }
      if (b.visible === false) b.el.style.display = '';
      b.visible = true; b.x = x; b.y = y;
      const s = Math.max(0.62, Math.min(1.3, Math.sqrt(c2c / w))); // nearer heads read slightly larger
      b.el.style.transform = `translate3d(${x.toFixed(1)}px,${y.toFixed(1)}px,0) scale(${s.toFixed(3)})`;
      b.el.style.zIndex = String(Math.min(9e6, Math.round(1e7 / w)) + (b.sel ? 1e7 : 0));
    }
  }
  map.on('render', positionHeads);

  function syncBeacons(items) {
    const seen = new Set();
    let fresh = 0;
    for (const it of items) {
      seen.add(it.key);
      let b = beacons.get(it.key);
      if (!b) {
        const el = document.createElement('div');
        const g = document.createElement('span');
        g.className = 'g';
        if (it.type === 'crash') { g.appendChild(document.createElement('b')); g.appendChild(document.createElement('i')); }
        g.style.animationDelay = `${Math.min(fresh++, 40) * 28}ms`;
        el.appendChild(g);
        el.dataset.key = it.key;
        overlay.appendChild(el);
        b = { el, g };
        beacons.set(it.key, b);
      }
      b.type = it.type; b.id = it.id; b.lon = it.lon; b.lat = it.lat; b.h = it.h || 0;
      b.title = it.title || ''; b.sub = it.sub || '';
      b.sel = !!(state.sel && state.sel.type === it.type && state.sel.id === it.id);
      if (it.text != null && it.type !== 'crash' && b.g.textContent !== it.text) b.g.textContent = it.text;
      const cls = `bk ${it.cls}${b.sel ? ' sel' : ''}`;
      if (b.el.className !== cls) b.el.className = cls;
    }
    for (const [k, b] of beacons) if (!seen.has(k)) { b.el.remove(); beacons.delete(k); }
    positionHeads();
  }
  function refreshBeacons() {
    const items = state.items.slice();
    if (state.crash) items.push({ key: 'crash', type: 'crash', id: 'crash', lat: state.crash.lat, lon: state.crash.lon, h: 0, cls: 'mk-crash' });
    syncBeacons(items);
  }
  function placeCrash(lat, lon) {
    state.crash = { lat, lon };
    refreshBeacons();
  }

  const tip = $('tip');
  overlay.addEventListener('click', (ev) => {
    const el = ev.target.closest('.bk');
    const b = el && beacons.get(el.dataset.key);
    if (!b || b.type === 'crash' || b.type === 'label') return;
    ev.stopPropagation();
    tip.hidden = true;
    select(b.type, b.id, true);
  });
  overlay.addEventListener('mouseover', (ev) => {
    const el = ev.target.closest('.bk');
    const b = el && beacons.get(el.dataset.key);
    if (!b || !b.title) return;
    tip.firstElementChild.textContent = b.title;
    tip.lastElementChild.textContent = b.sub;
    tip.style.left = `${b.x}px`; tip.style.top = `${b.y}px`;
    tip.hidden = false;
  });
  overlay.addEventListener('mouseout', (ev) => { if (ev.target.closest('.bk')) tip.hidden = true; });

  const square = (lat, lon, half) => { const k = half * Math.SQRT2; const p = [45, 135, 225, 315].map((a) => dest(lat, lon, a, k)); p.push(p[0]); return p; };

  // Radar scope furniture on the ground: quarter rings, bearing ticks every 10 degrees, cross hairs.
  function scopeFeatures(lat, lon, r) {
    const out = [];
    for (const k of [0.25, 0.5, 0.75]) out.push(feat('LineString', circle(lat, lon, r * k, 72), { o: 0.16, w: 0.6 }));
    for (let a = 0; a < 360; a += 10) {
      const major = a % 30 === 0;
      out.push(feat('LineString', [dest(lat, lon, a, r), dest(lat, lon, a, r * (major ? 1.07 : 1.035))], { o: major ? 0.75 : 0.4, w: major ? 1.2 : 0.8 }));
    }
    out.push(feat('LineString', [dest(lat, lon, 0, r), dest(lat, lon, 180, r)], { o: 0.1, w: 0.6 }));
    out.push(feat('LineString', [dest(lat, lon, 90, r), dest(lat, lon, 270, r)], { o: 0.1, w: 0.6 }));
    return out;
  }

  function selectedPremises() {
    if (!state.data || !state.sel || state.sel.type !== 'premises') return null;
    return state.data.premises.find((p) => p.id === state.sel.id) || null;
  }
  // Premises with a confirmed camera, by building: links List 1 to List 2.
  function cameraBuildings() {
    const d = state.data;
    return new Map(d ? d.premises.filter((p) => p.building_id && p.review !== 'rejected').map((p) => [p.building_id, p]) : []);
  }

  function renderMap() {
    if (!state.mapReady) return;
    const d = state.data;
    if (!d) { refreshBeacons(); return; }
    const { lat, lon, radius_m: r } = d.site;
    state.crash = { lat, lon };
    const done = state.status !== 'running';
    map.getSource('ring').setData(fc([feat('Polygon', [circle(lat, lon, r)])]));
    map.getSource('scope').setData(fc(scopeFeatures(lat, lon, r)));
    map.getSource('pillar').setData(fc([feat('Polygon', [square(lat, lon, 0.55)], { h: state.three ? 85 : 0 })]));

    const camB = cameraBuildings();
    const tenantBuildings = new Set(d.businesses.map((b) => b.building_id).filter(Boolean));
    const selP = selectedPremises();
    const heights = new Map();
    map.getSource('buildings').setData(fc(d.buildings.map((b) => {
      heights.set(b.id, b.height_m || 7);
      let role = 'plain';
      if (selP && selP.building_id === b.id) role = 'selected';
      else if (camB.has(b.id)) role = 'premises';
      else if (tenantBuildings.has(b.id)) role = 'tenant';
      return feat('Polygon', [b.ring.map(([la, lo]) => [lo, la])], { role, h: state.three ? b.height_m || 7 : 0, id: b.id });
    })));

    map.getSource('frames').setData(fc(d.frames.map((f) => feat('Point', [f.lon, f.lat], { s: f.state || (done ? 'clear' : 'pending') }))));

    const rays = [];
    for (const p of d.premises) {
      if (p.review === 'rejected') continue;
      for (const c of p.cameras) {
        if (c.frame && c.frame.lat != null) rays.push(feat('LineString', [[c.frame.lon, c.frame.lat], [c.lon, c.lat]], { sel: !!(selP && selP.id === p.id) }));
      }
    }
    map.getSource('rays').setData(fc(rays));

    // Line of fire: a bright line from each camera that plausibly saw the crash, to the crash.
    const fire = [];
    const addFire = (clat, clon, v) => {
      if (v !== 'likely' && v !== 'possible') return;
      fire.push(feat('LineString', [[clon, clat], [lon, lat]], { c: SAW[v].color, w: v === 'likely' ? 2.4 : 1.4, o: v === 'likely' ? 0.85 : 0.4, v }));
    };
    for (const p of d.premises) { if (p.review !== 'rejected') addFire(p.cameras[0].lat, p.cameras[0].lon, sawOf(p)); }
    for (const c of d.street_cameras) addFire(c.lat, c.lon, (c.saw || {}).verdict);
    for (const c of d.public_cameras) addFire(c.lat, c.lon, (c.saw || {}).verdict);
    state.fire = fire;
    map.getSource('coverage').setData(fc(fire));

    // View cones: every photo being scanned right now, and the photo behind the selected sighting.
    const cones = [];
    for (const f of d.frames) {
      if (f.state === 'scanning') cones.push(feat('Polygon', [sector(f.lat, f.lon, 55, f.heading - f.fov / 2, f.heading + f.fov / 2, 10)], { c: '#35e1d0', o: 0.1 }));
    }
    if (selP) {
      const cam = selP.cameras[Math.min(state.evIndex, selP.cameras.length - 1)];
      const fr = cam && d.frames.find((f) => f.id === cam.frame.id);
      if (fr) cones.push(feat('Polygon', [sector(fr.lat, fr.lon, 70, fr.heading - fr.fov / 2, fr.heading + fr.fov / 2, 12)], { c: '#f5a623', o: 0.14 }));
    }
    map.getSource('cone').setData(fc(cones));

    // Head height: just above the roof of the building the thing is in, so it reads in 3D.
    const top = (bid, above, floor) => (state.three ? Math.max(floor, (heights.get(bid) || 0) + above) : 0);
    const items = [];
    d.businesses.forEach((b) => {
      const cam = camB.get(b.building_id);
      items.push({ key: `b:${b.id}`, type: 'business', id: b.id, lat: b.lat, lon: b.lon, h: top(b.building_id, 3, 5), color: cam ? COLORS.premises : COLORS.business,
        cls: `mk-biz${b.address_complete ? '' : ' dimmed'}${cam ? ' cam' : ''}`, title: b.name, sub: `${b.category} · ${fmtM(b.distance_m)}${cam ? ` · camera ${cam.id} on this building` : ''}` });
    });
    d.osm_cameras.forEach((c) => items.push({ key: `l:${c.id}`, type: 'lead', id: c.id, lat: c.lat, lon: c.lon, h: top(c.building_id, 3, 6), color: COLORS.lead, cls: 'mk-lead', title: `Mapped ${c.kind}`, sub: `lead, no photo evidence · ${fmtM(c.distance_m)}` }));
    d.public_cameras.forEach((c) => items.push({ key: `u:${c.id}`, type: 'public', id: c.id, lat: c.lat, lon: c.lon, h: state.three ? 16 : 0, color: COLORS.public, cls: 'mk-pub', title: c.name, sub: `${c.agency} · ${fmtM(c.distance_m)}` }));
    d.street_cameras.forEach((c, i) => items.push({ key: `s:${i}`, type: 'street', id: String(i), lat: c.lat, lon: c.lon, h: state.three ? 9 : 0, color: COLORS.street, cls: 'mk-street', title: `${c.camera_type.replace(/_/g, ' ')} camera on street furniture`, sub: `evidence photo · ${pct(c.confidence)}` }));
    d.premises.forEach((p) => items.push({ key: `p:${p.id}`, type: 'premises', id: p.id, lat: p.cameras[0].lat, lon: p.cameras[0].lon, h: top(p.building_id, 7, 12),
      color: p.review === 'rejected' ? '#4d586a' : p.review === 'confirmed' ? '#4ade80' : COLORS.premises, cls: `mk-prem ${p.review}`, text: p.id.replace('P', ''),
      title: p.address_text || 'Address unresolved', sub: `${p.cameras.length} sighting${p.cameras.length > 1 ? 's' : ''} · ${pct(p.confidence)} · ${p.review}` }));

    map.getSource('stems').setData(fc(items.filter((it) => it.h > 0.5).map((it) => feat('Polygon', [square(it.lat, it.lon, it.type === 'premises' ? 0.45 : 0.28)], { c: it.color, h: it.h }))));
    map.getSource('bases').setData(fc(items.map((it) => feat('Point', [it.lon, it.lat], { c: it.color, r: it.type === 'premises' ? 4.5 : 2.6 }))));

    // Scope labels sit on the ground at the rim.
    [['N', 0], ['E', 90], ['S', 180], ['W', 270]].forEach(([t, a]) => { const p = dest(lat, lon, a, r * 1.15); items.push({ key: `lbl:${t}`, type: 'label', id: t, lat: p[1], lon: p[0], h: 0, cls: 'lbl', text: t }); });
    [[0.5, 'dim'], [1, '']].forEach(([k, c]) => { const p = dest(lat, lon, 45, r * k); items.push({ key: `lbl:r${k}`, type: 'label', id: `r${k}`, lat: p[1], lon: p[0], h: 0, cls: `lbl ${c}`, text: `${Math.round(r * k)} M` }); });
    state.items = items;
    refreshBeacons();
  }

  // Per-frame effects: radar beam, crash pulse, sight-line tracers, slow orbit.
  let lastTs = 0;
  let beamCleared = true;
  let tracersCleared = true;
  function tick(ts) {
    const dt = Math.min(100, ts - lastTs);
    lastTs = ts;
    const d = state.data;
    const live = state.status === 'running';
    if (d && state.mapReady && map.getSource('pulse')) {
      const { lat, lon, radius_m: r } = d.site;
      if (live) {
        const a = (ts / 1000 * 115) % 360, n = 12, step = 5;
        const feats = [];
        for (let i = 0; i < n; i++) feats.push(feat('Polygon', [sector(lat, lon, r, a - (i + 1) * step, a - i * step, 3)], { o: 0.36 * (1 - i / n) ** 1.6 }));
        map.getSource('beam').setData(fc(feats));
        beamCleared = false;
      } else if (!beamCleared) {
        map.getSource('beam').setData(EMPTY);
        beamCleared = true;
      }
      // Orbit: brisk while a sweep runs, a slow drift afterwards, and never once the user takes the map.
      if (state.orbit && !state.userMoved && !state.picking && !map.isEasing()) map.setBearing(map.getBearing() + dt * (live ? 0.0045 : 0.0014));
      const ph = (ts / 2200) % 1;
      map.getSource('pulse').setData(fc([feat('LineString', circle(lat, lon, Math.max(2, r * ph), 64), { o: 0.7 * (1 - ph) })]));

      // dots flowing in along the lines of fire
      const fire = state.fire || [];
      if (fire.length) {
        const flow = [];
        fire.forEach((f, k) => {
          const [a, b] = f.geometry.coordinates;
          const t = (ts / 1600 + k * 0.17) % 1;
          flow.push(feat('Point', [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t], { c: f.properties.c, o: (f.properties.v === 'likely' ? 0.9 : 0.5) * (0.4 + 0.6 * Math.sin(t * Math.PI)) }));
        });
        map.getSource('cflow').setData(fc(flow));
      }
      const selP = selectedPremises();
      if (selP) {
        const dots = [];
        selP.cameras.forEach((c, k) => {
          if (!c.frame || c.frame.lat == null) return;
          for (let j = 0; j < 3; j++) {
            const t = (ts / 1100 + k * 0.37 + j / 3) % 1;
            dots.push(feat('Point', [c.frame.lon + (c.lon - c.frame.lon) * t, c.frame.lat + (c.lat - c.frame.lat) * t], { o: 0.25 + 0.75 * t }));
          }
        });
        map.getSource('tracers').setData(fc(dots));
        tracersCleared = false;
      } else if (!tracersCleared) {
        map.getSource('tracers').setData(EMPTY);
        tracersCleared = true;
      }
    }
    requestAnimationFrame(tick);
  }

  // ------------------------------------------------------------------ chrome
  function tween(id, to, decimals = 0) {
    const el = $(id);
    const from = state.counters[id] ?? 0;
    if (from === to) { el.textContent = to.toFixed(decimals); return; }
    state.counters[id] = to;
    const t0 = performance.now(), dur = 450;
    const step = (t) => {
      const k = Math.min(1, (t - t0) / dur);
      el.textContent = (from + (to - from) * (1 - (1 - k) ** 3)).toFixed(decimals);
      if (k < 1 && state.counters[id] === to) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function renderTop() {
    const d = state.data;
    if (!d) return;
    const s = d.site;
    $('case-label').textContent = s.label ? `Crash site near ${s.label}` : 'Crash site';
    $('case-coord').textContent = `${s.lat.toFixed(6)}, ${s.lon.toFixed(6)}   ·   ${Math.round(s.radius_m)} m radius`;
    const live = d.premises.filter((p) => p.review !== 'rejected').length;
    tween('n-biz', d.businesses.length);
    tween('n-prem', live);
    tween('n-pub', d.public_cameras.length);
    $('n-clock').textContent = (d.elapsed_s || 0).toFixed(1);
    $('t-biz').textContent = d.businesses.length;
    $('t-prem').textContent = d.premises.length;
    $('t-pub').textContent = d.public_cameras.length + d.street_cameras.length;
    $('t-leads').textContent = d.osm_cameras.length;
    $('btn-pack').disabled = false;
    $('btn-csv').disabled = false;
    $('btn-plan').disabled = false;

    const hud = $('hud-status');
    const running = state.status === 'running';
    hud.className = `hud status ${running ? 'live' : 'done'}`;
    const pr = d.progress || {};
    $('hud-text').textContent = running
      ? (d.stages.vision === 'running' ? `SWEEP IN PROGRESS · SCANNING VIEW ${pr.frames_done}/${pr.frames_total}` : 'SWEEP IN PROGRESS · ACQUIRING')
      : `SWEEP COMPLETE · T+${(d.elapsed_s || 0).toFixed(1)}s`;
    $('mapwrap').classList.toggle('live', running);
    const run = $('btn-run');
    run.classList.toggle('running', running);
    run.textContent = running ? 'SWEEPING…' : 'RUN SWEEP';
    run.disabled = running;
  }

  function renderStages() {
    const d = state.data;
    const stages = d ? d.stages : {};
    const pr = (d && d.progress) || {};
    $('stages').innerHTML = STAGES.map(([key, label]) => {
      const s = stages[key] || 'pending';
      let bar = '<i class="indet"></i>';
      let text = s.toUpperCase();
      if (key === 'vision' && s === 'running' && pr.frames_total) {
        bar = `<i style="width:${Math.round((pr.frames_done / pr.frames_total) * 100)}%"></i>`;
        text = `${pr.frames_done}/${pr.frames_total}`;
      }
      if (s === 'skipped') text = 'OFF';
      return `<div class="stage" data-s="${esc(s)}"><span class="name">${label}</span><span class="state">${esc(text)}</span><div class="bar">${bar}</div></div>`;
    }).join('');
  }

  function renderKeys() {
    const c = state.config;
    const chip = (on, label) => `<span class="chip ${on ? 'on' : 'off'}">${label} ${on ? 'ON' : 'OFF'}</span>`;
    $('keys').innerHTML = chip(true, 'MAP') + chip(true, 'DOT CAMS') + chip(c.westkite, 'PARCELS') + chip(c.mapillary, 'IMAGERY') + chip(c.vision, 'VISION');
  }

  function renderFeed(events) {
    const feed = $('feed');
    if (state.feedCount === 0 && events.length) feed.innerHTML = '';
    feed.querySelectorAll('.live').forEach((n) => n.classList.remove('live'));
    for (let i = state.feedCount; i < events.length; i++) {
      const e = events[i];
      const ln = document.createElement('div');
      ln.className = `ln ${e.level}`;
      const t = document.createElement('span'); t.className = 't'; t.textContent = `T+${Number(e.t).toFixed(1).padStart(5, '0')}`;
      const s = document.createElement('span'); s.className = 's'; s.textContent = e.stage.toUpperCase();
      const m = document.createElement('span');
      ln.append(t, s, m);
      feed.appendChild(ln);
      if (i === events.length - 1 && state.status === 'running') {
        ln.classList.add('live');
        const msg = e.message; let k = 0;
        const stepSize = Math.max(1, Math.ceil(msg.length / 40));
        const type = () => { k = Math.min(msg.length, k + stepSize); m.textContent = msg.slice(0, k); if (k < msg.length) setTimeout(type, 12); };
        type();
      } else m.textContent = e.message;
    }
    state.feedCount = events.length;
    feed.scrollTop = feed.scrollHeight;
  }

  // Film strip of the street photos: lights up as each one is scanned.
  const FRAME_STATES = new Set(['pending', 'scanning', 'clear', 'hit', 'error']);
  function renderStrip() {
    const strip = $('strip');
    const frames = (state.data && state.data.frames) || [];
    const done = state.status !== 'running';
    if (strip.children.length !== frames.length) {
      strip.innerHTML = '';
      for (const f of frames) {
        const a = document.createElement('a');
        const u = safeUrl(f.viewer_url);
        if (u) { a.href = u; a.target = '_blank'; a.rel = 'noopener noreferrer'; }
        a.title = `Street photo${f.captured ? `, taken ${f.captured}` : ''}`;
        const t = safeUrl(f.thumb);
        if (t) {
          const im = document.createElement('img');
          im.alt = ''; im.loading = 'lazy'; im.referrerPolicy = 'no-referrer';
          im.onerror = () => im.remove();
          im.src = t;
          a.appendChild(im);
        }
        strip.appendChild(a);
      }
    }
    frames.forEach((f, i) => {
      const st = FRAME_STATES.has(f.state) ? f.state : (done ? 'clear' : 'pending');
      const cls = `ph s-${st}`;
      if (strip.children[i].className !== cls) strip.children[i].className = cls;
    });
  }

  // Kill-feed: a card slides in each time a camera is confirmed during a live sweep.
  function toast(tone, title, line, sub, img, onClick) {
    const box = $('toasts');
    const el = document.createElement('div');
    el.className = `toast ${tone}`;
    const im = document.createElement('img'); im.alt = ''; im.src = safeUrl(img);
    const txt = document.createElement('div');
    const b = document.createElement('b'); b.textContent = title;
    const sp = document.createElement('span'); sp.textContent = line;
    const sm = document.createElement('small'); sm.textContent = sub;
    txt.append(b, sp, sm); el.append(im, txt);
    const close = () => { el.classList.add('out'); setTimeout(() => el.remove(), 420); };
    el.addEventListener('click', () => { onClick(); close(); });
    box.appendChild(el);
    while (box.children.length > 4) box.firstElementChild.remove();
    setTimeout(close, 7000);
  }
  function announceCameras(d, silent) {
    const once = (key, make) => { if (state.seenCams.has(key)) return; state.seenCams.add(key); if (!silent) make(); };
    for (const p of d.premises) {
      for (const c of p.cameras) once(c.evidence_url, () => toast('', `CAMERA CONFIRMED · ${p.id}`, `${c.camera_type.replace(/_/g, ' ')} · ${pct(c.confidence)}`, p.address_text || 'address pending', c.evidence_url, () => select('premises', p.id, true)));
    }
    d.street_cameras.forEach((c, i) => once(c.evidence_url, () => toast('violet', 'STREET CAMERA', `${c.camera_type.replace(/_/g, ' ')} · ${pct(c.confidence)}`, 'on a signal or pole, likely city-owned', c.evidence_url, () => select('street', String(i), true))));
  }

  // ------------------------------------------------------------------ tables
  const link = (url, text) => { const u = safeUrl(url); return u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>` : ''; };
  const isSel = (type, id) => state.sel && state.sel.type === type && state.sel.id === id;
  const SAW = {
    likely: { label: 'LIKELY SAW IT', cls: 'green', color: '#4ade80' },
    possible: { label: 'MAYBE SAW IT', cls: 'amber', color: '#f5a623' },
    far: { label: 'TOO FAR', cls: '', color: '#8492a8' },
    away: { label: 'FACING AWAY', cls: '', color: '#8492a8' },
    blocked: { label: 'VIEW BLOCKED', cls: 'red', color: '#8492a8' },
    unknown: { label: '', cls: '', color: '#8492a8' },
  };
  const sawOf = (p) => (typeof p.saw === 'string' ? p.saw : (p.cameras && p.cameras[0] && p.cameras[0].saw && p.cameras[0].saw.verdict) || 'unknown');
  const sawChip = (v, note) => { const m = SAW[v] || SAW.unknown; return m.label ? `<span class="chip ${m.cls}"${note ? ` title="${esc(note)}"` : ''}>${m.label}</span>` : ''; };
  const hostOf = (u) => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch (e) { return u; } };

  function renderTable() {
    const d = state.data;
    const wrap = $('tablewrap');
    if (!d) { wrap._html = ''; wrap.innerHTML = '<div class="empty">Enter a crash coordinate, or press <b>RANDOM SITE</b>, then <b>RUN SWEEP</b>. Results fill in here as they arrive.</div>'; return; }
    let html = '';
    const camB = cameraBuildings();
    if (state.tab === 'businesses') {
      if (!d.businesses.length) html = `<div class="empty">${d.stages.map === 'running' ? 'Loading map data…' : d.stages.map === 'error' ? 'Map data could not be loaded. See the live feed.' : `No named businesses are mapped within ${Math.round(d.site.radius_m)} m of this point.`}</div>`;
      else html = `<table><thead><tr><th>#</th><th>CAM</th><th>BUSINESS</th><th class="num">DIST</th><th>MAILING ADDRESS</th><th>PHONE</th><th>WEBSITE / EMAIL</th></tr></thead><tbody>${d.businesses.map((b, i) => `
        <tr data-type="business" data-id="${esc(b.id)}" class="${isSel('business', b.id) ? 'sel' : ''}" style="animation-delay:${Math.min(i, 20) * 18}ms">
          <td class="num">${i + 1}</td>
          <td>${camB.has(b.building_id) ? `<img class="thumb goto" data-goto="${esc(camB.get(b.building_id).id)}" loading="lazy" src="${esc(safeUrl(camB.get(b.building_id).cameras[0].evidence_url))}" alt="Camera on this building" title="Camera on this building — open ${esc(camB.get(b.building_id).id)}">` : '<span class="nocam">—</span>'}</td>
          <td><b>${esc(b.name)}</b>${camB.has(b.building_id) ? `<span class="chip amber goto" data-goto="${esc(camB.get(b.building_id).id)}" title="A camera on this building is visible in a street photo">CAMERA · ${esc(camB.get(b.building_id).id)}</span>` : ''}<span class="sub">${esc(b.category)}</span></td>
          <td class="num">${fmtM(b.distance_m)}</td>
          <td class="addr">${b.address_text ? esc(b.address_text) : '<span class="warn">not resolved</span>'}${b.address_complete ? '' : '<span class="sub warn">incomplete: check before mailing</span>'}</td>
          <td class="mono">${esc(b.phone) || '<span class="sub">—</span>'}</td>
          <td>${link(b.website, hostOf(b.website)) || ''}${b.email ? `<span class="sub">${esc(b.email)}</span>` : ''}${!b.website && !b.email ? '<span class="sub">—</span>' : ''}</td>
        </tr>`).join('')}</tbody></table>`;
    } else if (state.tab === 'premises') {
      if (!d.premises.length) html = `<div class="empty">${premisesEmpty(d)}</div>`;
      else html = `<table><thead><tr><th>ID</th><th>EVIDENCE</th><th>MAILING ADDRESS</th><th>SAW CRASH</th><th>CAMERA</th><th>CONFIDENCE</th><th class="num">DIST</th><th>REVIEW</th></tr></thead><tbody>${d.premises.map((p, i) => `
        <tr data-type="premises" data-id="${esc(p.id)}" class="${isSel('premises', p.id) ? 'sel' : ''} ${esc(p.review)}" style="animation-delay:${Math.min(i, 20) * 18}ms">
          <td class="mono">${esc(p.id)}</td>
          <td><img class="thumb" loading="lazy" src="${esc(safeUrl(p.cameras[0].evidence_url))}" alt="Evidence photo"></td>
          <td class="addr">${p.address_text ? `<b>${esc(p.address_text)}</b>` : '<span class="warn">address unresolved</span>'}<span class="sub">${esc(p.name || p.kind)}${p.flags.length ? ` · <span class="warn">${p.flags.length} check${p.flags.length > 1 ? 's' : ''}</span>` : ''}</span></td>
          <td>${sawChip(sawOf(p), p.cameras[0].saw && p.cameras[0].saw.note) || '<span class="sub">—</span>'}</td>
          <td>${esc(p.cameras[0].camera_type.replace(/_/g, ' '))}<span class="sub">${p.cameras.length} view${p.cameras.length > 1 ? 's' : ''}</span></td>
          <td class="mono"><span class="conf"><i style="width:${Math.round(p.confidence * 100)}%"></i></span>${pct(p.confidence)}</td>
          <td class="num">${fmtM(p.distance_m)}</td>
          <td><span class="chip ${p.review === 'confirmed' ? 'green' : p.review === 'rejected' ? 'red' : 'amber'}">${esc(p.review.toUpperCase())}</span></td>
        </tr>`).join('')}</tbody></table>`;
    } else if (state.tab === 'public') {
      const rows = d.public_cameras.map((c, i) => `
        <tr data-type="public" data-id="${esc(c.id)}" class="${isSel('public', c.id) ? 'sel' : ''}" style="animation-delay:${Math.min(i, 20) * 18}ms">
          <td><b>${esc(c.name)}</b><span class="sub">${esc(c.agency)}</span></td>
          <td class="num">${fmtM(c.distance_m)}</td>
          <td class="mono">site is ${esc(c.site_direction)} of camera</td>
          <td>${c.saw && SAW[c.saw.verdict] && SAW[c.saw.verdict].label ? sawChip(c.saw.verdict, c.saw.note) : `<span class="chip ${c.likelihood === 'likely in view' ? 'violet' : ''}">${esc(c.likelihood.toUpperCase())}</span>`}</td>
          <td>${esc(c.note)}</td>
        </tr>`).join('');
      const street = d.street_cameras.map((c, i) => `
        <tr data-type="street" data-id="${i}" class="${isSel('street', String(i)) ? 'sel' : ''}">
          <td><b>${esc(c.camera_type.replace(/_/g, ' '))} camera on street furniture</b><span class="sub">seen in a street-level photo</span></td>
          <td class="num"></td><td class="mono">bearing ${Math.round(c.bearing)}°</td>
          <td><span class="chip amber">EVIDENCE PHOTO</span></td><td>Likely owned by the city or state. Ask the roads authority.</td>
        </tr>`).join('');
      if (!rows && !street) html = `<div class="empty">${publicEmpty(d)}</div>`;
      else html = `<table><thead><tr><th>CAMERA</th><th class="num">DIST</th><th>GEOMETRY</th><th>CHANCE OF VIEW</th><th>WHAT THE AGENCY SAYS / NEXT STEP</th></tr></thead><tbody>${rows}${street}</tbody></table>`;
    } else {
      if (!d.osm_cameras.length) html = '<div class="empty">No cameras are already mapped in OpenStreetMap around this point. That is normal: most private cameras are not mapped, which is why the photo scan matters.</div>';
      else html = `<table><thead><tr><th>TYPE</th><th>ZONE</th><th>OPERATOR</th><th class="num">DIST</th><th>FACING</th><th>ADDRESS (IF ON A BUILDING)</th></tr></thead><tbody>${d.osm_cameras.map((c, i) => `
        <tr data-type="lead" data-id="${esc(c.id)}" class="${isSel('lead', c.id) ? 'sel' : ''}" style="animation-delay:${Math.min(i, 20) * 18}ms">
          <td><b>${esc(c.kind)}</b><span class="sub">${esc([c.camera_type, c.mount].filter(Boolean).join(' · ') || 'mapped by OSM contributors')}</span></td>
          <td>${esc(c.zone || c.scope || '—')}</td><td>${esc(c.operator || '—')}</td>
          <td class="num">${fmtM(c.distance_m)}</td><td class="mono">${c.direction == null ? '—' : `${Math.round(c.direction)}°`}</td>
          <td>${esc(c.address_text || '—')}</td>
        </tr>`).join('')}</tbody></table>`;
    }
    if (wrap._html !== html) { wrap.innerHTML = html; wrap._html = html; }
  }

  function premisesEmpty(d) {
    const st = d.stages;
    if (st.vision === 'running') return `Scanning street-level photos for cameras: <b>${d.progress.frames_done}/${d.progress.frames_total}</b> views done. Confirmed cameras appear here with their evidence photo.`;
    if (st.imagery === 'running' || st.vision === 'pending') return 'Looking for street-level photos around the site…';
    if (!d.providers.mapillary) return 'Street-level imagery is switched off, so no cameras can be shown here yet. Add <code>MAPILLARY_TOKEN</code> (free) and <code>ANTHROPIC_API_KEY</code> to the <code>.env</code> file and restart the server. Nothing is listed here without a photo in which the camera is visible.';
    if (!d.providers.vision) return 'Street-level photos were found, but camera detection is switched off. Add <code>ANTHROPIC_API_KEY</code> to the <code>.env</code> file and restart the server.';
    if (st.vision === 'error') return 'Camera detection failed. See the live feed for the reason.';
    if (!d.frames.length) return 'No street-level photos exist within range of this point, so no camera can be evidenced here.';
    return `<b>${d.frames.length}</b> street-level views were scanned and no camera could be confirmed. Nothing is listed without visible evidence.`;
  }
  function publicEmpty(d) {
    if (d.stages.public === 'running') return 'Checking state traffic-camera feeds…';
    const cov = d.public_coverage;
    if (cov.checked.length) return `<b>${esc(cov.checked.join(', '))}</b> publishes no traffic camera within 800 m of this point.`;
    return `No public traffic-camera feed is integrated for ${esc(d.site.state || 'this location')} yet. Covered so far: ${esc(cov.covered_states.join(', '))}.`;
  }

  // ------------------------------------------------------------------ detail panel
  function renderDetail() {
    const d = state.data;
    const el = $('detail');
    if (!d) { el._html = ''; el.innerHTML = introHtml(); return; }
    const sel = state.sel;
    let html = '';
    if (sel && sel.type === 'premises') {
      const p = d.premises.find((x) => x.id === sel.id);
      if (p) html = premisesHtml(p);
    } else if (sel && sel.type === 'business') {
      const b = d.businesses.find((x) => x.id === sel.id);
      if (b) html = businessHtml(b);
    } else if (sel && sel.type === 'public') {
      const c = d.public_cameras.find((x) => x.id === sel.id);
      if (c) html = publicHtml(c);
    } else if (sel && sel.type === 'lead') {
      const c = d.osm_cameras.find((x) => x.id === sel.id);
      if (c) html = leadHtml(c);
    } else if (sel && sel.type === 'street') {
      const c = d.street_cameras[Number(sel.id)];
      if (c) html = streetHtml(c);
    }
    const next = html || summaryHtml(d);
    if (el._html !== next) { el.innerHTML = next; el._html = next; }
  }

  const kv = (rows) => `<dl class="kv">${rows.filter((r) => r && r[1]).map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl>`;

  function introHtml() {
    return `<div class="pad"><div class="kicker">HOW IT WORKS</div>
      <p class="lead">Give it the coordinate of a crash. It returns who to write to before the footage is overwritten.</p></div>
      <div class="pad">${kv([
        ['LIST 1', 'Businesses within the radius, with address, phone and website.'],
        ['LIST 2', 'Premises with a camera that is <b>visible in a street-level photo</b>. Each has an evidence image and a mailing address. Nothing is listed without visible evidence.'],
        ['PUBLIC', 'State traffic cameras near the site. These need a records request to the agency, not a letter.'],
        ['LEADS', 'Cameras other people already mapped. Useful hints, but not evidence.'],
      ])}</div>`;
  }

  function photoYears(d) {
    const years = d.frames.map((f) => (f.captured || '').slice(0, 4)).filter((y) => /^\d{4}$/.test(y)).sort();
    if (!years.length) return 'dates unknown';
    return years[0] === years[years.length - 1] ? `in ${years[0]}` : `${years[0]} to ${years[years.length - 1]}`;
  }

  function summaryHtml(d) {
    const live = d.premises.filter((p) => p.review !== 'rejected');
    const complete = d.businesses.filter((b) => b.address_complete).length;
    return `<div class="pad"><div class="kicker">CASE SUMMARY</div>
        <h2>${esc(d.site.label || 'Crash site')}</h2>
        <div class="mono" style="color:var(--dim);font-size:11px">${d.site.lat.toFixed(6)}, ${d.site.lon.toFixed(6)}</div></div>
      <div class="pad"><div class="bignums">
        <div><b style="color:var(--cyan)">${d.businesses.length}</b><span>BUSINESSES</span></div>
        <div><b style="color:var(--amber)">${live.length}</b><span>CAMERA PREMISES</span></div>
        <div><b style="color:var(--violet)">${d.public_cameras.length}</b><span>PUBLIC CAMS</span></div>
      </div></div>
      <div class="pad"><div class="kicker">LETTERS TO SEND</div>${kv([
        ['READY TO MAIL', `<b style="font-size:15px">${complete + live.filter((p) => p.address_complete).length}</b> addresses complete (number, street, city, state, ZIP)`],
        ['CHECK FIRST', (d.businesses.length - complete) + live.filter((p) => !p.address_complete || p.flags.length).length ? `<span style="color:var(--amber)">${[d.businesses.length - complete ? plural(d.businesses.length - complete, 'business address', 'business addresses') : '', live.filter((p) => !p.address_complete || p.flags.length).length ? plural(live.filter((p) => !p.address_complete || p.flags.length).length, 'camera premises', 'camera premises') : ''].filter(Boolean).join(' and ')} to check by hand</span>` : ''],
        ['LIKELY SAW IT', (() => { const n = live.filter((p) => sawOf(p) === 'likely').length + d.street_cameras.filter((c) => (c.saw || {}).verdict === 'likely').length + d.public_cameras.filter((c) => (c.saw || {}).verdict === 'likely').length; return n ? `<b style="color:var(--green);font-size:15px">${n}</b> camera${n === 1 ? '' : 's'} had a clear view of the crash — write to these first` : ''; })()],
        ['PRIORITY', live.length ? `${live.length} premises ${live.length === 1 ? 'has' : 'have'} a camera a reviewer can see in the photo` : ''],
        ['AGENCIES', d.public_cameras.length ? `${plural(new Set(d.public_cameras.map((c) => c.agency)).size, 'roads authority', 'roads authorities')} to ask about ${plural(d.public_cameras.length, 'traffic camera')}` : ''],
      ])}</div>
      <div class="pad"><div class="kicker">WHAT WAS CHECKED</div>${kv([
        ['ADDRESSES', d.businesses.length ? `${complete} of ${d.businesses.length} businesses have a complete mailing address` : ''],
        ['PHOTOS', d.frames.length ? `${d.frames.length} street-level views, taken ${photoYears(d)}` : ''],
        ['EVIDENCE', d.frames.length ? `${plural(d.premises.reduce((n, p) => n + p.cameras.length, 0) + d.street_cameras.length, 'camera sighting')} confirmed (${d.street_cameras.length} on street furniture)` : ''],
        ['LEADS', d.osm_cameras.length ? `${d.osm_cameras.length} cameras already mapped in OpenStreetMap` : ''],
        ['AGENCIES', d.public_coverage.checked.length ? esc(d.public_coverage.checked.join(', ')) : ''],
      ])}</div>
      ${d.notes.length ? `<div class="pad"><div class="kicker">NOTES</div><ul class="flags">${d.notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul></div>` : ''}
      <div class="pad"><p class="lead">Select a row or a map marker to inspect it.</p></div>`;
  }

  function premisesHtml(p) {
    const idx = Math.min(state.evIndex, p.cameras.length - 1);
    const c = p.cameras[idx];
    const ev = safeUrl(c.evidence_url);
    return `<div class="pad"><div class="kicker" style="color:var(--amber)">LIST 2 · PREMISES ${esc(p.id)}</div>
        <h2>${p.address_text ? esc(p.address_text) : 'Address unresolved'}</h2>
        <div>${sawChip(sawOf(p))} <span class="chip amber">${esc(p.kind.toUpperCase())}</span> <span class="chip">${fmtM(p.distance_m)} FROM CRASH</span> <span class="chip ${p.review === 'confirmed' ? 'green' : p.review === 'rejected' ? 'red' : ''}">${esc(p.review.toUpperCase())}</span></div></div>
      <div class="pad">
        <div class="evidence" data-open="${esc(ev)}" title="Open full size"><span class="tag">TARGET LOCK</span><img src="${esc(ev)}" alt="Evidence photo with the camera boxed"></div>
        ${p.cameras.length > 1 ? `<div class="thumbs">${p.cameras.map((x, i) => `<img data-ev="${i}" class="${i === idx ? 'on' : ''}" src="${esc(safeUrl(x.evidence_url))}" alt="View ${i + 1}">`).join('')}</div>` : ''}
      </div>
      <div class="pad actions">
        <button class="btn ok ${p.review === 'confirmed' ? 'on' : ''}" data-review="confirmed">CONFIRM</button>
        <button class="btn no ${p.review === 'rejected' ? 'on' : ''}" data-review="rejected">REJECT</button>
        <button class="btn" data-copy="${esc(p.address_text)}">COPY ADDRESS</button>
      </div>
      ${p.flags.length ? `<div class="pad"><div class="kicker" style="color:var(--amber)">CHECK BEFORE MAILING</div><ul class="flags">${p.flags.map((f) => `<li>${esc(f)}</li>`).join('')}</ul></div>` : ''}
      <div class="pad"><div class="kicker">THIS SIGHTING</div>${kv([
        ['CAMERA', `${esc(c.camera_type.replace(/_/g, ' '))}, mounted on ${esc(c.mounted_on.replace(/_/g, ' '))}`],
        ['CONFIDENCE', `<span class="conf"><i style="width:${Math.round(c.confidence * 100)}%"></i></span><span class="mono">${pct(c.confidence)}</span>`],
        ['MODEL SAW', esc(c.what_i_see)],
        ['PREMISES', esc(c.premises_description)],
        ['SIGNAGE READ', esc(c.visible_text)],
        ['SAW THE CRASH', c.saw && SAW[c.saw.verdict] ? `${sawChip(c.saw.verdict)} <span style="color:var(--dim)">${esc(c.saw.note)}</span>` : ''],
        ['TRACED BY', esc(c.method)],
        ['LINE OF SIGHT', `<span class="mono">bearing ${Math.round(c.bearing)}°${c.range_m != null ? `, ${Math.round(c.range_m)} m from the photo position` : ''}</span>`],
        ['PHOTO', `${esc(c.frame.provider || '')} ${c.frame.captured ? `· taken ${esc(c.frame.captured)}` : ''} ${link(c.frame.viewer_url, 'open original')}`],
      ])}</div>
      ${p.parcel ? `<div class="pad"><div class="kicker">COUNTY PARCEL RECORD</div>${kv([
        ['OWNER OF RECORD', p.parcel.owner_name ? `<b>${esc(p.parcel.owner_name)}</b>` : ''],
        ['OWNER MAILS AT', p.parcel.owner_mailing_address ? `${esc(p.parcel.owner_mailing_address)}${p.parcel.absentee_owner ? '<div style="color:var(--amber);font-size:11px;margin-top:2px">Owner is elsewhere: send the letter to both addresses.</div>' : ''}` : ''],
        ['LAND USE', esc([p.parcel.use, p.parcel.subtype].filter(Boolean).join(' · '))],
        ['BUILT', p.parcel.year_built ? esc(p.parcel.year_built) : ''],
        ['PARCEL', esc([p.parcel.apn && `APN ${p.parcel.apn}`, p.parcel.county && `${p.parcel.county} County`].filter(Boolean).join(', '))],
        ['RECORD', link(p.parcel.url, 'West Kite parcel record')],
      ])}</div>` : ''}
      <div class="pad"><div class="kicker">ADDRESS SOURCE</div><p class="lead" style="margin:0">${esc(p.address_source || 'No address source found')}</p></div>
      ${p.tenants.length ? `<div class="pad"><div class="kicker">BUSINESSES AT THIS BUILDING</div>${p.tenants.map((t) => `<div style="margin-bottom:6px"><b>${esc(t.name)}</b> <span class="mono" style="color:var(--dim)">${esc(t.phone)}</span> ${link(t.website, hostOf(t.website))}</div>`).join('')}</div>` : ''}`;
  }

  function businessHtml(b) {
    return `<div class="pad"><div class="kicker">LIST 1 · BUSINESS</div><h2>${esc(b.name)}</h2>
        <div><span class="chip cyan">${esc(b.category.toUpperCase())}</span> <span class="chip">${fmtM(b.distance_m)} FROM CRASH</span></div></div>
      <div class="pad">${kv([
        ['ADDRESS', b.address_text ? esc(b.address_text) : '<span style="color:var(--amber)">not resolved</span>'],
        ['COMPLETE', b.address_complete ? '<span style="color:var(--green)">Yes: number, street, city, state, ZIP</span>' : '<span style="color:var(--amber)">No: check before mailing</span>'],
        ['SOURCE', esc(b.address_source)],
        ['PHONE', esc(b.phone)],
        ['WEBSITE', link(b.website, hostOf(b.website))],
        ['EMAIL', esc(b.email)],
        ['HOURS', esc(b.opening_hours)],
        ['CAMERA', cameraBuildings().has(b.building_id) ? `<div class="evidence" data-open="${esc(safeUrl(cameraBuildings().get(b.building_id).cameras[0].evidence_url))}" style="margin:2px 0 6px"><img src="${esc(safeUrl(cameraBuildings().get(b.building_id).cameras[0].evidence_url))}" alt="Camera on this building"></div><span style="color:var(--amber)">A camera on this building is visible in a street photo.</span> <span class="chip amber goto" data-goto="${esc(cameraBuildings().get(b.building_id).id)}">OPEN ${esc(cameraBuildings().get(b.building_id).id)}</span>` : '<span style="color:var(--dim)">No camera detected on this building in the street photos checked.</span>'],
        ['CONTACT FROM', esc(b.contact_source)],
        ['LISTED BY', `${esc(b.source || 'OpenStreetMap')} ${link(b.osm_url, 'open entry')}`],
      ])}</div>
      <div class="pad actions"><button class="btn" data-copy="${esc(b.address_text)}">COPY ADDRESS</button></div>`;
  }

  function publicHtml(c) {
    const img = safeUrl(c.image_url);
    return `<div class="pad"><div class="kicker" style="color:var(--violet)">PUBLIC TRAFFIC CAMERA</div><h2>${esc(c.name)}</h2>
        <div><span class="chip violet">${esc(c.agency.toUpperCase())}</span></div></div>
      ${img ? `<div class="pad"><img class="snap" src="${esc(img)}" alt="Latest public snapshot from this camera" referrerpolicy="no-referrer"><p class="lead" style="font-size:11px">Latest public snapshot, straight from the agency.</p></div>` : ''}
      <div class="pad"><div class="note">${esc(c.note)}</div></div>
      <div class="pad">${kv([
        ['DISTANCE', `<span class="mono">${fmtM(c.distance_m)}</span> · ${esc(c.likelihood)}`],
        ['GEOMETRY', `The crash site is ${esc(c.site_direction)} of the camera (bearing ${Math.round(c.bearing_to_site)}°)`],
        ['FACING', esc(c.facing)],
        ['LIVE VIDEO', link(c.stream_url, 'stream')],
        ['EARLIER SHOTS', (c.history_urls || []).slice(0, 12).map((u, i) => link(u, `-${i + 1}`)).join(' ')],
        ['AGENCY SITE', link(c.page_url, hostOf(c.page_url))],
      ])}</div>`;
  }

  function leadHtml(c) {
    return `<div class="pad"><div class="kicker">MAPPED LEAD</div><h2>${esc(c.kind)} mapped in OpenStreetMap</h2>
        <div><span class="chip cyan">${fmtM(c.distance_m)} FROM CRASH</span> ${c.public_agency ? '<span class="chip violet">LIKELY PUBLIC AGENCY</span>' : ''}</div></div>
      <div class="pad"><div class="note amber">A volunteer mapped this camera. There is no photo of it here, so it is a lead, not evidence, and is not counted in List 2.</div></div>
      <div class="pad">${kv([
        ['ZONE', esc(c.zone || c.scope)], ['OPERATOR', esc(c.operator)], ['CAMERA', esc([c.camera_type, c.mount].filter(Boolean).join(', '))],
        ['FACING', c.direction == null ? '' : `<span class="mono">${Math.round(c.direction)}°</span>`],
        ['ADDRESS', esc(c.address_text)], ['NOTE', esc(c.description)], ['RECORD', link(c.osm_url, 'OpenStreetMap entry')],
      ])}</div>`;
  }

  function streetHtml(c) {
    const ev = safeUrl(c.evidence_url);
    return `<div class="pad"><div class="kicker" style="color:var(--violet)">CAMERA ON STREET FURNITURE</div><h2>${esc(c.camera_type.replace(/_/g, ' '))} camera, ${esc(c.mounted_on.replace(/_/g, ' '))}</h2></div>
      <div class="pad"><div class="evidence" data-open="${esc(ev)}"><span class="tag">TARGET LOCK</span><img src="${esc(ev)}" alt="Evidence photo"></div></div>
      <div class="pad"><div class="note">Not a private premises. Cameras on signals and poles usually belong to the city or state roads authority.</div></div>
      <div class="pad">${kv([['MODEL SAW', esc(c.what_i_see)], ['CONFIDENCE', pct(c.confidence)], ['PHOTO', link(c.frame.viewer_url, 'open original')]])}</div>`;
  }

  // ------------------------------------------------------------------ dive to a camera
  // Selecting a camera flies the map down its line of sight, then opens a viewfinder
  // with what that camera saw (the evidence photo, or the agency's live snapshot).
  function hideFinder() {
    $('finder').hidden = true;
    clearInterval(state.finderTimer);
    clearInterval(state.finderClock);
    clearTimeout(state.diveTimer);
    $('mapwrap').classList.remove('diving');
  }
  function showFinder(t) {
    if (!t.img) return;
    const f = $('finder');
    f.className = `finder ${t.tone || ''}`;
    f.hidden = false;
    f.style.animation = 'none'; void f.offsetWidth; f.style.animation = '';
    $('finder-title').textContent = t.title;
    $('finder-cap').textContent = t.sub || '';
    const img = $('finder-img');
    img.src = t.img;
    f.dataset.open = t.open || t.img;
    const clock = () => { $('finder-clock').textContent = `${new Date().toISOString().slice(11, 19)} UTC`; };
    clock();
    clearInterval(state.finderClock); state.finderClock = setInterval(clock, 1000);
    clearInterval(state.finderTimer);
    if (t.live) { // agencies refresh their snapshot every few seconds: keep the viewfinder current
      state.finderTimer = setInterval(() => {
        const next = new Image();
        const u = `${t.img}${t.img.includes('?') ? '&' : '?'}_=${Date.now()}`;
        next.onload = () => { img.src = u; };
        next.referrerPolicy = 'no-referrer';
        next.src = u;
      }, 6000);
    }
  }
  function dive(t) {
    state.userMoved = true;
    hideFinder();
    const wrap = $('mapwrap');
    wrap.classList.remove('diving'); void wrap.offsetWidth; wrap.classList.add('diving');
    $('reticle-text').textContent = t.live ? 'ACQUIRING FEED' : 'ACQUIRING TARGET';
    map.flyTo({ center: [t.lon, t.lat], zoom: t.zoom || 19.2, pitch: state.three ? 66 : 0, bearing: t.bearing == null ? map.getBearing() : t.bearing, duration: 2000, curve: 1.5, essential: true });
    clearTimeout(state.diveTimer);
    const want = state.sel && `${state.sel.type}:${state.sel.id}`;
    state.diveTimer = setTimeout(() => { wrap.classList.remove('diving'); if (!state.sel || `${state.sel.type}:${state.sel.id}` === want) showFinder(t); }, 2050);
  }
  function diveTarget(type, id) {
    const d = state.data;
    if (type === 'premises') {
      const p = d.premises.find((x) => x.id === id);
      if (!p) return null;
      const c = p.cameras[0];
      return { lon: c.lon, lat: c.lat, bearing: c.bearing, img: safeUrl(c.evidence_url), tone: '', title: `TARGET LOCK · ${p.id} · ${c.camera_type.replace(/_/g, ' ').toUpperCase()}`, sub: p.address_text || 'address unresolved' };
    }
    if (type === 'street') {
      const c = d.street_cameras[Number(id)];
      return c ? { lon: c.lon, lat: c.lat, bearing: c.bearing, img: safeUrl(c.evidence_url), tone: 'violet', title: 'TARGET LOCK · STREET FURNITURE', sub: `${c.camera_type.replace(/_/g, ' ')} camera` } : null;
    }
    if (type === 'public') {
      const c = d.public_cameras.find((x) => x.id === id);
      return c ? { lon: c.lon, lat: c.lat, bearing: c.bearing_to_site, zoom: 17.6, img: safeUrl(c.image_url), live: true, tone: 'violet', title: `LIVE SNAPSHOT · ${c.agency.toUpperCase()}`, sub: c.name, open: safeUrl(c.image_url) } : null;
    }
    if (type === 'lead') {
      const c = d.osm_cameras.find((x) => x.id === id);
      return c ? { lon: c.lon, lat: c.lat, bearing: c.direction, img: '', title: '', sub: '' } : null;
    }
    return null;
  }

  // ------------------------------------------------------------------ selection + actions
  function select(type, id, fly = true) {
    const same = isSel(type, id);
    state.sel = same ? null : { type, id: String(id) };
    state.evIndex = 0;
    const tabFor = { business: 'businesses', premises: 'premises', public: 'public', street: 'public', lead: 'leads' }[type];
    if (!same && tabFor && tabFor !== state.tab) setTab(tabFor, false);
    renderTable(); renderDetail(); renderMap();
    if (same) hideFinder();
    if (same || !fly || !state.data) return;
    const d = state.data;
    id = String(id);
    if (type === 'business') {
      hideFinder();
      const b = d.businesses.find((x) => x.id === id);
      if (b) { state.userMoved = true; map.easeTo({ center: [b.lon, b.lat], zoom: Math.max(map.getZoom(), 18.3), duration: 900 }); }
    } else {
      const t = diveTarget(type, id);
      if (t) dive(t);
    }
    const row = $('tablewrap').querySelector('tr.sel');
    if (row) row.scrollIntoView({ block: 'nearest' });
  }

  function setTab(tab, render = true) {
    state.tab = tab;
    document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('on', t.dataset.tab === tab));
    if (render) renderTable();
  }

  async function review(verdict) {
    const p = selectedPremises();
    if (!p) return;
    const prev = p.review;
    const next = p.review === verdict ? 'unreviewed' : verdict;
    p.review = next;
    renderAll();
    try {
      const res = await fetch('/api/review', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: state.id, premises_id: p.id, review: next }) });
      if (!res.ok) throw new Error('not saved');
    } catch (e) {
      p.review = prev; renderAll();
      const ln = document.createElement('div'); ln.className = 'ln warn'; ln.textContent = 'Review not saved (is the sweep still in memory?).';
      $('feed').appendChild(ln);
    }
  }

  $('tablewrap').addEventListener('click', (e) => {
    if (e.target.closest('a')) return;
    const go = e.target.closest('[data-goto]');
    if (go) return select('premises', go.dataset.goto, true);
    const tr = e.target.closest('tr[data-type]');
    if (tr) select(tr.dataset.type, tr.dataset.id);
  });
  $('detail').addEventListener('click', (e) => {
    const rv = e.target.closest('[data-review]');
    if (rv) return review(rv.dataset.review);
    const cp = e.target.closest('[data-copy]');
    if (cp) {
      const text = cp.dataset.copy;
      if (text && navigator.clipboard) navigator.clipboard.writeText(text).then(() => { cp.textContent = 'COPIED'; setTimeout(() => { cp.textContent = 'COPY ADDRESS'; }, 1200); }).catch(() => {});
      return;
    }
    const th = e.target.closest('[data-ev]');
    if (th) { state.evIndex = Number(th.dataset.ev); renderDetail(); renderMap(); return; }
    const go = e.target.closest('[data-goto]');
    if (go) return select('premises', go.dataset.goto, true);
    const op = e.target.closest('[data-open]');
    if (op && op.dataset.open) window.open(op.dataset.open, '_blank', 'noopener');
  });
  document.querySelectorAll('.tab').forEach((t) => t.addEventListener('click', () => setTab(t.dataset.tab)));
  $('finder-close').addEventListener('click', (e) => { e.stopPropagation(); hideFinder(); });
  $('finder-view').addEventListener('click', () => { const u = $('finder').dataset.open; if (u) window.open(u, '_blank', 'noopener'); });

  // ------------------------------------------------------------------ evidence plan
  function rankedCameras(d) {
    // Every camera that plausibly saw the crash, best first, with what to show for it.
    const out = [];
    d.premises.filter((p) => p.review !== 'rejected').forEach((p) => {
      const v = sawOf(p);
      if (v === 'likely' || v === 'possible') out.push({ kind: 'premises', id: p.id, lat: p.cameras[0].lat, lon: p.cameras[0].lon, v, dist: p.distance_m, img: p.cameras[0].evidence_url, title: `${p.id} · ${p.cameras[0].camera_type.replace(/_/g, ' ').toUpperCase()}`, sub: p.address_text || 'address unresolved', tone: '' });
    });
    d.street_cameras.forEach((c, i) => { const v = (c.saw || {}).verdict; if (v === 'likely' || v === 'possible') out.push({ kind: 'street', id: String(i), lat: c.lat, lon: c.lon, v, dist: (c.saw || {}).distance_m, img: c.evidence_url, title: 'STREET FURNITURE', sub: `${c.camera_type.replace(/_/g, ' ')} camera`, tone: 'violet' }); });
    d.public_cameras.forEach((c) => { const v = (c.saw || {}).verdict; if (v === 'likely' || v === 'possible') out.push({ kind: 'public', id: c.id, lat: c.lat, lon: c.lon, v, dist: c.distance_m, img: c.image_url, live: true, title: `PUBLIC · ${c.agency.toUpperCase()}`, sub: c.name, tone: 'violet' }); });
    const rank = { likely: 0, possible: 1 };
    return out.sort((a, b) => (rank[a.v] - rank[b.v]) || (a.dist - b.dist));
  }

  function evidencePlan(d) {
    const live = d.premises.filter((p) => p.review !== 'rejected');
    const likelyPrem = live.filter((p) => sawOf(p) === 'likely');
    const otherPrem = live.filter((p) => sawOf(p) !== 'likely');
    const agencies = [...new Set(d.public_cameras.map((c) => c.agency))];
    const steps = [];
    if (likelyPrem.length) steps.push({ cls: 'urgent', when: 'TODAY · URGENT', title: 'Preservation letters to cameras that likely saw the crash', items: likelyPrem.map((p) => `${p.id} — ${p.address_text || 'address unresolved'}${p.parcel && p.parcel.owner_mailing_address ? `  (owner also at ${p.parcel.owner_mailing_address})` : ''}`) });
    if (agencies.length) steps.push({ when: 'TODAY', title: 'Public-records / preservation request to the roads authority', items: agencies.map((a) => { const n = d.public_cameras.filter((c) => c.agency === a).length; const l = d.public_cameras.filter((c) => c.agency === a && (c.saw || {}).verdict === 'likely').length; return `${a} — ${plural(n, 'camera')}${l ? `, ${l} with a clear view of the crash` : ''}`; }) });
    if (otherPrem.length) steps.push({ when: 'WITHIN 48 H', title: 'Preservation letters to the other camera premises', items: otherPrem.map((p) => `${p.id} — ${p.address_text || 'address unresolved'} (${(SAW[sawOf(p)].label || 'camera').toLowerCase()})`) });
    if (d.businesses.length) steps.push({ when: 'THIS WEEK', title: `Canvass all ${plural(d.businesses.length, 'business', 'businesses')} within ${Math.round(d.site.radius_m)} m`, items: ['Export List 1 and send the standard preservation letter to each. Many premises have a camera that is not visible from the street.'] });
    steps.push({ cls: 'note', when: 'WHY NOW', title: 'The recordings are overwriting as you read this', items: ['Consumer DVRs and doorbell clouds keep roughly 7–30 days, some as little as 24–72 hours. Send the urgent letters the same day.'] });
    return steps;
  }

  function openPlan() {
    const d = state.data;
    if (!d) return;
    $('plan-site').textContent = d.site.label || `${d.site.lat.toFixed(5)}, ${d.site.lon.toFixed(5)}`;
    const steps = evidencePlan(d);
    $('plan-body').innerHTML = steps.map((st, i) => `
      <div class="planstep ${st.cls || ''}">
        <div class="when">${esc(st.when)}</div>
        <div><h4>${st.cls === 'note' ? '' : `<span class="n">${i + 1}</span>`}${esc(st.title)}</h4><ul>${st.items.map((it) => `<li>${esc(it)}</li>`).join('')}</ul></div>
      </div>`).join('');
    $('planwrap').hidden = false;
  }

  // ------------------------------------------------------------------ reconstruction replay
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  async function replay() {
    const d = state.data;
    if (!d || state.replaying) return;
    state.replaying = true;
    state.userMoved = true;
    hideFinder();
    const btn = $('btn-replay'); btn.classList.add('on');
    const cap = $('replaycap'), step = $('replaycap-step'), text = $('replaycap-text');
    const show = (s, t) => { step.textContent = s; text.textContent = t; cap.hidden = false; };
    const cams = rankedCameras(d);
    try {
      map.easeTo({ center: [d.site.lon, d.site.lat], zoom: 17.2, pitch: state.three ? 60 : 0, bearing: -25, duration: 1400 });
      show('RECONSTRUCTION', 'Impact at the crash site'); await sleep(1500);
      $('mapwrap').classList.add('diving'); await sleep(700); $('mapwrap').classList.remove('diving');
      if (!cams.length) {
        show('NO CAMERA WITH A CLEAR VIEW', 'Canvass every business within the radius — see the Evidence Plan');
        await sleep(2600);
      } else {
        show('RECONSTRUCTION', `${cams.length} camera${cams.length > 1 ? 's' : ''} could have captured it`); await sleep(1400);
        for (let i = 0; i < cams.length && state.replaying; i++) {
          const c = cams[i];
          map.getSource('replayline').setData(fc([feat('LineString', [[c.lon, c.lat], [d.site.lon, d.site.lat]])]));
          map.easeTo({ center: [(c.lon + d.site.lon) / 2, (c.lat + d.site.lat) / 2], zoom: 17.8, duration: 1100 });
          show(`CAMERA ${i + 1} OF ${cams.length} · ${(SAW[c.v].label || '').toUpperCase()}`, `${c.title} — ${c.sub}${c.dist != null ? ` · ${Math.round(c.dist)} m` : ''}`);
          showFinder({ img: safeUrl(c.img), live: c.live, tone: c.tone, title: c.title, sub: c.sub, lon: c.lon, lat: c.lat, open: safeUrl(c.img) });
          await sleep(2300);
        }
      }
    } finally {
      map.getSource('replayline') && map.getSource('replayline').setData(EMPTY);
      cap.hidden = true; btn.classList.remove('on'); state.replaying = false;
      hideFinder();
      if (state.data) openPlan();
    }
  }

  // ------------------------------------------------------------------ exports
  function csvRows() {
    const d = state.data;
    if (state.tab === 'businesses') return [['name', 'category', 'distance_m', 'address', 'address_complete', 'address_source', 'phone', 'website', 'email', 'lat', 'lon'],
      ...d.businesses.map((b) => [b.name, b.category, b.distance_m, b.address_text, b.address_complete, b.address_source, b.phone, b.website, b.email, b.lat, b.lon])];
    if (state.tab === 'premises') return [['id', 'address', 'address_complete', 'address_source', 'owner_of_record', 'owner_mailing_address', 'kind', 'review', 'confidence', 'camera_type', 'views', 'distance_m', 'checks', 'evidence_image', 'photo_source'],
      ...d.premises.map((p) => [p.id, p.address_text, p.address_complete, p.address_source, (p.parcel || {}).owner_name, (p.parcel || {}).owner_mailing_address, p.kind, p.review, p.confidence, p.cameras[0].camera_type, p.cameras.length, p.distance_m, p.flags.join(' | '), location.origin + p.cameras[0].evidence_url, p.cameras[0].frame.viewer_url])];
    if (state.tab === 'public') return [['agency', 'camera', 'distance_m', 'site_direction_from_camera', 'likelihood', 'note', 'snapshot_url', 'lat', 'lon'],
      ...d.public_cameras.map((c) => [c.agency, c.name, c.distance_m, c.site_direction, c.likelihood, c.note, c.image_url, c.lat, c.lon])];
    return [['type', 'zone', 'operator', 'distance_m', 'direction', 'address', 'osm_url'],
      ...d.osm_cameras.map((c) => [c.kind, c.zone, c.operator, c.distance_m, c.direction, c.address_text, c.osm_url])];
  }
  $('btn-csv').addEventListener('click', () => {
    if (!state.data) return;
    // Leading = + - @ are neutralised so a spreadsheet never runs map data as a formula.
    const cell = (v) => {
      if (typeof v === 'number' || typeof v === 'boolean') return `"${v}"`;
      let s = String(v ?? '');
      if (/^[=+\-@\t\r\n]/.test(s)) s = `'${s}`; // neutralise spreadsheet formula injection
      return `"${s.replace(/"/g, '""')}"`;
    };
    const csv = csvRows().map((r) => r.map(cell).join(',')).join('\r\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
    a.download = `swanveillance_${state.tab}_${state.data.site.lat.toFixed(5)}_${state.data.site.lon.toFixed(5)}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  });

  $('btn-pack').addEventListener('click', () => {
    const d = state.data;
    if (!d) return;
    const prem = d.premises.filter((p) => p.review !== 'rejected');
    const w = window.open('', '_blank');
    if (!w) return;
    const css = 'body{font:13px/1.5 system-ui,sans-serif;color:#111;margin:32px;max-width:900px}h1{font-size:22px;margin:0}h2{font-size:15px;margin:28px 0 8px;border-bottom:2px solid #111;padding-bottom:4px}table{border-collapse:collapse;width:100%;font-size:12px}td,th{border:1px solid #bbb;padding:5px 7px;text-align:left;vertical-align:top}th{background:#eee}.p{break-inside:avoid;border:1px solid #bbb;padding:12px;margin:12px 0}.p img{width:100%;display:block;margin:8px 0}.m{color:#555;font-size:11.5px}.w{color:#a15c00}@media print{body{margin:12mm}}';
    const html = `<!doctype html><html><head><meta charset="utf-8"><title>Preservation pack ${esc(d.site.lat.toFixed(5))}, ${esc(d.site.lon.toFixed(5))}</title><style>${css}</style></head><body>
      <h1>Footage preservation pack</h1>
      <p class="m">Crash site ${esc(d.site.lat.toFixed(6))}, ${esc(d.site.lon.toFixed(6))}${d.site.label ? ` (near ${esc(d.site.label)})` : ''} · radius ${Math.round(d.site.radius_m)} m · generated ${esc(new Date().toISOString().slice(0, 16).replace('T', ' '))} UTC · public data only</p>
      <h2>Evidence plan</h2>
      ${evidencePlan(d).map((st, i) => `<div class="p"><b>${st.cls === 'note' ? '' : `${i + 1}. `}${esc(st.title)}</b> <span class="m">(${esc(st.when)})</span><ul>${st.items.map((it) => `<li>${esc(it)}</li>`).join('')}</ul></div>`).join('')}
      <h2>List 2. Premises with a visible camera (${prem.length})</h2>
      ${prem.length ? prem.map((p) => `<div class="p"><b>${esc(p.id)} · ${esc(p.address_text || 'Address unresolved')}</b> <span class="m">(${esc(p.review)}, ${pct(p.confidence)} confidence, ${fmtM(p.distance_m)} from the crash)</span>
        <img src="${esc(location.origin + p.cameras[0].evidence_url)}" alt="Evidence">
        ${sawOf(p) === 'likely' ? '<div style="color:#1a7f37;font-weight:600">Likely captured the crash (clear line of sight) — priority.</div>' : ''}
        <div class="m">Camera: ${esc(p.cameras[0].camera_type.replace(/_/g, ' '))}. ${esc(p.cameras[0].what_i_see)} Address source: ${esc(p.address_source || 'none')}. Photo: ${esc(p.cameras[0].frame.viewer_url || '')}</div>
        ${p.parcel && p.parcel.owner_name ? `<div class="m">Owner of record: ${esc(p.parcel.owner_name)}${p.parcel.owner_mailing_address ? `, mails at ${esc(p.parcel.owner_mailing_address)}` : ''}</div>` : ''}
        ${p.flags.map((f) => `<div class="w">Check: ${esc(f)}</div>`).join('')}</div>`).join('') : '<p>No premises with a camera visible in street-level imagery.</p>'}
      <h2>List 1. Businesses within ${Math.round(d.site.radius_m)} m (${d.businesses.length})</h2>
      <table><tr><th>Business</th><th>Mailing address</th><th>Phone</th><th>Website / email</th><th>Dist</th></tr>${d.businesses.map((b) => `<tr><td>${esc(b.name)}<div class="m">${esc(b.category)}</div></td><td>${esc(b.address_text)}${b.address_complete ? '' : '<div class="w">incomplete</div>'}</td><td>${esc(b.phone)}</td><td>${esc(b.website)} ${esc(b.email)}</td><td>${fmtM(b.distance_m)}</td></tr>`).join('')}</table>
      <h2>Public traffic cameras (${d.public_cameras.length})</h2>
      ${d.public_cameras.length ? `<table><tr><th>Agency</th><th>Camera</th><th>Dist</th><th>Note</th></tr>${d.public_cameras.map((c) => `<tr><td>${esc(c.agency)}</td><td>${esc(c.name)}</td><td>${fmtM(c.distance_m)}</td><td>${esc(c.note)}</td></tr>`).join('')}</table>` : '<p>None found.</p>'}
      <p class="m">Sources: OpenStreetMap contributors (ODbL), Mapillary street-level imagery (CC BY-SA), state DOT camera feeds. Addresses marked "check" need verification before mailing.</p>
      </body></html>`;
    w.document.open(); w.document.write(html); w.document.close();
  });

  // ------------------------------------------------------------------ sweep lifecycle
  function renderAll() { renderTop(); renderStages(); renderStrip(); renderTable(); renderDetail(); renderMap(); }

  function apply(payload) {
    const live = state.status === 'running' || payload.status === 'running';
    state.id = payload.id;
    state.version = payload.version;
    state.status = payload.status;
    state.data = payload.result;
    if (!state.data.street_cameras) state.data.street_cameras = [];
    announceCameras(state.data, !live);
    renderFeed(payload.events || []);
    renderAll();
  }

  async function poll() {
    clearTimeout(state.pollTimer);
    if (!state.id) return;
    const id = state.id;
    let payload = null, lost = false;
    try {
      const res = await fetch(`/api/sweep/${encodeURIComponent(id)}?v=${state.version}`);
      if (res.status === 404) lost = true;
      else payload = await res.json();
    } catch (e) { state.pollMisses = (state.pollMisses || 0) + 1; if (state.pollMisses > 8) lost = true; }
    if (id !== state.id) return; // a different case was loaded while this was in flight
    if (lost) {
      if (state.status === 'running') {
        state.status = 'done';
        const ln = document.createElement('div'); ln.className = 'ln error'; ln.textContent = 'Sweep lost (server restarted). Run it again.';
        $('feed').appendChild(ln);
        renderTop();
      }
      return;
    }
    state.pollMisses = 0;
    if (payload && !payload.unchanged && payload.result) apply(payload);
    else if (state.data && state.status === 'running') { state.data.elapsed_s += 0.7; $('n-clock').textContent = state.data.elapsed_s.toFixed(1); }
    if (state.status === 'running') state.pollTimer = setTimeout(poll, 700);
    else loadCases();
  }

  function parseCoord(text) {
    const m = String(text).match(/(-?\d{1,2}(?:\.\d+)?)\s*[,\s]\s*(-?\d{1,3}(?:\.\d+)?)/);
    if (!m) return null;
    const lat = Number(m[1]), lon = Number(m[2]);
    return Math.abs(lat) <= 90 && Math.abs(lon) <= 180 ? [lat, lon] : null;
  }

  function resetView() {
    state.sel = null; state.feedCount = 0; state.version = 0; state.userMoved = false; state.evIndex = 0; state.counters = {};
    $('feed').innerHTML = '';
    state.items = []; state.seenCams = new Set(); state.fire = []; state.replaying = false; $('planwrap').hidden = true; $('replaycap').hidden = true;
    $('strip').innerHTML = ''; $('toasts').innerHTML = '';
    refreshBeacons();
    hideFinder();
  }

  function flyToSite(lat, lon, radius) {
    map.flyTo({ center: [lon, lat], zoom: 17.5 - Math.log2(radius / 100), pitch: state.three ? 56 : 0, bearing: -18, duration: 2600, essential: true });
  }

  async function run() {
    const c = parseCoord($('coord').value);
    $('coord').classList.toggle('bad', !c);
    if (!c || state.status === 'running') return;
    const radius = Number($('radius').value);
    resetView();
    placeCrash(c[0], c[1]);
    flyToSite(c[0], c[1], radius);
    try {
      const res = await fetch('/api/sweep', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ lat: c[0], lon: c[1], radius_m: radius, max_images: Number($('depth').value) }) });
      const out = await res.json();
      if (!out.id) throw new Error(out.error || 'sweep refused');
      state.id = out.id; state.status = 'running';
      history.replaceState(null, '', `?case=${encodeURIComponent(out.id)}`);
      poll();
    } catch (e) {
      $('feed').innerHTML = '';
      const ln = document.createElement('div'); ln.className = 'ln error'; ln.textContent = `Could not start the sweep: ${e.message}`;
      $('feed').appendChild(ln);
    }
  }

  async function loadCase(id) {
    try {
      const res = await fetch(`/api/sweep/${encodeURIComponent(id)}`);
      const payload = await res.json();
      if (!payload.result) return;
      clearTimeout(state.pollTimer);
      state.status = 'done';
      resetView();
      const s = payload.result.site;
      $('coord').value = `${s.lat}, ${s.lon}`;
      apply(payload);
      map.jumpTo({ center: [s.lon, s.lat], zoom: 17.5 - Math.log2(s.radius_m / 100), pitch: state.three ? 56 : 0, bearing: -18 });
      if (payload.status === 'running') poll();
      const sel = params.get('sel');
      if (sel && sel.includes(':')) { const k = sel.indexOf(':'); setTimeout(() => select(sel.slice(0, k), sel.slice(k + 1), params.has('dive')), 1200); }
    } catch (e) { /* unknown case id */ }
  }

  async function loadCases() {
    try {
      const { cases } = await (await fetch('/api/cases')).json();
      const selEl = $('cases');
      selEl.innerHTML = '<option value="">Saved cases…</option>';
      for (const c of cases) {
        const o = document.createElement('option');
        o.value = c.id;
        o.textContent = `${c.site.label || `${c.site.lat}, ${c.site.lon}`} · ${c.businesses}B ${c.premises}P ${c.public_cameras}C`;
        selEl.appendChild(o);
      }
    } catch (e) { /* no saved cases yet */ }
  }

  function setPicking(on) {
    state.picking = on;
    $('mapwrap').classList.toggle('picking', on);
    $('btn-pick').classList.toggle('on', on);
  }

  $('btn-run').addEventListener('click', run);
  $('coord').addEventListener('keydown', (e) => { if (e.key === 'Enter') run(); });
  $('btn-pick').addEventListener('click', () => setPicking(!state.picking));
  $('btn-random').addEventListener('click', () => {
    const [name, lat, lon] = SITES[Math.floor(Math.random() * SITES.length)];
    $('coord').value = `${lat}, ${lon}`;
    $('coord').classList.remove('bad');
    $('case-label').textContent = `Demo site: ${name}`;
    placeCrash(lat, lon);
    map.flyTo({ center: [lon, lat], zoom: 16.4, pitch: state.three ? 50 : 0, duration: 1800 });
  });
  $('cases').addEventListener('change', (e) => { if (e.target.value) { history.replaceState(null, '', `?case=${encodeURIComponent(e.target.value)}`); loadCase(e.target.value); } });
  $('btn-3d').addEventListener('click', () => {
    state.three = !state.three;
    $('btn-3d').classList.toggle('on', state.three);
    map.easeTo({ pitch: state.three ? 56 : 0, duration: 700 });
    renderMap();
  });
  $('btn-orbit').addEventListener('click', () => { state.orbit = !state.orbit; state.userMoved = false; $('btn-orbit').classList.toggle('on', state.orbit); });
  $('btn-replay').addEventListener('click', replay);
  $('btn-plan').addEventListener('click', openPlan);
  $('plan-close').addEventListener('click', () => { $('planwrap').hidden = true; });
  $('plan-print').addEventListener('click', () => { $('planwrap').hidden = true; $('btn-pack').click(); });
  $('btn-sat').addEventListener('click', () => {
    state.sat = !state.sat;
    $('btn-sat').classList.toggle('on', state.sat);
    if (!state.mapReady) return;
    map.setLayoutProperty('sat', 'visibility', state.sat ? 'visible' : 'none');
    map.setPaintProperty('bld-3d', 'fill-extrusion-opacity', state.sat ? 0.55 : 0.8);
  });

  // ------------------------------------------------------------------ boot
  async function boot() {
    renderStages(); renderTable(); renderDetail();
    try { state.config = await (await fetch('/api/config')).json(); } catch (e) { state.config = {}; }
    renderKeys();
    const c = state.config;
    const lines = [
      ['MAP DATA · OPENSTREETMAP', true, 'ONLINE'],
      [`PUBLIC TRAFFIC CAMERAS · ${(c.covered_states || []).length} STATES`, true, 'ONLINE'],
      ['PARCELS + BUSINESS LISTINGS · WEST KITE', !!c.westkite, c.westkite ? 'ONLINE' : 'NO KEY'],
      ['STREET-LEVEL PHOTOS · MAPILLARY', !!c.mapillary, c.mapillary ? 'ONLINE' : 'NO TOKEN'],
      [`CAMERA DETECTION · ${(c.vision_model || 'CLAUDE').toUpperCase()}`, !!c.vision, c.vision ? 'ONLINE' : 'NO KEY'],
    ];
    const box = $('boot-lines');
    lines.forEach(([label, ok, text], i) => {
      const l = document.createElement('div'); l.className = 'l'; l.style.animationDelay = `${150 + i * 190}ms`;
      const a = document.createElement('span'); a.textContent = label;
      const b = document.createElement('b'); b.className = ok ? 'ok' : 'off'; b.textContent = text;
      l.append(a, b); box.appendChild(l);
    });
    const dismiss = () => $('boot').classList.add('gone');
    setTimeout(dismiss, params.has('noboot') ? 0 : 1500);
    $('boot').addEventListener('click', dismiss);
    loadCases();
    if (params.get('case')) loadCase(params.get('case'));
    else if (params.get('site')) { $('coord').value = params.get('site'); run(); }
    if (params.has('plan')) setTimeout(openPlan, Number(params.get('plan')) || 1500);
    if (params.has('replay')) setTimeout(replay, Number(params.get('replay')) || 2000);
  }
  boot();
})();
