/* End-of-auction report: team grades, steals, splurges. */
(function () {
  'use strict';
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function cr(l) { return '₹' + (Math.round((Number(l) || 0) / 100 * 100) / 100) + ' Cr'; }
  function tcolor(t) { var c = (typeof teamColors !== 'undefined' && teamColors[t]) || {}; return c.primary || '#2b5cd6'; }
  var box = document.createElement('div');
  box.id = 'bwReport';
  box.innerHTML = '<div class="rp-card"><div class="rp-body"></div></div>';
  document.body.appendChild(box);
  var body = box.querySelector('.rp-body');
  var shownOnce = false;

  function me() { return (window.mpState && window.mpState.active && window.mpState.team) || (typeof userTeam !== 'undefined' ? userTeam : null); }
  function buyRow(b, good) {
    return '<div class="rp-buy"><span class="tm" style="background:' + tcolor(b.team) + '">' + esc(b.team) + '</span><b>' + esc(b.name) + '</b>' +
      '<span class="pr">' + cr(b.price) + '</span><em class="' + (good ? 'g' : 'b') + '">' + (good ? 'worth ' : 'worth only ') + cr(b.value) + '</em></div>';
  }
  function render(d) {
    var mine = me();
    var h = '<div class="rp-head"><div><div class="rp-kick">AUCTION COMPLETE</div><h2>FINAL REPORT</h2></div><button class="rp-x" data-a="close">✕</button></div>' +
      '<div class="rp-sub">' + d.sold + ' sold · ' + d.unsold + ' unsold. Grades blend squad quality, role balance, depth and value for money.</div>';
    h += '<div class="rp-grid">';
    d.teams.forEach(function (t) {
      h += '<div class="rp-team' + (t.team === mine ? ' me' : '') + '" style="--tc:' + tcolor(t.team) + '"><span class="rk">#' + t.rank + '</span>' +
        '<span class="tm">' + esc(t.team) + (t.team === mine ? ' (you)' : '') + '</span>' +
        '<span class="gr g' + esc(t.grade.charAt(0)) + '">' + esc(t.grade) + '</span>' +
        '<span class="mt">' + t.players + ' players · ✈ ' + t.overseas + ' · spent ' + cr(t.spent) + ' · left ' + cr(t.purse_left) + '</span></div>';
    });
    h += '</div><div class="rp-cols">';
    h += '<div><div class="rp-lab">BIGGEST STEALS</div>' + (d.steals.length ? d.steals.map(function (b) { return buyRow(b, true); }).join('') : '<div class="rp-none">No buys.</div>') + '</div>';
    h += '<div><div class="rp-lab">BIGGEST SPLURGES</div>' + (d.overpaid.length ? d.overpaid.map(function (b) { return buyRow(b, false); }).join('') : '<div class="rp-none">No buys.</div>') + '</div>';
    h += '<div><div class="rp-lab">COSTLIEST BUYS</div>' + (d.costliest.length ? d.costliest.map(function (b) { return '<div class="rp-buy"><span class="tm" style="background:' + tcolor(b.team) + '">' + esc(b.team) + '</span><b>' + esc(b.name) + '</b><span class="pr">' + cr(b.price) + '</span></div>'; }).join('') : '<div class="rp-none">No buys.</div>') + '</div>';
    h += '</div><div class="rp-actions"><button class="rp-btn" data-a="details">Full squads &amp; CSV</button><button class="rp-btn" data-a="league">\ud83c\udfc6 Simulate season</button><button class="rp-btn" data-a="xi">Pick XI</button><button class="rp-btn ghost" data-a="close">Close</button></div><div id="rpLeague"></div>';
    body.innerHTML = h;
  }
  function show() {
    box.classList.add('show');
    body.innerHTML = '<div class="rp-none" style="padding:30px">Working out the grades…</div>';
    fetch('/api/final_report').then(function (r) { return r.json(); }).then(function (d) { if (d && d.status === 'ok') render(d); })
      .catch(function () { body.innerHTML = '<div class="rp-none" style="padding:30px">Could not load the report.</div>'; });
  }
  function league() {
    var el = document.getElementById('rpLeague'); if (!el) return;
    el.innerHTML = '<div class="rp-none" style="padding:14px 0">Playing the season\u2026</div>';
    fetch('/api/league_sim').then(function (r) { return r.json(); }).then(function (d) {
      if (!d || d.status !== 'ok') { el.innerHTML = '<div class="rp-none">Could not simulate.</div>'; return; }
      var mine = me();
      var h = '<div class="rp-lab" style="margin-top:20px">SEASON SIMULATION \u00b7 each team plays everyone twice, then the playoffs</div>';
      if (d.champion) h += '<div class="rp-champ" style="--tc:' + tcolor(d.champion) + '">\ud83c\udfc6 CHAMPIONS <b>' + esc(d.champion) + '</b>' + (d.champion === mine ? ' (you!)' : '') + '</div>';
      h += '<div class="rp-tab-wrap"><table class="rp-tab"><thead><tr><th>#</th><th>TEAM</th><th>P</th><th>W</th><th>L</th><th>PTS</th></tr></thead><tbody>' + d.table.map(function (r) {
        return '<tr class="' + (r.pos <= 4 ? 'q ' : '') + (r.team === mine ? 'me' : '') + '"><td>' + r.pos + '</td><td><b>' + esc(r.team) + '</b></td><td>' + r.played + '</td><td>' + r.won + '</td><td>' + r.lost + '</td><td><b>' + r.points + '</b></td></tr>';
      }).join('') + '</tbody></table></div>';
      if (d.playoffs && d.playoffs.length) h += '<div class="rp-po">' + d.playoffs.map(function (m) {
        return '<div><span>' + esc(m.match) + '</span>' + esc(m.a) + ' v ' + esc(m.b) + ' \u2192 <b>' + esc(m.winner) + '</b></div>'; }).join('') + '</div>';
      h += '<button class="rp-btn ghost" data-a="league" style="margin-top:12px">Simulate again</button>';
      el.innerHTML = h;
    }).catch(function () { el.innerHTML = '<div class="rp-none">Could not simulate.</div>'; });
  }
  function hide() { box.classList.remove('show'); }
  box.addEventListener('mousedown', function (e) { if (e.target === box) hide(); });
  body.addEventListener('click', function (e) {
    var el = e.target.closest('[data-a]'); if (!el) return;
    var a = el.getAttribute('data-a');
    if (a === 'close') hide();
    else if (a === 'details') { hide(); if (typeof openResultsDashboard === 'function') openResultsDashboard(); }
    else if (a === 'xi') { hide(); if (typeof openXI === 'function') openXI(); }
    else if (a === 'league') league();
  });
  window.bwShowReport = show;
  window.bwAuctionDone = false;
  window.bwOnAuctionDone = function () {
    window.bwAuctionDone = true;
    if (!shownOnce) { shownOnce = true; setTimeout(show, 1200); }
  };
  if (typeof window.endAuction === 'function') {
    var orig = window.endAuction;
    window.endAuction = function () { var r = orig.apply(this, arguments); window.bwOnAuctionDone(); return r; };
  }
})();
