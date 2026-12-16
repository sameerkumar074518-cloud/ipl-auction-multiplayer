/* Live auction screen. Reads the state the existing auction logic already keeps
   (teamsState, currentPlayer, timerValue, bidLog, mpState ...) and draws it into #bw.
   It never changes auction rules: every button calls the same functions/endpoints as before. */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var esc = function (v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };
  var root = $('bw');
  if (!root) return;

  /* ── formatting helpers ── */
  function cr(lakhs, opts) {
    var v = Number(lakhs) || 0;
    if (v < 100 && !(opts && opts.forceCr)) return '₹' + Math.round(v) + ' L';
    var c = v / 100;
    var s = (Math.round(c * 100) / 100).toString();
    return '₹' + s + ' Cr';
  }
  var COUNTRY = {
    'India': 'IND', 'Afghanistan': 'AFG', 'Australia': 'AUS', 'England': 'ENG', 'South Africa': 'RSA',
    'New Zealand': 'NZ', 'West Indies': 'WI', 'Sri Lanka': 'SL', 'Bangladesh': 'BAN', 'Pakistan': 'PAK',
    'Zimbabwe': 'ZIM', 'Ireland': 'IRE', 'Netherlands': 'NED', 'USA': 'USA', 'Nepal': 'NEP', 'Scotland': 'SCO',
    'UAE': 'UAE', 'Namibia': 'NAM', 'Canada': 'CAN'
  };
  function roleKey(role) {
    var r = String(role || '').toLowerCase();
    if (r.indexOf('wk') > -1 || r.indexOf('keeper') > -1) return 'wk';
    if (r.indexOf('all') > -1) return 'ar';
    if (r.indexOf('bowl') > -1) return 'bowl';
    return 'bat';
  }
  var ROLE_ICON = { wk: '🧤', ar: '⭐', bowl: '🎯', bat: '🏏' };
  var GROUPS = [
    { k: 'wk', label: 'Wicketkeepers', target: 2 },
    { k: 'bat', label: 'Batters', target: 6 },
    { k: 'ar', label: 'All-rounders', target: 6 },
    { k: 'bowl', label: 'Bowlers', target: 8 }
  ];
  function colors(t) {
    var c = (typeof teamColors !== 'undefined' && teamColors[t]) || {};
    return { p: c.primary || '#2b5cd6', s: c.secondary || '#12306f' };
  }
  function shade(hex, amt) {
    var m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
    if (!m) return hex;
    var n = parseInt(m[1], 16), r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    var f = function (x) { return Math.max(0, Math.min(255, Math.round(x + amt * (amt < 0 ? x : 255 - x)))); };
    return '#' + ((1 << 24) + (f(r) << 16) + (f(g) << 8) + f(b)).toString(16).slice(1);
  }
  function lum(hex) {
    var m = /^#?([0-9a-f]{6})$/i.exec(hex || '');
    if (!m) return 0;
    var n = parseInt(m[1], 16);
    return (0.299 * ((n >> 16) & 255) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255;
  }
  function teamName(t) { return (typeof TEAM_FULL_NAMES !== 'undefined' && TEAM_FULL_NAMES[t]) || t; }
  function inRoom() { return !!(window.mpState && window.mpState.active); }
  function myTeam() { return inRoom() ? (window.mpState.team || userTeam) : userTeam; }
  function maxSquad() { return (typeof squadCaps === 'function') ? squadCaps() : { max: 25, os: 8 }; }

  /* ── track who leads the bid (wraps the existing bid renderer; logic untouched) ── */
  window._bwBidder = null; window._bwBidderFor = null;
  if (typeof window.updateBidUI === 'function') {
    var _ub = window.updateBidUI;
    window.updateBidUI = function (price, team) {
      window._bwBidder = team || null;
      window._bwBidderFor = (typeof currentPlayer !== 'undefined' && currentPlayer) ? currentPlayer.name : null;
      return _ub.apply(this, arguments);
    };
  }
  if (typeof window.renderPlayerCardFromState === 'function') {
    var _rp = window.renderPlayerCardFromState;
    window.renderPlayerCardFromState = function (p, opts) {
      opts = opts || {};
      window._bwBidder = opts.current_bidder || null;
      window._bwBidderFor = p ? p.name : null;
      window._bwPaused = !!opts.paused;
      return _rp.apply(this, arguments);
    };
  }
  function bidder() {
    var p = (typeof currentPlayer !== 'undefined') ? currentPlayer : null;
    return (p && window._bwBidderFor === p.name) ? window._bwBidder : null;
  }

  /* ── lot info from the server (set progress, price context, leaderboard) ── */
  var info = { lot: null, top_buys: [], activity: [], unsold: [] };
  var infoKey = '', infoBusy = false;
  function fetchInfo(force) {
    var p = (typeof currentPlayer !== 'undefined') ? currentPlayer : null;
    var key = (p ? p.name : '-') + '|' + (document.getElementById('hdrSold') ? document.getElementById('hdrSold').textContent : '') + '|' + (typeof totalSold !== 'undefined' ? totalSold : '');
    if (!force && key === infoKey) return;
    if (infoBusy) return;
    infoKey = key; infoBusy = true;
    fetch('/api/lot_info').then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      infoBusy = false;
      if (d) { info = d; lastSig = ''; render(); }
    }).catch(function () { infoBusy = false; });
  }

  /* ── static skeleton pieces ── */
  var state = { side: 'top', coachOff: null, open: {}, menu: false };

  function ownerOf(t) {
    var me = myTeam();
    var seats = (window.mpState && window.mpState.seatInfo) || {};
    if (inRoom()) {
      var si = seats[t];
      if (si && si.connected) return { human: true, txt: esc(si.name) + (t === me ? ' (you)' : '') };
      if (si && (si.phase === 'hold' || si.phase === 'ai')) return { human: false, txt: 'AI · ' + esc(si.name) + ' away' };
      return { human: false, txt: '🤖 AI' };
    }
    if (t === me) {
      var nm = ($('p1PlayerName') && $('p1PlayerName').value.trim()) || 'You';
      return { human: true, txt: esc(nm) + ' (you)' };
    }
    return { human: false, txt: '🤖 AI' };
  }

  function renderTeams(bid) {
    var list = (typeof TEAM_LIST !== 'undefined') ? TEAM_LIST : Object.keys(teamsState || {});
    var caps = maxSquad(), me = myTeam();
    var html = list.map(function (t) {
      var d = (teamsState && teamsState[t]) || {};
      var c = colors(t), dark = lum(c.p) > 0.62;
      var o = ownerOf(t);
      return '<div class="bw-team' + (t === bid ? ' lead' : '') + (t === me ? ' me' : '') + (dark ? ' dark-text' : '') +
        '" style="--tc1:' + c.p + ';--tc2:' + shade(c.p, -0.42) + '" data-team="' + esc(t) + '">' +
        (t === bid ? '<span class="lead-tag">LEADING</span>' : '') +
        '<div class="code bw-disp">' + esc(t) + '</div>' +
        '<div class="purse bw-disp">' + cr(d.budget || 0, { forceCr: true }).replace(' Cr', '<small>Cr</small>') + '</div>' +
        '<div class="meta">' + (d.total_players || 0) + ' players · ' + (d.overseas_count || 0) + ' ✈</div>' +
        '<span class="owner">' + (o.human ? '<span class="d"></span>' : '') + o.txt + '</span></div>';
    }).join('');
    var box = $('bwTeams');
    box.className = 'bw-teams' + (list.length > 10 ? ' n15' : '');
    box.innerHTML = html;
  }

  function nextBidLakhs(cur, hasBidder) {
    if (!hasBidder) return cur;
    return cur + ((typeof getIncrement === 'function') ? getIncrement(cur) : 20);
  }

  function coachText(p, cur, bid, lot, squad, budget) {
    if (!lot) return null;
    var lo = lot.expected_low, hi = lot.expected_high;
    var range = cr(lo) + '–' + cr(hi);
    var key = roleKey(p.role), g = GROUPS.filter(function (x) { return x.k === key; })[0];
    var have = squad.filter(function (s) { return roleKey(s.role) === key; }).length;
    var needs = g && have < g.target;
    var next = nextBidLakhs(cur, !!bid);
    if (bid === myTeam()) return 'You are leading at ' + cr(cur) + '. His range tops out around ' + cr(hi) + ' – hold your nerve.';
    if (next > budget) return 'Out of reach: the next bid (' + cr(next) + ') is more than your purse.';
    if (cur < lo) return '<b>Steal!</b> Still under his ' + range + ' range' + (needs ? ' and he walks into your XI.' : '.');
    if (cur <= hi) return 'Fair zone: ' + cr(cur) + ' sits inside ' + range + '.' + (needs ? ' Fills a ' + g.label.toLowerCase().replace(/s$/, '') + ' slot you still need.' : '');
    return '<b>Overpay alert:</b> already above his ' + range + ' range. Let someone else blink.';
  }

  function chip(label) { return '<span class="bw-chip">' + label + '</span>'; }

  var lastSig = '';
  function render() {
    if (!$('auctionUI') || !$('auctionUI').classList.contains('visible')) return;
    document.body.classList.add('bw-on');
    var p = (typeof currentPlayer !== 'undefined') ? currentPlayer : null;
    var cur = Number(window._currentBidLakhs) || (p ? p.base_price : 0);
    var bid = bidder();
    var me = myTeam();
    var d = (teamsState && teamsState[me]) || {};
    var squad = d.squad || [];
    var budget = d.budget || 0;
    var caps = maxSquad();
    var bidBtn = $('bidBtn'), passBtn = $('passBtn');
    var paused = !!(window.mpState && window.mpState.paused);
    var tv = (typeof timerValue !== 'undefined') ? timerValue : 0;
    var logSig = (typeof bidLog !== 'undefined' ? bidLog : []).slice(0, 8).map(function (b) { return b.team + b.amount; }).join(',');
    var seat = JSON.stringify((window.mpState && window.mpState.seatInfo) || {});
    var sig = [p && p.name, cur, bid, tv, paused, bidBtn && bidBtn.disabled, passBtn && passBtn.disabled, passBtn && passBtn.textContent,
      JSON.stringify(teamsState), logSig, seat, JSON.stringify(info.lot), state.side, state.coachOff, JSON.stringify(state.open),
      info.top_buys.length, info.activity.length, info.unsold.length, me, window.mpState && window.mpState.isHost, state.menu].join('|');
    if (sig === lastSig) return;
    lastSig = sig;

    /* top bar */
    var mp = inRoom();
    var online = 0;
    if (mp) { var seats = window.mpState.seatInfo || {}; Object.keys(seats).forEach(function (t) { if (seats[t].connected) online++; }); }
    $('bwOnline').style.display = mp ? '' : 'none';
    $('bwOnline').innerHTML = '<span class="dot"></span>' + online + ' online · Players';
    $('bwRoom').style.display = mp ? '' : 'none';
    $('bwRoom').textContent = mp ? (window.mpState.roomId || '') : '';
    var host = mp && window.mpState.isHost;
    $('bwPause').style.display = host ? '' : 'none';
    $('bwPause').innerHTML = paused ? '▶ Resume' : '⏸ Pause';
    $('bwHammer').style.display = host ? '' : 'none';
    $('bwHammer').disabled = !p;
    $('bwMenu').classList.toggle('open', state.menu);

    /* set strip */
    var lot = info.lot;
    var setCode = (p && p.set) || '';
    var label = (lot && lot.set_label) || setCode || 'Auction';
    var parts = label.split(' · ');
    $('bwSetName').innerHTML = parts.length > 1 ? esc(parts[0]) + ' · <b>' + esc(parts[1]) + '</b>' : esc(label);
    if (lot) {
      $('bwSetLot').textContent = 'Lot ' + lot.lot_no + ' of ' + lot.lots_total + ' · ' + lot.set_left + ' left in this set';
      $('bwSetBar').firstElementChild.style.width = Math.min(100, Math.round(((lot.lot_no - 1) / Math.max(1, lot.lots_total)) * 100)) + '%';
      var names = (lot.set_names || []);
      $('bwStill').innerHTML = names.length
        ? '<span>Still in set</span>' + names.slice(0, 4).map(function (n) { return '<span class="nm">' + esc(n.split(' ').slice(-1)[0]) + '</span>'; }).join('') + (names.length > 4 ? '<span class="more">+' + (names.length - 4) + '</span>' : '')
        : '<span>Last player of the set</span>';
    } else {
      $('bwSetLot').textContent = '';
      $('bwStill').innerHTML = '';
    }

    renderTeams(bid);

    /* lot + bid card */
    if (!p) {
      var canBring = (!mp || window.mpState.isHost) && !window.bwAuctionDone;
      var lr = window._bwLast, lrTxt = '';
      if (lr && lr.player_name) lrTxt = (lr.result_status === 'sold' && lr.winner) ? esc(lr.player_name) + ' SOLD to ' + esc(lr.winner) + ' for ' + cr(lr.price) : esc(lr.player_name) + ' went UNSOLD';
      $('bwStageBody').innerHTML = '<div class="bw-wait">' + (lrTxt ? '<div class="s" style="color:#f59e0b;font-weight:700;margin-bottom:8px">' + lrTxt + '</div>' : '') + '<div class="t bw-disp">' + (window.bwAuctionDone ? 'Auction complete' : canBring ? 'Ready for the next player' : 'Next player coming up') + '</div><div class="s">' +
        (window.bwAuctionDone ? 'All players are done. See how every team did.' : canBring ? 'If nothing appears in a few seconds, press the button.' : 'Waiting for the host to continue\u2026') + '</div>' +
        (window.bwAuctionDone ? '<button class="bw-bid bw-disp" style="max-width:360px;margin-top:22px" data-act="report">VIEW FINAL REPORT</button>' : '') +
        (canBring ? '<button class="bw-bid bw-disp" style="max-width:360px;margin-top:22px" data-act="bring">BRING NEXT PLAYER</button>' : '') + '</div>';
      $('bwBids').innerHTML = '';
    } else {
      var inc = nextBidLakhs(cur, !!bid);
      var leading = bid === me;
      var bd = bid ? colors(bid) : null;
      var passed = !!(passBtn && /PASSED/i.test(passBtn.textContent));
      var canBid = !!(bidBtn && !bidBtn.disabled) && !paused;
      var ccode = COUNTRY[p.country] || String(p.country || '').slice(0, 3).toUpperCase();
      var rk = roleKey(p.role);
      var initials = String(p.name).split(/\s+/).map(function (w) { return w[0]; }).join('').slice(0, 3).toUpperCase();
      var total = (mp && window.mpState.timerTotal) || (mp ? (window.mpState.bidTimerSeconds || 10) : (typeof soloBidTimer !== 'undefined' ? soloBidTimer : 10)) || 10;
      var frac = Math.max(0, Math.min(1, tv / total));
      var C = 2 * Math.PI * 26;
      var bo = bid ? (ownerOf(bid)) : null;
      var tiles;
      var t1 = (lot && lot.prev_price) ? [cr(lot.prev_price), 'with ' + lot.prev_team] : [cr(p.base_price), 'base price'];
      var t2 = (lot && lot.real_price) ? [cr(lot.real_price), 'real market'] : (lot ? [cr(lot.fair_price), 'model value'] : ['—', 'real market']);
      var t3 = lot ? [cr(lot.expected_low).replace(' Cr', '') + '–' + cr(lot.expected_high).replace('₹', ''), 'expected price'] : ['—', 'expected price'];
      tiles = [t1, t2, t3].map(function (t) { return '<div class="bw-tile"><div class="v bw-disp">' + esc(t[0]) + '</div><div class="l">' + esc(t[1]) + '</div></div>'; }).join('');
      var coach = (state.coachOff === p.name) ? null : coachText(p, cur, bid, lot, squad, budget);
      var call;
      if (paused) call = '⏸ Auction paused';
      else if (!bid) call = '🔨 Opening at ' + cr(cur) + '. Who will start?';
      else if (tv <= 1 && tv > 0) call = '🔨 Going twice… ' + cr(cur) + ' with ' + esc(teamName(bid));
      else if (tv <= 3 && tv > 0) call = '🔨 Going once… ' + cr(cur) + ' with ' + esc(teamName(bid));
      else call = '🔨 ' + cr(cur) + ' with ' + esc(teamName(bid)) + '. ' + cr(inc) + ', anyone?';
      $('bwStageBody').innerHTML =
        '<div class="bw-stage-top">' +
          '<div class="bw-lot"><div class="bw-wm bw-disp">' + esc(initials) + '</div>' +
            '<div class="bw-lot-head"><span class="bw-lotno">Lot ' + (lot ? lot.lot_no : '') + '</span><span class="bw-lotset">' + esc(label) + '</span></div>' +
            '<div class="bw-name bw-disp">' + esc(p.name) + '</div>' +
            '<div class="bw-chips">' +
              chip(ROLE_ICON[rk] + ' ' + esc(p.role)) +
              chip((p.is_overseas ? '✈ ' : '') + esc(ccode)) +
              chip(p.is_capped ? 'Capped' : 'Uncapped') +
              chip('Base ' + cr(p.base_price)) +
              (p.age ? chip('Age ' + esc(p.age)) : '') +
            '</div>' +
            '<div class="bw-tiles">' + tiles + '</div>' +
            (coach ? '<div class="bw-coach"><div class="t">⚡ COACH</div>' + coach + '<button class="x" data-act="coach-x" aria-label="Dismiss">✕</button></div>' : '') +
            '<div class="bw-call">' + call + '</div>' +
          '</div>' +
          '<div class="bw-bidcard">' +
            '<div class="bw-ring' + (tv > 0 && tv <= 3 ? ' low' : '') + '"><svg viewBox="0 0 64 64"><circle class="bg" cx="32" cy="32" r="26" fill="none" stroke-width="5"/>' +
              '<circle class="fg" cx="32" cy="32" r="26" fill="none" stroke-width="5" stroke-linecap="round" stroke-dasharray="' + C.toFixed(1) + '" stroke-dashoffset="' + (C * (1 - frac)).toFixed(1) + '"/></svg>' +
              '<div class="n bw-disp">' + (paused ? '⏸' : Math.max(0, tv)) + '</div></div>' +
            '<div class="bw-bc-l">CURRENT BID</div>' +
            '<div class="bw-bc-price bw-disp">' + cr(cur, { forceCr: true }).replace('₹', '₹').replace(' Cr', '<small>Cr</small>') + '</div>' +
            '<div class="bw-bc-team">' + (bid
              ? '<span class="badge" style="background:' + bd.p + (lum(bd.p) > .62 ? ';color:#14203f' : '') + '">' + esc(bid) + '</span><span>' + esc(teamName(bid)) + ' · ' + (bo ? bo.txt.replace('🤖 ', '') : '') + '</span>'
              : '<span style="color:#93a4cf">No bids yet</span>') + '</div>' +
            '<div class="bw-purse"><span>Your purse <b>' + cr(budget, { forceCr: true }) + '</b></span><span><b>' + (d.total_players || 0) + '</b>/' + caps.max + '</span><span><b>' + (d.overseas_count || 0) + '</b>/' + caps.os + ' ✈</span></div>' +
            '<button class="bw-bid bw-disp' + (leading ? ' lead' : '') + '" data-act="bid"' + (canBid ? '' : ' disabled') + '>' +
              (leading ? 'LEADING AT ' + cr(cur, { forceCr: true }).toUpperCase() : (passed ? 'PASSED' : 'BID ' + cr(inc, { forceCr: true }).toUpperCase())) + '</button>' +
            '<div class="bw-row2"><button data-act="pass"' + ((passBtn && passBtn.disabled) || paused ? ' disabled' : '') + '>' + (passed ? '✓ Passed' : '✋ Pass') + '</button>' +
              '<button data-act="squad">👥 My squad</button></div>' +
          '</div>' +
        '</div>';
      /* bids strip */
      var log = (typeof bidLog !== 'undefined' ? bidLog : []).slice(0, 7);
      $('bwBids').innerHTML = '<span class="lb">BIDS</span>' + log.map(function (b) {
        var cc = colors(b.team);
        return '<span class="bw-bidchip"><i style="background:' + cc.p + (lum(cc.p) > .62 ? ';color:#14203f' : '') + '">' + esc(b.team) + '</i>' + cr(b.amount, { forceCr: true }) + '</span>';
      }).join('') + (bidLog && bidLog.length > 7 ? '<span class="more">+' + (bidLog.length - 7) + ' more</span>' : '') +
        '<button class="up" data-act="sets">Up next ›</button>';
    }

    /* squad panel */
    var spent = squad.reduce(function (a, s) { return a + (Number(s.price) || 0); }, 0);
    var groups = GROUPS.map(function (g) {
      var members = squad.filter(function (s) { return roleKey(s.role) === g.k; });
      var left = Math.max(0, g.target - members.length);
      return '<div class="bw-grp' + (state.open[g.k] ? ' open' : '') + '"><button data-act="grp" data-k="' + g.k + '">' + esc(g.label) + ' ' + members.length + '/' + g.target +
        '<span class="need' + (left ? '' : ' ok') + '">' + (left ? left + ' TO BUY' : 'DONE') + '</span></button>' +
        '<ul>' + (members.length ? members.map(function (s) { return '<li><span>' + esc(s.name) + (s.is_overseas ? ' ✈' : '') + '</span><em>' + cr(s.price || 0) + '</em></li>'; }).join('') : '<li><span style="color:#93a4cf">Nobody yet</span></li>') + '</ul></div>';
    }).join('');
    $('bwSquad').innerHTML =
      '<div class="bw-card-head"><h3 class="bw-disp">Your squad · <span>' + esc(teamName(me)).toUpperCase() + '</span></h3><button class="bw-btn dark" data-act="table">Full table</button></div>' +
      '<div class="bw-stats">' +
        '<div class="bw-stat"><div class="l">SPENT</div><div class="v bw-disp">' + cr(spent) + '</div></div>' +
        '<div class="bw-stat"><div class="l">PLAYERS</div><div class="v bw-disp">' + (d.total_players || 0) + '/' + caps.max + '</div></div>' +
        '<div class="bw-stat"><div class="l">OVERSEAS</div><div class="v bw-disp">' + (d.overseas_count || 0) + '/' + caps.os + '</div></div>' +
        '<div class="bw-stat"><div class="l">PURSE LEFT</div><div class="v bw-disp">' + cr(budget, { forceCr: true }) + '</div></div>' +
      '</div>' +
      '<div class="bw-subline">Purse <b>' + cr(budget, { forceCr: true }) + '</b> · ' + (d.total_players || 0) + '/' + caps.max + ' players · ✈ ' + (d.overseas_count || 0) + '/' + caps.os + '</div>' +
      groups;

    /* side list */
    var seg = [['top', 'Top buys'], ['act', 'Activity'], ['uns', 'Unsold']];
    $('bwSeg').innerHTML = seg.map(function (s) { return '<button data-act="seg" data-k="' + s[0] + '" class="' + (state.side === s[0] ? 'on' : '') + '">' + s[1] + '</button>'; }).join('');
    var rows, empty;
    function li(team, name, price) {
      var cc = colors(team);
      return '<div class="bw-li"><span class="tm" style="background:' + cc.p + (lum(cc.p) > .62 ? ';color:#14203f' : '') + '">' + esc(team) + '</span><span class="nm">' + esc(name) + '</span><span class="pr">' + price + '</span></div>';
    }
    if (state.side === 'top') {
      rows = info.top_buys.map(function (b) { return li(b.team, b.name, cr(b.price, { forceCr: true })); });
      empty = 'No sales yet. The biggest buys show up here.';
    } else if (state.side === 'act') {
      rows = info.activity.map(function (a) {
        return a.status === 'sold' ? li(a.team, a.name, cr(a.price, { forceCr: true })) :
          '<div class="bw-li"><span class="tm" style="background:#334b86">—</span><span class="nm">' + esc(a.name) + '</span><span class="pr" style="color:#93a4cf">unsold</span></div>';
      });
      empty = 'Sales and unsold calls appear here.';
    } else {
      rows = info.unsold.map(function (u) { return '<div class="bw-li"><span class="tm" style="background:#334b86">—</span><span class="nm">' + esc(u.name) + '</span><span class="pr" style="color:#93a4cf">' + cr(u.base_price) + '</span></div>'; });
      empty = 'Nobody unsold so far.';
    }
    $('bwList').innerHTML = rows.length ? rows.join('') : '<div class="bw-empty">' + empty + '</div>';

    /* chat / solo note */
    var dock = $('chatDock');
    var slot = $('bwChatSlot');
    if (dock && slot && dock.parentElement !== slot) slot.appendChild(dock);
    $('bwSoloNote').style.display = mp ? 'none' : '';
  }

  /* ── events ── */
  root.addEventListener('click', function (e) {
    var tc = e.target.closest('.bw-team[data-team]');
    if (tc && typeof window.bwOpenTeam === 'function') { window.bwOpenTeam(tc.getAttribute('data-team')); return; }
    var el = e.target.closest('[data-act]');
    if (!el) return;
    var a = el.getAttribute('data-act');
    var p = (typeof currentPlayer !== 'undefined') ? currentPlayer : null;
    if (a === 'bid') { if (typeof userBid === 'function') userBid(); }
    else if (a === 'report') { if (window.bwShowReport) window.bwShowReport(); }
    else if (a === 'bring') { if (typeof bringNextPlayer === 'function') bringNextPlayer(); }
    else if (a === 'pass') { if (typeof userPass === 'function') userPass(); }
    else if (a === 'squad') { var s = $('bwSquad'); if (s) s.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    else if (a === 'table') openTeams('overview');
    else if (a === 'sets') { if (typeof showSetsView === 'function') showSetsView(); }
    else if (a === 'coach-x') state.coachOff = p ? p.name : null;
    else if (a === 'grp') { var k = el.getAttribute('data-k'); state.open[k] = !state.open[k]; }
    else if (a === 'seg') state.side = el.getAttribute('data-k');
    else if (a === 'tab-auction') { closeTeams(); root.scrollTo({ top: 0, behavior: 'smooth' }); }
    else if (a === 'tab-teams') openTeams('overview');
    else if (a === 'tab-sets') { if (typeof showSetsView === 'function') showSetsView(); }
    else if (a === 'tab-trades') { if (typeof openTradeCenter === 'function') openTradeCenter(); }
    else if (a === 'rules') { var rm = $('rulesModal'); if (rm) rm.style.display = 'flex'; }
    else if (a === 'menu') state.menu = !state.menu;
    else if (a === 'm-sound') { if (typeof toggleAuctionSound === 'function') toggleAuctionSound(); state.menu = false; }
    else if (a === 'm-xi') { if (typeof openXI === 'function') openXI(); state.menu = false; }
    else if (a === 'm-log') { if (typeof showLiveLog === 'function') showLiveLog(); state.menu = false; }
    else if (a === 'm-purses') { openTeams('squads'); state.menu = false; }
    else if (a === 'pause') { if (typeof toggleMpPause === 'function') toggleMpPause(); }
    else if (a === 'hammer') { fetch('/api/finalize', { method: 'POST' }).catch(function () {}); }
    else if (a === 'room') { if (typeof copyRoomId === 'function') copyRoomId(); }
    lastSig = ''; render();
  });
  document.addEventListener('click', function (e) {
    if (state.menu && !e.target.closest('.bw-menu-wrap')) { state.menu = false; lastSig = ''; render(); }
  });

  function openTeams(tab) {
    document.body.classList.add('bw-teams-open');
    var tabs = document.querySelectorAll('.rpanel-tab');
    var idx = tab === 'squads' ? 2 : (tab === 'history' ? 0 : 1);
    if (tabs[idx] && typeof switchTab === 'function') switchTab(tab, tabs[idx]);
  }
  function closeTeams() { document.body.classList.remove('bw-teams-open'); }
  var closeBtn = $('bwTeamsClose');
  if (closeBtn) closeBtn.addEventListener('click', closeTeams);

  /* the SOLD / UNSOLD overlay must cover the whole screen, not the hidden old stage */
  var ov = $('resultOverlay');
  if (ov && ov.parentElement !== document.body) document.body.appendChild(ov);

  /* ── loop ── */
  setInterval(function () {
    if (!$('auctionUI') || !$('auctionUI').classList.contains('visible')) { document.body.classList.remove('bw-on'); return; }
    fetchInfo(false);
    render();
  }, 250);
})();
