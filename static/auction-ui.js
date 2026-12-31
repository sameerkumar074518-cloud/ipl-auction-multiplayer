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

  /* ── static skeleton pieces & visual cues ── */
  var state = { side: 'top', coachOff: null, open: {}, menu: false };
  var photoStatus = {};
  var wikiResolved = {};  /* playerName -> url or '' */
  var prevBid = { player: null, bidder: null, amount: 0 };
  var flashUntil = {};
  var outbidUntil = 0;
  var aiThinkUntil = 0;

  window.bwSetAiThinking = function (on, ms) {
    aiThinkUntil = on ? (Date.now() + (ms || 2000)) : 0;
    lastSig = '';
    render();
  };
  window._bwPhotoLoad = function (url) {
    if (photoStatus[url] !== 'ok') { photoStatus[url] = 'ok'; lastSig = ''; render(); }
  };
  window._bwPhotoErr = function (url, name) {
    if (photoStatus[url] !== 'err') {
      photoStatus[url] = 'err';
      if (name && !Object.prototype.hasOwnProperty.call(wikiResolved, name) && typeof fetchWikiPlayerPhoto === 'function') {
        var curP = (typeof currentPlayer !== 'undefined' && currentPlayer && currentPlayer.name === name) ? currentPlayer : { name: name };
        fetchWikiPlayerPhoto(curP, function (thumb) {
          wikiResolved[name] = thumb || '';
          lastSig = '';
          render();
        });
      }
      lastSig = '';
      render();
    }
  };

  /* ── pinned mobile bid bar ── */
  var mobileBar = document.createElement('div');
  mobileBar.id = 'bwMobileBidBar';
  root.appendChild(mobileBar);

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
    var stateKeys = Object.keys(teamsState || {});
    var list = stateKeys.length ? stateKeys : ((typeof TEAM_LIST !== 'undefined') ? TEAM_LIST : []);
    var me = myTeam();
    var now = Date.now();
    var html = list.map(function (t) {
      var d = (teamsState && teamsState[t]) || {};
      var c = colors(t), dark = lum(c.p) > 0.62;
      var o = ownerOf(t);
      var flashing = flashUntil[t] && now < flashUntil[t];
      return '<div class="bw-team' + (t === bid ? ' lead' : '') + (t === me ? ' me' : '') + (dark ? ' dark-text' : '') + (flashing ? ' just-bid' : '') +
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
    var roleSingle = g ? g.label.toLowerCase().replace(/s$/, '') : 'squad';
    var scarcityHint = (needs && lot.set_left <= 2) ? ' (only ' + lot.set_left + ' left in this set!)' : '';
    if (bid === myTeam()) return 'You are leading at ' + cr(cur) + '. His range tops out around ' + cr(hi) + ' – hold your nerve.';
    if (next > budget) return 'Out of reach: the next bid (' + cr(next) + ') is more than your purse.';
    if (next > budget * 0.45 && squad.length < 10) return '<b>Purse watch:</b> ' + cr(next) + ' takes a huge chunk of your remaining ' + cr(budget) + '.';
    if (cur < lo) return '<b>Steal!</b> Still under his ' + range + ' range' + (needs ? ' and he walks into your XI' + scarcityHint + '.' : '.');
    if (cur <= hi) return 'Fair zone: ' + cr(cur) + ' sits inside ' + range + '.' + (needs ? ' Fills a ' + roleSingle + ' slot you still need' + scarcityHint + '.' : ' You already have ' + have + ' ' + roleSingle + (have === 1 ? '' : 's') + '.');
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
    var now = Date.now();
    var mp = inRoom();

    /* detect new bid / outbid */
    if (p && prevBid.player === p.name) {
      if (bid && (bid !== prevBid.bidder || cur > prevBid.amount)) {
        flashUntil[bid] = now + 700;
        aiThinkUntil = 0;
        if (prevBid.bidder === me && bid !== me) {
          outbidUntil = now + 750;
          if (!mp && typeof Haptics !== 'undefined' && Haptics.outbid) Haptics.outbid();
        }
      }
    } else {
      outbidUntil = 0;
      if (!p) aiThinkUntil = 0;
    }
    prevBid = { player: p ? p.name : null, bidder: bid, amount: cur };

    var isOutbid = now < outbidUntil;
    var isAiThinking = !!(window._bwBringingPlayer || (now < aiThinkUntil && p && !paused));
    var flashingTeams = Object.keys(flashUntil).filter(function (t) { return now < flashUntil[t]; }).join(',');
    var themeAttr = document.documentElement.getAttribute('data-theme') || 'dark';
    var textSizeAttr = document.documentElement.getAttribute('data-text-size') || 'normal';

    var d = (teamsState && teamsState[me]) || {};
    var squad = d.squad || [];
    var budget = d.budget || 0;
    var caps = maxSquad();
    var bidBtn = $('bidBtn'), passBtn = $('passBtn');
    var paused = !!(window.mpState && window.mpState.paused);
    var tv = (typeof timerValue !== 'undefined') ? timerValue : 0;
    var logSig = (typeof bidLog !== 'undefined' ? bidLog : []).slice(0, 8).map(function (b) { return b.team + b.amount; }).join(',');
    var seat = JSON.stringify((window.mpState && window.mpState.seatInfo) || {});
    var isIntlCur = !!(p && (p.format === 'odi' || p.format === 'test' || p.format === 't20i'));
    var photoUrl = '';
    if (p) {
      if (p.photo_url) photoUrl = p.photo_url;
      else if (wikiResolved[p.name]) photoUrl = wikiResolved[p.name];
      else if (isIntlCur) {
        if (!Object.prototype.hasOwnProperty.call(wikiResolved, p.name) && typeof fetchWikiPlayerPhoto === 'function') {
          wikiResolved[p.name] = '';
          fetchWikiPlayerPhoto(p, function (thumb) {
            wikiResolved[p.name] = thumb || '';
            lastSig = '';
            render();
          });
        }
      } else if (typeof getPlayerPhotoURL === 'function') {
        photoUrl = getPlayerPhotoURL(p.name);
      }
    }
    var pStat = photoUrl ? (photoStatus[photoUrl] || 'loading') : 'none';
    var isTarget = !!(p && typeof isWatched === 'function' && isWatched(p.name));
    var sig = [p && p.name, cur, bid, tv, paused, bidBtn && bidBtn.disabled, passBtn && passBtn.disabled, passBtn && passBtn.textContent,
      JSON.stringify(teamsState), logSig, seat, JSON.stringify(info.lot), state.side, state.coachOff, JSON.stringify(state.open),
      info.top_buys.length, info.activity.length, info.unsold.length, me, window.mpState && window.mpState.isHost, state.menu,
      isOutbid, isAiThinking, flashingTeams, pStat, !!window._bwBringingPlayer, themeAttr, textSizeAttr, isTarget].join('|');
    if (sig === lastSig) return;
    lastSig = sig;

    /* top bar */
    var curMode = (mp && window.mpState.mode) || (typeof soloMode !== 'undefined' && soloMode) || 'legacy';
    var brandMap = { intl_odi: 'ODI', intl_test: 'TEST', intl_t20i: 'T20I', legends: 'LEGENDS' };
    var logoEl = root.querySelector('.bw-logo');
    if (logoEl) logoEl.innerHTML = esc(brandMap[curMode] || 'IPL') + ' <span>AUCTION</span>';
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
    var mTheme = root.querySelector('[data-act="m-theme"]');
    if (mTheme) mTheme.innerHTML = themeAttr === 'light' ? '&#127769; Dark mode' : '&#9728;&#65039; Light mode';
    var mText = root.querySelector('[data-act="m-text"]');
    if (mText) mText.innerHTML = 'Aa Bigger text: <b>' + (textSizeAttr === 'large' ? 'ON' : 'OFF') + '</b>';

    /* set strip */
    var lot = (info.lot && (!p || !info.lot.player || info.lot.player === p.name)) ? info.lot : null;
    var lotLoading = !!(p && !lot);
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
    } else if (lotLoading) {
      $('bwSetLot').innerHTML = '<span class="bw-skel" style="width:140px;height:14px"></span>';
      $('bwStill').innerHTML = '<span class="bw-skel" style="width:180px;height:24px;border-radius:999px"></span>';
    } else {
      $('bwSetLot').textContent = '';
      $('bwStill').innerHTML = '';
    }

    renderTeams(bid);

    /* dynamic leading-team spotlight aura */
    var leadCol = (bid && colors(bid).p) || '#f59e0b';
    var mHex = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(leadCol);
    var leadAura = mHex
      ? ('rgba(' + parseInt(mHex[1], 16) + ',' + parseInt(mHex[2], 16) + ',' + parseInt(mHex[3], 16) + ',0.22)')
      : 'rgba(245,158,11,0.18)';
    root.style.setProperty('--bw-lead-aura', leadAura);
    root.style.setProperty('--bw-lead-color', leadCol);

    /* lot + bid card */
    if (!p) {
      mobileBar.className = '';
      mobileBar.innerHTML = '';
      if (window._bwBringingPlayer) {
        $('bwStageBody').innerHTML =
          '<div class="bw-skel-stage">' +
            '<div><span class="bw-skel bw-skel-line" style="width:120px"></span>' +
            '<span class="bw-skel" style="height:64px;width:75%;margin:8px 0 16px"></span>' +
            '<div style="display:flex;gap:8px;margin-bottom:16px"><span class="bw-skel" style="width:90px;height:30px;border-radius:999px"></span><span class="bw-skel" style="width:80px;height:30px;border-radius:999px"></span><span class="bw-skel" style="width:100px;height:30px;border-radius:999px"></span></div>' +
            '<div class="bw-tiles"><div class="bw-tile"><span class="bw-skel" style="height:26px"></span></div><div class="bw-tile"><span class="bw-skel" style="height:26px"></span></div><div class="bw-tile"><span class="bw-skel" style="height:26px"></span></div></div>' +
            '<div class="bw-ai-think" style="margin-top:16px"><i></i><i></i><i></i><span>AI is thinking…</span></div></div>' +
            '<div class="bw-bidcard"><span class="bw-skel" style="width:90px;height:12px"></span><span class="bw-skel" style="height:60px;margin:14px 0"></span><span class="bw-skel" style="height:54px;border-radius:14px"></span></div>' +
          '</div>';
      } else {
        var canBring = (!mp || window.mpState.isHost) && !window.bwAuctionDone;
        var lr = window._bwLast, lrTxt = '';
        if (lr && lr.player_name) lrTxt = (lr.result_status === 'sold' && lr.winner) ? esc(lr.player_name) + ' SOLD to ' + esc(lr.winner) + ' for ' + cr(lr.price) : esc(lr.player_name) + ' went UNSOLD';
        $('bwStageBody').innerHTML = '<div class="bw-wait">' + (lrTxt ? '<div class="s" style="color:#f59e0b;font-weight:700;margin-bottom:8px">' + lrTxt + '</div>' : '') + '<div class="t bw-disp">' + (window.bwAuctionDone ? 'Auction complete' : canBring ? 'Ready for the next player' : 'Next player coming up') + '</div><div class="s">' +
          (window.bwAuctionDone ? 'All players are done. See how every team did.' : canBring ? 'If nothing appears in a few seconds, press the button.' : 'Waiting for the host to continue\u2026') + '</div>' +
          (window.bwAuctionDone ? '<button class="bw-bid bw-disp" style="max-width:360px;margin-top:22px" data-act="report">VIEW FINAL REPORT</button>' : '') +
          (canBring ? '<button class="bw-bid bw-disp" style="max-width:360px;margin-top:22px" data-act="bring">BRING NEXT PLAYER</button>' : '') + '</div>';
      }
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

      var skelVal = '<span class="bw-skel" style="width:76%;height:24px"></span>';
      var t1 = (lot && lot.prev_price) ? [esc(cr(lot.prev_price)), 'with ' + esc(lot.prev_team)] : [esc(cr(p.base_price)), 'base price'];
      var t2 = lotLoading ? [skelVal, 'real market'] : ((lot && lot.real_price) ? [esc(cr(lot.real_price)), 'real market'] : [esc(cr(lot.fair_price)), 'model value']);
      var t3 = lotLoading ? [skelVal, 'expected price'] : [esc(cr(lot.expected_low).replace(' Cr', '') + '–' + cr(lot.expected_high).replace('₹', '')), 'expected price'];
      var tiles = [t1, t2, t3].map(function (t) { return '<div class="bw-tile"><div class="v bw-disp">' + t[0] + '</div><div class="l">' + t[1] + '</div></div>'; }).join('');

      var coach = (state.coachOff === p.name) ? null : coachText(p, cur, bid, lot, squad, budget);
      var call;
      if (paused) call = '⏸ Auction paused';
      else if (!bid) call = '🔨 Opening at ' + cr(cur) + '. Who will start?';
      else if (tv <= 1 && tv > 0) call = '🔨 Going twice… ' + cr(cur) + ' with ' + esc(teamName(bid));
      else if (tv <= 3 && tv > 0) call = '🔨 Going once… ' + cr(cur) + ' with ' + esc(teamName(bid));
      else call = '🔨 ' + cr(cur) + ' with ' + esc(teamName(bid)) + '. ' + cr(inc) + ', anyone?';

      var avatarUrl = (typeof getPlayerAvatarSVG === 'function') ? getPlayerAvatarSVG(p.name, p.country, p.role) : '';
      var photoHtml = avatarUrl ? '<img class="bw-photo bw-avatar" src="' + avatarUrl + '" alt="' + esc(p.name) + '">' : '';
      var showWm = !avatarUrl;
      if (photoUrl && pStat !== 'err') {
        if (pStat === 'ok') {
          showWm = false;
          photoHtml = '<img class="bw-photo" src="' + esc(photoUrl) + '" alt="' + esc(p.name) + '">';
        } else {
          photoHtml += '<img class="bw-photo" src="' + esc(photoUrl) + '" alt="' + esc(p.name) + '"' +
            ' style="display:none"' +
            ' onload="window._bwPhotoLoad&&window._bwPhotoLoad(this.src)" onerror="window._bwPhotoErr&&window._bwPhotoErr(this.src, \'' + esc(p.name).replace(/'/g, "\\'") + '\')">';
        }
      }

      var isIntlP = (p.format === 'odi' || p.format === 'test' || p.format === 't20i');
      var myCountry = teamName(me);
      var pIsOs = isIntlP ? (!!p.country && !!myCountry && p.country.toLowerCase() !== myCountry.toLowerCase()) : !!p.is_overseas;
      var st = p.stats || {};
      var fmtChips = '';
      if (isIntlP) {
        if (st.matches) fmtChips += chip(st.matches + ' ' + p.format.toUpperCase() + 's');
        if (st.runs) fmtChips += chip(st.runs + ' Runs' + (st.bat_avg ? ' @ ' + st.bat_avg : ''));
        if (st.strike_rate) fmtChips += chip('SR ' + st.strike_rate);
        if (st.wickets) fmtChips += chip(st.wickets + ' Wkts' + (st.bowl_avg ? ' @ ' + st.bowl_avg : ''));
        if (st.rating) fmtChips += chip('★ Rating ' + st.rating);
      }

      $('bwStageBody').innerHTML =
        '<div class="bw-stage-top">' +
          '<div class="bw-lot">' + (showWm ? '<div class="bw-wm bw-disp">' + esc(initials) + '</div>' : '') + photoHtml +
            '<div class="bw-lot-head"><span class="bw-lotno">Lot ' + (lot ? lot.lot_no : '…') + '</span><span class="bw-lotset">' + esc(label) + '</span>' +
              (isTarget ? '<span class="bw-target-badge">★ TARGET ON BLOCK</span>' : '') +
              '<button class="bw-watch-btn' + (isTarget ? ' on' : '') + '" data-act="watch" title="Star player in your watchlist">' + (isTarget ? '★ Watching' : '☆ Watch') + '</button>' +
            '</div>' +
            '<div class="bw-name bw-disp">' + esc(p.name) + '</div>' +
            '<div class="bw-chips">' +
              chip(ROLE_ICON[rk] + ' ' + esc(p.role)) +
              chip((pIsOs ? '✈ ' : '') + esc(ccode)) +
              (isIntlP ? '' : chip(p.is_capped ? 'Capped' : 'Uncapped')) +
              chip('Base ' + cr(p.base_price)) +
              (p.age ? chip('Age ' + esc(p.age)) : '') +
              fmtChips +
            '</div>' +
            '<div class="bw-tiles">' + tiles + '</div>' +
            (coach ? '<div class="bw-coach"><div class="t">⚡ COACH</div>' + coach + '<button class="x" data-act="coach-x" aria-label="Dismiss">✕</button></div>' : '') +
            '<div class="bw-call">' + call + '</div>' +
          '</div>' +
          '<div class="bw-bidcard' + (isOutbid ? ' outbid' : '') + '">' +
            '<div class="bw-ring' + (tv > 0 && tv <= 3 ? ' low' : '') + '"><svg viewBox="0 0 64 64"><circle class="bg" cx="32" cy="32" r="26" fill="none" stroke-width="5"/>' +
              '<circle class="fg" cx="32" cy="32" r="26" fill="none" stroke-width="5" stroke-linecap="round" stroke-dasharray="' + C.toFixed(1) + '" stroke-dashoffset="' + (C * (1 - frac)).toFixed(1) + '"/></svg>' +
              '<div class="n bw-disp">' + (paused ? '⏸' : Math.max(0, tv)) + '</div></div>' +
            '<div class="bw-bc-l">CURRENT BID' + (isOutbid ? '<span class="bw-outbid-tag">OUTBID!</span>' : '') + '</div>' +
            '<div class="bw-bc-price bw-disp">' + cr(cur, { forceCr: true }).replace('₹', '₹').replace(' Cr', '<small>Cr</small>') + '</div>' +
            '<div class="bw-bc-team">' + (bid
              ? '<span class="badge" style="background:' + bd.p + (lum(bd.p) > .62 ? ';color:#14203f' : '') + '">' + esc(bid) + '</span><span>' + esc(teamName(bid)) + ' · ' + (bo ? bo.txt.replace('🤖 ', '') : '') + '</span>'
              : '<span style="color:#93a4cf">No bids yet</span>') + '</div>' +
            (isAiThinking ? '<div class="bw-ai-think"><i></i><i></i><i></i><span>AI is thinking…</span></div>' : '') +
            '<div class="bw-purse"><span>Your purse <b>' + cr(budget, { forceCr: true }) + '</b></span><span><b>' + (d.total_players || 0) + '</b>/' + caps.max + '</span><span><b>' + (d.overseas_count || 0) + '</b>/' + caps.os + ' ✈</span></div>' +
            '<button class="bw-bid bw-disp' + (leading ? ' lead' : '') + '" data-act="bid"' + (canBid ? '' : ' disabled') + '>' +
              (leading ? 'LEADING AT ' + cr(cur, { forceCr: true }).toUpperCase() : (passed ? 'PASSED' : 'BID ' + cr(inc, { forceCr: true }).toUpperCase() + '<kbd class="bw-kbd">B</kbd>')) + '</button>' +
            '<div class="bw-row2"><button data-act="pass"' + ((passBtn && passBtn.disabled) || paused ? ' disabled' : '') + '>' + (passed ? '✓ Passed' : '✋ Pass<kbd class="bw-kbd">P</kbd>') + '</button>' +
              '<button data-act="squad">👥 My squad</button></div>' +
          '</div>' +
        '</div>';

      /* pinned mobile bid bar with role-gap dots */
      var rCounts = { wk: 0, bat: 0, ar: 0, bowl: 0 };
      squad.forEach(function (s) { rCounts[roleKey(s.role)]++; });
      var roleDots =
        '<span class="mb-dot' + (rCounts.wk >= 2 ? ' ok' : '') + '">WK ' + rCounts.wk + '/2</span>' +
        '<span class="mb-dot' + (rCounts.bat >= 5 ? ' ok' : '') + '">BAT ' + rCounts.bat + '/5</span>' +
        '<span class="mb-dot' + (rCounts.ar >= 3 ? ' ok' : '') + '">AR ' + rCounts.ar + '/3</span>' +
        '<span class="mb-dot' + (rCounts.bowl >= 5 ? ' ok' : '') + '">BWL ' + rCounts.bowl + '/5</span>';
      mobileBar.className = 'show' + (isOutbid ? ' outbid' : '');
      mobileBar.innerHTML =
        '<div class="mb-toprow"><span class="mb-purse">Purse <b>' + esc(cr(budget, { forceCr: true })) + '</b></span><span class="mb-dots">' + roleDots + '</span></div>' +
        '<div class="mb-mainrow">' +
          '<div class="mb-info"><div class="mb-price bw-disp">' + esc(cr(cur, { forceCr: true })) + '</div>' +
          '<div class="mb-meta">' + esc(p.name.split(' ').slice(-1)[0]) + ' · ' + (bid ? esc(bid) : 'Base') + ' · ⏱ ' + (paused ? '⏸' : Math.max(0, tv) + 's') + '</div></div>' +
          '<button class="mb-bid bw-disp' + (leading ? ' lead' : '') + '" data-act="bid"' + (canBid ? '' : ' disabled') + '>' +
            (leading ? 'LEADING' : (passed ? 'PASSED' : 'BID ' + cr(inc, { forceCr: true }).toUpperCase())) + '</button>' +
          '<button class="mb-pass" data-act="pass"' + ((passBtn && passBtn.disabled) || paused ? ' disabled' : '') + '>' + (passed ? '✓' : 'Pass') + '</button>' +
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
    else if (a === 'watch') { if (p && typeof toggleWatchlist === 'function') toggleWatchlist(p.name); }
    else if (a === 'coach-x') state.coachOff = p ? p.name : null;
    else if (a === 'grp') { var k = el.getAttribute('data-k'); state.open[k] = !state.open[k]; }
    else if (a === 'seg') state.side = el.getAttribute('data-k');
    else if (a === 'tab-auction') { closeTeams(); root.scrollTo({ top: 0, behavior: 'smooth' }); }
    else if (a === 'tab-teams') openTeams('overview');
    else if (a === 'tab-sets') { if (typeof showSetsView === 'function') showSetsView(); }
    else if (a === 'tab-trades') { if (typeof openTradeCenter === 'function') openTradeCenter(); }
    else if (a === 'rules') { if (typeof openRulesModal === 'function') openRulesModal(); else { var rm = $('rulesModal'); if (rm) rm.style.display = 'flex'; } }
    else if (a === 'menu') state.menu = !state.menu;
    else if (a === 'm-sound') { if (typeof toggleAuctionSound === 'function') toggleAuctionSound(); state.menu = false; }
    else if (a === 'm-theme') { if (typeof toggleTheme === 'function') toggleTheme(); state.menu = false; }
    else if (a === 'm-text') { if (typeof toggleTextSize === 'function') toggleTextSize(); state.menu = false; }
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

  /* ── desktop keyboard shortcuts (B to bid, P to pass) ── */
  document.addEventListener('keydown', function (e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    var tag = (e.target && e.target.tagName) || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || (e.target && e.target.isContentEditable)) return;
    if (!$('auctionUI') || !$('auctionUI').classList.contains('visible')) return;
    if (document.querySelector('#bwTrades.show, #bwTeamView.show, #bwReport.show')) return;
    var p = (typeof currentPlayer !== 'undefined') ? currentPlayer : null;
    if (!p) return;
    var paused = !!(window.mpState && window.mpState.paused);
    if (paused) return;
    var k = e.key && e.key.toLowerCase();
    if (k === 'b') {
      var bidBtn = $('bidBtn');
      if (bidBtn && !bidBtn.disabled && typeof userBid === 'function') {
        e.preventDefault();
        userBid();
      }
    } else if (k === 'p') {
      var passBtn = $('passBtn');
      if (passBtn && !passBtn.disabled && typeof userPass === 'function') {
        e.preventDefault();
        userPass();
      }
    }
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
