(function () {
  var R = window.RUN, S = R.strip, span = S.end - S.start || 1;
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  function two(n) { return (n < 10 ? '0' : '') + n; }
  // times are shown exactly as they are in the file, so the browser's own time zone is never used
  function day(ms) { var d = new Date(ms); return d.getUTCDate() + ' ' + MON[d.getUTCMonth()]; }
  function clock(ms) { var d = new Date(ms); return two(d.getUTCHours()) + ':' + two(d.getUTCMinutes()); }
  function full(ms) { return day(ms) + ', ' + clock(ms); }
  function range(a, b) { return b - a < 60000 ? full(a) : day(a) === day(b) ? full(a) + ' to ' + clock(b) : full(a) + ' to ' + full(b); }
  function el(tag, cls, parent) { var e = document.createElement(tag); if (cls) e.className = cls; if (parent) parent.appendChild(e); return e; }
  function pct(ms) { return Math.max(0, Math.min(100, 100 * (ms - S.start) / span)); }

  // ---------- the map of problems over time
  var box = document.getElementById('strip'), tip = el('div', 'tip', document.body);
  tip.hidden = true;
  function step() {
    var steps = [1, 2, 3, 6, 12, 24, 48, 24 * 7, 24 * 14, 24 * 30, 24 * 60, 24 * 120, 24 * 365], most = innerWidth < 720 ? 4 : 8;
    for (var i = 0; i < steps.length; i++) if (span / (steps[i] * 36e5) <= most) return steps[i] * 36e5;
    return span / most;
  }
  var ticks = [], st = step();
  for (var x = Math.ceil(S.start / st) * st; x < S.end; x += st) ticks.push(x);
  function row(name, top, last) {
    var l = el('div', 'label' + (top ? ' top' : ''), box); l.textContent = name; l.title = name;
    var t = el('div', 'track' + (last ? ' last' : ''), box);
    var g = el('div', 'learnt', t); g.style.left = pct(S.learn0) + '%'; g.style.width = pct(S.learn) - pct(S.learn0) + '%';
    ticks.forEach(function (x) { el('div', 'day', t).style.left = pct(x) + '%'; });
    return t;
  }
  function showTip(e, m, head) {
    var b = e.currentTarget.getBoundingClientRect();
    tip.textContent = ''; el('b', '', tip).textContent = head + ', ' + range(m.a, m.b);
    tip.appendChild(document.createTextNode(m.x)); tip.hidden = false;
    var w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.max(8, Math.min(innerWidth - w - 8, b.left + b.width / 2 - w / 2)) + 'px';
    tip.style.top = (b.top - h - 10 > 0 ? b.top - h - 10 : b.bottom + 10) + 'px';
  }
  function mark(track, m, cls, head, go) {
    var b = el('button', 'mark ' + cls, track), w = pct(m.b) - pct(m.a);
    b.type = 'button'; b.style.left = Math.min(pct(m.a), 99.4) + '%'; b.style.width = w + '%';
    b.setAttribute('aria-label', head + ', ' + range(m.a, m.b) + '. ' + m.x);
    ['mouseenter', 'focus'].forEach(function (n) { b.addEventListener(n, function (e) { showTip(e, m, head); }); });
    ['mouseleave', 'blur'].forEach(function (n) { b.addEventListener(n, function () { tip.hidden = true; }); });
    b.addEventListener('click', function () { tip.hidden = true; go(); });
  }
  var tracks = {}, whole = S.faults.filter(function (f) { return f.s === R.all; });
  var names = S.rows.slice();
  if (S.share) names.push(R.share);
  var top = row('Machine alarms', true);
  S.messages.forEach(function (m) { mark(top, m, 'alarm', 'Machine alarm', function () { look(m.s === R.all ? '' : m.s, m.a, m.b); }); });
  names.forEach(function (n, i) { tracks[n] = row(n, false, i === names.length - 1 && !whole.length); });
  if (whole.length) tracks[R.all] = row(R.all, false, true);
  S.faults.forEach(function (f) { if (tracks[f.s]) mark(tracks[f.s], f, 'fault', f.k, function () { look(f.s === R.all ? '' : f.s, f.a, f.b); }); });
  S.alarms.forEach(function (a) { if (tracks[a.s]) mark(tracks[a.s], a, 'alarm', 'Machine alarm', function () { look(a.s, a.a, a.b); }); });
  el('div', 'corner', box);
  var axis = el('div', 'axis', box);
  ticks.forEach(function (x) {
    if (pct(x) > 93) return;
    var t = el('span', '', axis); t.style.left = pct(x) + '%'; t.textContent = st < 864e5 ? (new Date(x).getUTCHours() ? clock(x) : day(x)) : day(x);
  });

  // ---------- the chart
  var pick = document.getElementById('sensor'), chart = document.getElementById('chart'), key = document.getElementById('chart-key');
  var css = getComputedStyle(document.documentElement), C = function (n) { return css.getPropertyValue(n).trim(); };
  var now = { a: null, b: null }, asked = 0, quiet = false;
  function iso(ms) { return new Date(ms).toISOString().slice(0, 23).replace('T', ' '); }
  function pair(p) { return { x: p[0].map(iso), y: p[1] }; }
  function wash(list, color, a, b) {
    return list.filter(function (m) { return m.b >= a && m.a <= b; }).slice(0, 200).map(function (m) {
      return { type: 'rect', xref: 'x', yref: 'paper', x0: iso(Math.max(m.a, a)), x1: iso(Math.min(m.b, b)), y0: 0.07, y1: 1, fillcolor: color, opacity: 0.13, line: { width: 0 }, layer: 'below' };
    });
  }
  function look(sensor, a, b) {
    if (sensor) pick.value = sensor;
    var pad = Math.max((b - a) * 0.6, 20 * 60000);
    now = { a: Math.max(S.start, a - pad), b: Math.min(S.end, b + pad) };
    draw(); document.getElementById('chart-box').scrollIntoView({ block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  }
  function draw() {
    var id = ++asked, s = pick.value, a = now.a === null ? S.start : now.a, b = now.b === null ? S.end : now.b;
    var q = (R.api.indexOf('?') < 0 ? '?' : '&') + 'sensor=' + encodeURIComponent(s) + (now.a === null ? '' : '&start=' + Math.floor(a) + '&end=' + Math.ceil(b));
    fetch(R.api + q).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (d) {
      if (id !== asked) return;
      var tr = [], g = pair(d.good), f = pair(d.bad);
      ['hi', 'lo'].forEach(function (k) {
        if (d[k]) { var l = pair(d[k]); tr.push({ x: l.x, y: l.y, mode: 'lines', name: k === 'hi' ? 'High limit' : 'Low limit', line: { color: C('--quiet'), width: 1.5, dash: '6px,4px' }, hovertemplate: '%{y}<extra>%{fullData.name}</extra>' }); }
      });
      tr.push({ x: g.x, y: g.y, mode: 'lines', name: 'Healthy', line: { color: C('--trace'), width: 1.6 }, connectgaps: false, hovertemplate: '%{y}<extra>' + 'Healthy reading</extra>' });
      if (f.x.length) tr.push({ x: f.x, y: f.y, mode: 'lines+markers', name: 'Faulty', line: { color: C('--fault'), width: 1.6 }, marker: { color: C('--fault'), size: f.x.length < 300 ? 6 : 3 }, hovertemplate: '%{y}<extra>Faulty reading</extra>' });
      var shapes = wash(S.alarms.filter(function (m) { return m.s === s; }), C('--alarm'), a, b).concat(wash(S.faults.filter(function (m) { return m.s === s; }), C('--fault'), a, b));
      var shade = { off: '#eef2f0', idle: '#c3d2ca', loaded: '#5f7d6f', unknown: '#ffffff' }, seen = {}, extra = ['#c3d2ca', '#5f7d6f', '#93ab9f', '#dbe5df'], n = 0;
      (d.states || []).forEach(function (z) {
        if (!shade[z[2]]) shade[z[2]] = extra[n++ % extra.length];
        seen[z[2]] = shade[z[2]];
        shapes.push({ type: 'rect', xref: 'x', yref: 'paper', x0: iso(z[0]), x1: iso(z[1]), y0: 0, y1: 0.045, fillcolor: shade[z[2]], line: { width: 0 } });
      });
      quiet = true;
      Plotly.react(chart, tr, {
        margin: { l: 56, r: 14, t: 8, b: 36 }, paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: C('--sheet'), showlegend: false, hovermode: 'x unified', dragmode: 'zoom', uirevision: s,
        font: { family: C('--body'), size: 13, color: C('--quiet') }, hoverlabel: { bgcolor: C('--sheet'), font: { color: C('--ink') } },
        xaxis: { type: 'date', range: [iso(a), iso(b)], gridcolor: C('--grid'), linecolor: C('--line'), hoverformat: '%-d %b %Y, %H:%M:%S', tickformatstops: [{ dtickrange: [null, 60000], value: '%H:%M:%S' }, { dtickrange: [60000, 864e5 - 1], value: '%H:%M\n%-d %b' }, { dtickrange: [864e5, 'M1'], value: '%-d %b' }, { dtickrange: ['M1', null], value: '%b %Y' }], anchor: 'free', position: 0 },
        yaxis: { range: d.range, gridcolor: C('--grid'), zeroline: false, domain: [0.07, 1], nticks: 6, separatethousands: true, fixedrange: true }, shapes: shapes
      }, { displayModeBar: false, responsive: true, scrollZoom: false }).then(function () { quiet = false; });
      document.getElementById('span').textContent = now.a === null ? 'Drag across the chart to zoom in.' : range(a, b);
      key.textContent = '';
      function add(cls, text, color) { var k = el('span', 'k ' + cls, key); if (color) k.style.background = color; key.appendChild(document.createTextNode(text + ' ')); }
      if (g.x.length) add('pen', 'Healthy readings');
      if (f.x.length) add('fault', 'Faulty readings' + (d.outside ? ' (' + d.outside.toLocaleString('en') + ' are outside this view)' : ''));
      if (d.hi || d.lo) add('dash', 'Limits for each state');
      Object.keys(seen).forEach(function (z) { add(z === 'off' || z === 'unknown' ? z : '', z.charAt(0).toUpperCase() + z.slice(1), seen[z]); });
      if (!d.states && s !== R.share) el('span', 'hint', key).textContent = 'Zoom in to see the limits and what the machine was doing.';
      if (!g.x.length && !f.x.length) key.appendChild(document.createTextNode('There are no readings in this period.'));
    }).catch(function () { if (id === asked) key.textContent = 'The chart could not be loaded. Check that the app is still running, then choose the sensor again.'; });
  }
  pick.addEventListener('change', draw);
  document.getElementById('whole').addEventListener('click', function () { now = { a: null, b: null }; draw(); });
  document.querySelectorAll('.show').forEach(function (b) { b.addEventListener('click', function () { look(b.dataset.s, +b.dataset.a, +b.dataset.b); }); });
  function utc(v) { return Date.parse(String(v).replace(' ', 'T') + (String(v).length > 10 ? 'Z' : '')); }
  var known = function (m) { return m.s !== R.all; };
  var first = S.messages.filter(known)[0] || S.faults.filter(function (f) { return f.s !== R.all; })[0];
  if (first && first.s) pick.value = first.s;
  draw();
  var wait = setInterval(function () {
    if (!chart.on) return;
    clearInterval(wait);
    chart.on('plotly_relayout', function (e) {
      if (quiet) return;
      if (e['xaxis.range[0]'] !== undefined) { now = { a: utc(e['xaxis.range[0]']), b: utc(e['xaxis.range[1]']) }; draw(); }
      else if (e['xaxis.autorange']) { now = { a: null, b: null }; draw(); }
    });
  }, 100);
})();
