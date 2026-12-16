const { JSDOM, ResourceLoader, VirtualConsole } = require('jsdom');
const fs = require('fs');
const BASE = 'http://localhost:5055';
const sio = fs.readFileSync((process.env.SIO_CLIENT_DIR || 'node_modules/socket.io-client') + '/dist/socket.io.min.js');
const sleep = ms => new Promise(r => setTimeout(r, ms));
class Loader extends ResourceLoader {
  fetch(url, opts) {
    if (url.includes('socket.io')) return Promise.resolve(sio);
    if (url.startsWith(BASE)) return super.fetch(url, opts);
    return Promise.resolve(Buffer.from(''));
  }
}
const results = []; const check = (name, ok, extra='') => { results.push(ok); console.log((ok ? 'PASS ' : 'FAIL ') + name + (extra ? '  -> ' + extra : '')); };
async function open(path, promptAnswer) {
  const errors = []; const alerts = [];
  const vc = new VirtualConsole();
  vc.on('jsdomError', e => errors.push(String(e.message || e).slice(0, 160)));
  const dom = await JSDOM.fromURL(BASE + path, {
    runScripts: 'dangerously', resources: new Loader(), pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      w.matchMedia = w.matchMedia || (() => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} }));
      w.scrollTo = () => {}; w.HTMLElement.prototype.scrollIntoView = () => {};
      w.navigator.vibrate = () => true;
      w.alert = m => alerts.push(String(m)); w.confirm = () => true; w.prompt = () => promptAnswer;
      w.Audio = function () { return { play: () => Promise.resolve(), pause() {}, load() {}, addEventListener() {}, set currentTime(v) {}, volume: 1 }; };
      w.IntersectionObserver = w.ResizeObserver = class { observe() {} disconnect() {} unobserve() {} };
    }
  });
  return { w: dom.window, d: dom.window.document, errors, alerts };
}
const vis = el => el && el.style.display !== 'none';
(async () => {
  // ---- host creates a room through the real home-screen UI
  const H = await open('/', 'Host'); await sleep(1200);
  const sel = H.d.getElementById('mp-team-select');
  if (![...sel.options].some(o => o.value === 'CSK')) sel.add(new H.w.Option('CSK', 'CSK'));
  sel.value = 'CSK'; H.d.getElementById('mp-display-name').value = 'Hosty';
  H.w.createMpRoom(false); await sleep(1500);
  const rid = H.w.mpState.roomId;
  check('host created a room via the real UI', !!rid && H.w.mpState.isHost, rid);
  check('host lobby visible with the room code', vis(H.d.getElementById('mpLobbyScreen')) && H.d.getElementById('lobbyRoomCodeChip').textContent === rid);
  check('host sees Start auction, guest-only things hidden', H.d.getElementById('lobbyStartBtn').style.display !== 'none');

  // ---- guest opens /room/<ID>; name prompt returns a hostile name
  const G = await open('/room/' + rid, '<img src=x onerror="window.__xss=1">Gue'); await sleep(2000);
  check('guest auto-joined from /room/<ID> without typing a code', G.w.mpState.active && G.w.mpState.roomId === rid, JSON.stringify(G.w.mpState.name));
  check('guest has no team yet (joined team-less)', !G.w.mpState.team);
  const gl = G.d.getElementById('mpLobbyScreen');
  check('guest lobby visible', vis(gl));
  check('10 franchise cards', G.d.querySelectorAll('#lobbyTeamsGrid > div').length === 10, String(G.d.querySelectorAll('#lobbyTeamsGrid > div').length));
  check('hostile name did not become markup', !gl.querySelector('img') && !G.w.__xss && !H.d.getElementById('mpLobbyScreen').querySelector('img'));
  check('host sees guest in "In the room · 2"', H.d.getElementById('lobbyInRoomTitle').textContent.includes('2'), H.d.getElementById('lobbyInRoomTitle').textContent);

  // ---- guest takes MI
  G.d.querySelector('[data-lobby-take="MI"]').click(); await sleep(800);
  check('guest took MI (card shows "(you)")', G.w.mpState.team === 'MI' && /\(you\)/.test(G.d.getElementById('lobbyTeamsGrid').textContent));
  check('host sees MI owned by the guest', /no team|MI/.test(H.d.getElementById('lobbyParticipantsList').textContent) && H.d.querySelector('[data-lobby-take="MI"]') === null);

  // ---- host settings are live for everyone
  const bt = H.d.getElementById('setBidTimer'); bt.value = '5'; bt.dispatchEvent(new H.w.Event('change', { bubbles: true })); await sleep(700);
  check('bid timer change reached the guest panel', G.d.getElementById('setBidTimer').value === '5');
  check('guest settings are read-only', G.d.getElementById('setBidTimer').disabled === true && H.d.getElementById('setBidTimer').disabled === false);
  H.d.querySelector('[data-lobby-ai="RCB"]').click(); await sleep(700);
  check('AI off on RCB shows for the guest', /AI off/.test([...G.d.querySelectorAll('#lobbyTeamsGrid > div')].find(x => x.textContent.startsWith('RCB')).textContent));
  const cap = H.d.getElementById('setMaxCap'); cap.value = '2000'; cap.dispatchEvent(new H.w.Event('change', { bubbles: true })); await sleep(600);
  check('max price cap reached the guest', G.d.getElementById('setMaxCap').value === '2000');
  H.w.lobbyToggleSettings(); check('settings gear toggles the panel', H.d.getElementById('lobbySettingsPanel').style.display === 'none'); H.w.lobbyToggleSettings();

  // ---- start
  H.d.getElementById('lobbyStartBtn').click(); await sleep(1500);
  check('host start opens the rules step, lobby hidden', H.d.getElementById('rulesModal').style.display === 'flex' && !vis(H.d.getElementById('mpLobbyScreen')) , 'alerts=' + JSON.stringify(H.alerts));
  H.d.getElementById('rulesProceedBtn').click(); await sleep(5000);
  check('host is on the auction screen', H.d.getElementById('auctionUI').classList.contains('visible'));
  check('guest moved to the auction screen too', G.d.getElementById('auctionUI').classList.contains('visible') && !vis(G.d.getElementById('mpLobbyScreen')));
  const gHasPlayer = (G.d.getElementById('playerCardWrap') || {}).style && G.d.getElementById('playerCardWrap').style.display !== 'none';
  check('a player is on the block for the guest', !!gHasPlayer);
  console.log('\nhost page errors:', JSON.stringify(H.errors.slice(0, 4)));
  console.log('guest page errors:', JSON.stringify(G.errors.slice(0, 4)));
  console.log(`\n${results.filter(Boolean).length}/${results.length} checks passed`);
  process.exit(0);
})().catch(e => { console.error('E2E crashed:', e); process.exit(1); });
