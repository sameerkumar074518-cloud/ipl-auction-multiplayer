/* Phone-only game screen. Adds a few controls and body classes; auction rules and the desktop UI are untouched. */
(function () {
  'use strict';
  var bw = document.getElementById('bw');
  if (!bw) return;
  var phone = window.matchMedia('(max-width: 760px) and (pointer: coarse)');
  var body = document.body;
  var $ = function (id) { return document.getElementById(id); };

  function button(id, label) {
    var b = document.createElement('button');
    b.type = 'button'; b.id = id; b.textContent = label;
    return b;
  }
  var room = button('mgRoom', 'Room');
  room.className = 'bw-btn dark mg-only';
  bw.querySelector('.bw-top').prepend(room);

  var squad = button('mgSquad', 'Squad');
  squad.className = 'bw-tab mg-only';
  var tabs = bw.querySelector('.bw-tabs');
  tabs.insertBefore(squad, tabs.children[2]);

  var chatTab = button('mgChat', '💬 Chat');
  chatTab.className = 'bw-tab mg-only';
  tabs.appendChild(chatTab);

  var rules = button('mgRules', '📜 Rules');
  rules.className = 'mg-only';
  rules.setAttribute('data-act', 'rules');
  $('bwMenu').appendChild(rules);

  var react = button('mgReact', '😊');
  react.className = 'mg-only';
  react.setAttribute('aria-label', 'Reactions');
  var form = $('chatForm');
  if (form) form.prepend(react);

  function close() { body.classList.remove('mg-squad', 'mg-chat', 'mg-roomopen', 'mg-react'); }

  document.addEventListener('click', function (e) {
    if (!body.classList.contains('mg')) return;
    var t = e.target;
    var toggle = t.closest('#mgRoom') ? 'mg-roomopen'
      : t.closest('#mgSquad') ? 'mg-squad'
      : t.closest('#mgChat') ? 'mg-chat'
      : t.closest('#mgReact') ? 'mg-react' : null;
    if (toggle) {
      var on = !body.classList.contains(toggle);
      close();
      body.classList.remove('bw-teams-open');
      body.classList.toggle(toggle, on);
      if (toggle === 'mg-chat' && on) setTimeout(scrollChat, 60);
    } else if (t.closest('[data-act="tab-auction"]')) {
      close();
    } else if (!t.closest('#mp-room-bar, #bwSquad, #bwSeg, #bwList, #bwChatSlot, #bwMobileBidBar, #reactBar')) {
      close();
    }
    if (t.closest('#mgRules')) $('bwMenu').classList.remove('open');
  }, true);

  /* While typing, tapping Bid / Pass / Send must not close the keyboard. */
  document.addEventListener('mousedown', function (e) {
    if (body.classList.contains('mg-kb') && e.target.closest('#bwMobileBidBar, #chatSend, #mgReact, #reactBar')) e.preventDefault();
  });
  function scrollChat() {
    var list = $('chatList');
    if (list) list.scrollTop = list.scrollHeight;
  }
  document.addEventListener('focusin', function (e) {
    if (e.target.id !== 'chatInput' || !body.classList.contains('mg')) return;
    close();
    body.classList.add('mg-kb');
    setTimeout(scrollChat, 300);
  });
  document.addEventListener('focusout', function (e) {
    if (e.target.id === 'chatInput') body.classList.remove('mg-kb');
  });

  /* The visible height shrinks when the keyboard opens (iOS does not shrink dvh). */
  function fit() {
    var h = window.visualViewport ? window.visualViewport.height : window.innerHeight;
    document.documentElement.style.setProperty('--mg-h', Math.round(h) + 'px');
  }
  if (window.visualViewport) window.visualViewport.addEventListener('resize', fit);
  window.addEventListener('resize', fit);

  function sync() {
    var on = phone.matches && body.classList.contains('bw-on');
    if (on !== body.classList.contains('mg')) {
      body.classList.toggle('mg', on);
      if (on) { fit(); setTimeout(scrollChat, 100); }
      else { close(); body.classList.remove('mg-kb'); }
    }
    if (!on) return;
    var mp = !!(window.mpState && window.mpState.active);
    body.classList.toggle('mg-solo', !mp);
    body.classList.toggle('mg-lot', !!($('bwMobileBidBar') && $('bwMobileBidBar').classList.contains('show')));
    room.style.display = mp ? '' : 'none';
    if (mp) {
      var seats = window.mpState.seatInfo || {};
      var online = Object.keys(seats).filter(function (t) { return seats[t].connected; }).length;
      var conn = $('mp-conn') ? Array.from($('mp-conn').textContent.trim())[0] : '';
      var label = (conn || '') + ' ' + (window.mpState.roomId || 'Room') + ' · ' + online + ' ▾';
      if (room.textContent !== label) room.textContent = label;
    }
  }
  setInterval(sync, 250);
})();
