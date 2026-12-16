/* Trades modal + team detail modal for the auction screen. */
(function () {
  'use strict';
  var data = null;           // last /api/trades payload
  var st = { partner: null, give: {}, get: {}, cash: '', dir: 'from_to', msg: '', ok: true, busy: false };
  var open = false, teamOpen = null;

  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function cr(l) { var c = (Number(l) || 0) / 100; return '₹' + (Math.round(c * 100) / 100) + ' Cr'; }
  function full(t) { return (typeof TEAM_FULL_NAMES !== 'undefined' && TEAM_FULL_NAMES[t]) || t; }
  function tcolor(t) { var c = (typeof teamColors !== 'undefined' && teamColors[t]) || {}; return c.primary || '#2b5cd6'; }
  function roleName(r) { r = String(r || ''); return /wk|keeper/i.test(r) ? 'Wicketkeeper' : /all/i.test(r) ? 'All-Rounder' : /bowl/i.test(r) ? 'Bowler' : 'Batter'; }
  function roleKey(r) { r = String(r || '').toLowerCase(); return /wk|keeper/.test(r) ? 'wk' : /all/.test(r) ? 'ar' : /bowl/.test(r) ? 'bowl' : 'bat'; }
  function inRoom() { return !!(window.mpState && window.mpState.active); }
  function owner(t) {
    if (inRoom()) {
      var si = ((window.mpState.seatInfo) || {})[t];
      if (si && si.connected) return { ai: false, name: si.name };
      return { ai: true, name: 'AI' };
    }
    return { ai: t !== (data && data.actor_team), name: t === (data && data.actor_team) ? 'You' : 'AI' };
  }
  function get(url) { return fetch(url).then(function (r) { return r.json(); }); }
  function post(url, body) {
    return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      .then(function (r) { return r.json(); });
  }
  function lists(t) { return { give: t.give_players || (t.give_player ? [t.give_player] : []), get: t.receive_players || (t.receive_player ? [t.receive_player] : []) }; }
  function names(a) { return a.map(function (p) { return p.name; }).join(', '); }

  /* ---------- DOM ---------- */
  var box = document.createElement('div');
  box.id = 'bwTrades';
  box.innerHTML = '<div class="tr-card" role="dialog" aria-modal="true"><div class="tr-body"></div></div>';
  document.body.appendChild(box);
  var body = box.querySelector('.tr-body');
  var tbox = document.createElement('div');
  tbox.id = 'bwTeamView';
  tbox.innerHTML = '<div class="tv-card" role="dialog" aria-modal="true"><div class="tv-body"></div></div>';
  document.body.appendChild(tbox);
  var tbody = tbox.querySelector('.tv-body');

  box.addEventListener('mousedown', function (e) { if (e.target === box) closeTrades(); });
  tbox.addEventListener('mousedown', function (e) { if (e.target === tbox) closeTeam(); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') { closeTrades(); closeTeam(); } });

  /* ---------- Trades ---------- */
  function squadOf(t) { return ((data && data.teams && data.teams[t] && data.teams[t].squad) || []); }
  function playerRows(team, kind) {
    var sel = st[kind];
    var sq = squadOf(team);
    if (!sq.length) return '<div class="tr-empty">No players yet.</div>';
    return sq.map(function (p) {
      var on = !!sel[p.name];
      var icon = roleKey(p.role) === 'ar' || roleKey(p.role) === 'wk' ? '' : '';
      var star = (p.retained || p.traded) ? '' : '';
      return '<label class="tr-row' + (on ? ' on' : '') + '"><input type="checkbox" data-k="' + kind + '" data-n="' + esc(p.name) + '"' + (on ? ' checked' : '') + '>' +
        '<span class="nm">' + (p.retained ? '<i class="st">⭐</i>' : '') + esc(p.name) + (p.is_overseas ? ' <i class="os">✈</i>' : '') +
        '<em>' + esc(roleName(p.role)) + '</em>' + (p.traded ? '<b class="tag tg">Traded</b>' : '') + '</span>' +
        '<span class="pr">' + cr(p.price) + '</span></label>';
    }).join('');
  }
  function offerCard(t, mine) {
    var l = lists(t);
    var cash = t.cash_amount ? ' · cash ' + cr(t.cash_amount) + (t.cash_direction === 'from_to' ? ' from ' + t.from_team : ' from ' + t.to_team) : '';
    return '<div class="tr-offer"><div class="h"><b>' + esc(t.from_team) + '</b> ⇄ <b>' + esc(t.to_team) + '</b><span>' + esc(t.trade_id) + '</span></div>' +
      '<div class="b">' + esc(t.from_team) + ' gives <b>' + esc(names(l.give)) + '</b><br>' + esc(t.to_team) + ' gives <b>' + esc(names(l.get)) + '</b>' + esc(cash) + '</div>' +
      '<div class="a">' + (mine === 'in'
        ? '<button class="tr-btn ok" data-a="acc" data-id="' + esc(t.trade_id) + '">Accept</button><button class="tr-btn" data-a="rej" data-id="' + esc(t.trade_id) + '">Reject</button>'
        : '<button class="tr-btn" data-a="can" data-id="' + esc(t.trade_id) + '">Cancel</button>') + '</div></div>';
  }
  function render() {
    if (!open) return;
    if (!data) { body.innerHTML = '<div class="tr-empty">Loading…</div>'; return; }
    var me = data.actor_team;
    var all = Object.keys(data.teams || {});
    var others = all.filter(function (t) { return t !== me; });
    if (!st.partner || st.partner === me || others.indexOf(st.partner) < 0) st.partner = others[0] || null;
    var trades = data.trades || [];
    var incoming = trades.filter(function (t) { return t.status === 'pending' && t.to_team === me; });
    var pending = trades.filter(function (t) { return t.status === 'pending' && t.from_team === me; });
    var done = trades.filter(function (t) { return t.status === 'accepted'; });
    var ow = st.partner ? owner(st.partner) : { ai: true };
    var nG = Object.keys(st.give).length, nR = Object.keys(st.get).length;
    var can = me && st.partner && nG && nR && !st.busy;

    var h = '<div class="tr-head"><div class="tr-title"><span class="ic">⇄</span>TRADES</div><button class="tr-x" data-a="close" aria-label="Close">✕</button></div>' +
      '<p class="tr-sub">Live trades: the auction keeps running. Teams bidding on the player on the block have to wait for the hammer. Players keep their price when they move, and you can add cash. AI owners accept deals that make them better off.</p>';
    if (st.msg) h += '<div class="tr-msg ' + (st.ok ? 'ok' : 'err') + '">' + esc(st.msg) + '</div>';
    if (st.counter) h += '<div class="tr-counter"><span>Counter-offer: add <b>' + cr(st.counter.cash_amount) + '</b> cash and the deal goes through.</span><button class="tr-btn ok" data-a="counter">Accept counter</button></div>';
    if (!me) { body.innerHTML = h + '<div class="tr-empty">Pick a franchise first to trade.</div>'; return; }

    if (incoming.length) h += '<div class="tr-lab">INCOMING OFFERS (' + incoming.length + ')</div>' + incoming.map(function (t) { return offerCard(t, 'in'); }).join('');
    if (pending.length) h += '<div class="tr-lab">YOUR PENDING OFFERS (' + pending.length + ')</div>' + pending.map(function (t) { return offerCard(t, 'out'); }).join('');

    h += '<div class="tr-lab">MAKE AN OFFER</div><div class="tr-pills">' + others.map(function (t) {
      var o = owner(t);
      return '<button class="tr-pill' + (t === st.partner ? ' on' : '') + '" data-a="partner" data-t="' + esc(t) + '">' + esc(t) + ' <span>' + (o.ai ? '🤖' : '👤') + '</span></button>';
    }).join('') + '</div>';

    h += '<div class="tr-cols"><div><div class="tr-col-h">You give (' + esc(me) + ')</div><div class="tr-list">' + playerRows(me, 'give') + '</div></div>' +
      '<div><div class="tr-col-h">You get (' + esc(st.partner || '') + ' · ' + (ow.ai ? 'AI' : esc(ow.name)) + ')</div><div class="tr-list">' + (st.partner ? playerRows(st.partner, 'get') : '') + '</div></div></div>';

    h += '<div class="tr-cash"><label>Cash (optional)</label><div class="inp"><span>₹</span><input id="trCash" type="number" min="0" step="0.25" inputmode="decimal" placeholder="Cr" value="' + esc(st.cash) + '"></div>' +
      '<div class="tr-seg"><button class="' + (st.dir === 'from_to' ? 'on' : '') + '" data-a="dir" data-d="from_to">I pay</button><button class="' + (st.dir === 'to_from' ? 'on' : '') + '" data-a="dir" data-d="to_from">They pay</button></div></div>';
    h += '<button class="tr-offer-btn" data-a="send"' + (can ? '' : ' disabled') + '>' + (st.busy ? 'Sending…' : 'Offer to ' + esc(st.partner || '') + (ow.ai ? ' AI' : '')) + '</button>';

    h += '<div class="tr-lab">COMPLETED TRADES (' + done.length + ')</div>';
    h += done.length ? done.map(function (t) {
      var l = lists(t);
      var cash = t.cash_amount ? ' · ' + cr(t.cash_amount) + ' paid by ' + (t.cash_direction === 'from_to' ? t.from_team : t.to_team) : '';
      return '<div class="tr-done"><b>' + esc(t.from_team) + '</b> gave ' + esc(names(l.give)) + ' ⇄ <b>' + esc(t.to_team) + '</b> gave ' + esc(names(l.get)) + esc(cash) + '</div>';
    }).join('') : '<div class="tr-empty">None yet.</div>';

    var keepScroll = body.scrollTop;
    body.innerHTML = h;
    body.scrollTop = keepScroll;
  }
  function refresh() {
    return get('/api/trades').then(function (d) {
      if (d && d.status === 'ok') {
        data = d;
        try { if (d.teams && typeof updateTeamsUI === 'function') updateTeamsUI(d.teams); } catch (e) {}
        try { if (typeof updateTradeBadgeCount === 'function') updateTradeBadgeCount(d.trades, d.actor_team); } catch (e) {}
        // drop selections that no longer exist
        ['give', 'get'].forEach(function (k) {
          var team = k === 'give' ? d.actor_team : st.partner;
          var have = {}; squadOf(team).forEach(function (p) { have[p.name] = 1; });
          Object.keys(st[k]).forEach(function (n) { if (!have[n]) delete st[k][n]; });
        });
        if (open) render();
        if (teamOpen) renderTeam();
      }
    }).catch(function () {});
  }
  function say(m, ok) { st.msg = m; st.ok = ok !== false; if (open) render(); }

  function send() {
    var me = data && data.actor_team;
    st.busy = true; render();
    var cashCr = parseFloat(st.cash || '0') || 0;
    post('/api/trades/create', {
      from_team: me, to_team: st.partner,
      give_players: Object.keys(st.give), receive_players: Object.keys(st.get),
      cash_amount: Math.round(cashCr * 100), cash_direction: cashCr > 0 ? st.dir : 'none'
    }).then(function (d) {
      st.busy = false;
      say(d.msg || (d.status === 'success' ? 'Offer sent.' : 'Trade failed.'), d.status === 'success');
      st.counter = (d.status === 'declined' && d.counter) ? d.counter : null;
      if (d.status === 'success' || (d.status === 'declined' && !st.counter)) { st.give = {}; st.get = {}; st.cash = ''; }
      return refresh();
    }).catch(function () { st.busy = false; say('Network error sending the offer.', false); });
  }
  function respond(id, dec) {
    post('/api/trades/respond', { trade_id: id, decision: dec }).then(function (d) {
      say(d.msg || 'Trade updated.', d.status === 'success'); return refresh();
    }).catch(function () { say('Network error.', false); });
  }
  function cancel(id) {
    post('/api/trades/cancel', { trade_id: id }).then(function (d) {
      say(d.msg || 'Trade cancelled.', d.status === 'success'); return refresh();
    }).catch(function () { say('Network error.', false); });
  }

  body.addEventListener('click', function (e) {
    var el = e.target.closest('[data-a]');
    if (!el) return;
    var a = el.getAttribute('data-a');
    if (a === 'close') closeTrades();
    else if (a === 'partner') { st.partner = el.getAttribute('data-t'); st.get = {}; st.msg = ''; st.counter = null; render(); }
    else if (a === 'dir') { st.dir = el.getAttribute('data-d'); render(); }
    else if (a === 'send') { if (!el.disabled) { st.counter = null; send(); } }
    else if (a === 'counter') { if (st.counter) { st.cash = String(st.counter.cash_amount / 100); st.dir = 'from_to'; st.counter = null; send(); } }
    else if (a === 'acc') respond(el.getAttribute('data-id'), 'accept');
    else if (a === 'rej') respond(el.getAttribute('data-id'), 'reject');
    else if (a === 'can') cancel(el.getAttribute('data-id'));
  });
  body.addEventListener('change', function (e) {
    var cb = e.target;
    if (cb && cb.matches && cb.matches('input[type=checkbox][data-k]')) {
      var k = cb.getAttribute('data-k'), n = cb.getAttribute('data-n');
      if (cb.checked) st[k][n] = 1; else delete st[k][n];
      st.counter = null;
      render();
    }
  });
  body.addEventListener('input', function (e) {
    if (e.target && e.target.id === 'trCash') {
      st.cash = e.target.value;
    }
  });

  function openTrades() {
    open = true; st.msg = ''; box.classList.add('show'); render(); refresh();
  }
  function closeTrades() { open = false; box.classList.remove('show'); }

  /* ---------- Team detail ---------- */
  function renderTeam() {
    var t = teamOpen;
    if (!t) return;
    var d = data && data.teams && data.teams[t];
    if (!d) {
      var ts = (typeof teamsState !== 'undefined' && teamsState[t]) || null;
      if (!ts) { tbody.innerHTML = '<div class="tr-empty">Loading…</div>'; return; }
      d = { budget: ts.budget, squad: ts.squad || [], total_players: ts.total_players, overseas_count: ts.overseas_count, rtm_left: 0 };
    }
    var sq = d.squad || [];
    var caps = (typeof squadCaps === 'function') ? squadCaps() : { max: 25, os: 8 };
    var cnt = { bat: 0, wk: 0, ar: 0, bowl: 0 };
    sq.forEach(function (p) { cnt[roleKey(p.role)]++; });
    var retained = (typeof retainedPlayerNames !== 'undefined' && retainedPlayerNames[t]) || [];
    var c = tcolor(t);
    var h = '<div class="tv-head"><span class="badge" style="background:' + c + '">' + esc(t) + '</span><h3>' + esc(full(t)).toUpperCase() + '</h3>' +
      '<button class="tv-close tv-scout-btn" data-a="scout">🤖 AI Scout</button>' +
      ((inRoom() && window.mpState.isHost && t !== window.mpState.team && !owner(t).ai) ? '<button class="tv-close tv-kick" data-a="kick">Remove player</button>' : '') +
      '<button class="tv-close" data-a="close">Close</button></div>' +
      '<div class="tv-sum">Purse <b>' + cr(d.budget) + '</b><span>' + sq.length + '/' + caps.max + ' players</span><span>✈ ' + (d.overseas_count || 0) + '/' + caps.os + '</span>' +
      '<span>BAT ' + cnt.bat + ' · WK ' + cnt.wk + ' · AR ' + cnt.ar + ' · BOWL ' + cnt.bowl + '</span><span>RTM left ' + (d.rtm_left || 0) + '</span></div>' +
      '<div id="tvScoutBox"></div>';
    if (!sq.length) h += '<div class="tr-empty">No players yet.</div>';
    else {
      h += '<div class="tv-tab-wrap"><table class="tv-tab"><thead><tr><th>PLAYER</th><th>ROLE</th><th class="r">PRICE</th></tr></thead><tbody>' + sq.map(function (p) {
        var tags = '';
        if (p.is_capped === false) tags += '<b class="tag un">Uncapped</b>';
        if (p.retained || (!p.traded && retained.indexOf(p.name) > -1)) tags += '<b class="tag rt">Retained</b>';
        if (p.traded) tags += '<b class="tag tg">Traded from ' + esc(p.traded_from || '') + '</b>';
        return '<tr><td>' + esc(p.name) + (p.is_overseas ? ' <i class="os">✈</i>' : '') + tags + '</td><td>' + esc(roleName(p.role)) + '</td><td class="r">' + cr(p.price) + '</td></tr>';
      }).join('') + '</tbody></table></div>';
    }
    var away = [];
    ((data && data.trades) || []).forEach(function (tr) {
      if (tr.status !== 'accepted') return;
      var l = lists(tr);
      if (tr.from_team === t) away.push({ names: names(l.give), to: tr.to_team, got: names(l.get) });
      else if (tr.to_team === t) away.push({ names: names(l.get), to: tr.from_team, got: names(l.give) });
    });
    if (away.length) {
      h += '<div class="tv-sec">TRADED AWAY</div>' + away.map(function (x) {
        return '<div class="tv-away"><b>' + esc(x.names) + '</b> → ' + esc(x.to) + '<span>for ' + esc(x.got) + '</span></div>';
      }).join('');
    }
    tbody.innerHTML = h;
  }
  function openTeam(t) {
    teamOpen = t; tbox.classList.add('show'); renderTeam(); refresh();
  }
  function closeTeam() { teamOpen = null; tbox.classList.remove('show'); }
  tbody.addEventListener('click', function (e) {
    if (e.target.closest('[data-a="scout"]')) {
      var boxEl = document.getElementById('tvScoutBox');
      if (!boxEl || !teamOpen) return;
      boxEl.innerHTML = '<div class="tv-scout">Scouting ' + esc(teamOpen) + '…</div>';
      get('/api/ai_squad_scout?team=' + encodeURIComponent(teamOpen)).then(function (d) {
        if (!d || d.status !== 'ok') { boxEl.innerHTML = '<div class="tv-scout">Could not analyse squad.</div>'; return; }
        boxEl.innerHTML = '<div class="tv-scout"><h4>🤖 AI Squad Scout · ' + esc(d.source || 'engine') + '</h4>' +
          '<p><b>Strengths:</b> ' + esc((d.strengths || []).join(' · ')) + '</p>' +
          '<p><b>Gaps:</b> ' + esc((d.weaknesses || []).join(' · ')) + '</p>' +
          '<p><b>Advice:</b> ' + esc(d.trade_advice || '') + '</p></div>';
      }).catch(function () { boxEl.innerHTML = '<div class="tv-scout">Could not analyse squad.</div>'; });
      return;
    }
    if (e.target.closest('[data-a="kick"]')) {
      if (confirm('Remove the player on ' + teamOpen + '? AI will take over the team.') && window.mpKickTeam) window.mpKickTeam(teamOpen);
      closeTeam(); return;
    }
    if (e.target.closest('[data-a="close"]')) closeTeam();
  });

  /* ---------- hook into the page ---------- */
  window.bwOpenTeam = openTeam;
  window.openTradeCenter = openTrades;
  window.closeTradeCenter = closeTrades;
  window.refreshTradeCenter = refresh;
  window.showTradeNotif = function (m, ok) { if (open && m) { st.msg = m; st.ok = ok !== false; render(); } };
  window.respondTrade = respond;
  window.cancelTrade = cancel;
  window.bwTradesIsOpen = function () { return open; };
  window.addEventListener('beforeunload', function () {});
})();
