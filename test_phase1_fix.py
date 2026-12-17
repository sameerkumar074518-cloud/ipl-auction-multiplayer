"""Phase 1 fix-up tests: they go through the real socket events and the real /api/place_bid path
(not just helper functions), because the first Phase 1 tests missed exactly those bugs."""
import importlib.util
import os
import re

import pytest

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(PROJECT)
os.environ.pop("API_KEY", None)
os.environ.pop("AUCTION_TIMER_BYPASS", None)


@pytest.fixture(scope="module")
def A(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("app_phase1_fix", os.path.join(PROJECT, "app.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.client = None
    mod.SAVED_GAMES_DIR = str(tmp_path_factory.mktemp("saved_games"))
    return mod


def _events(c, name):
    return [e["args"][0] for e in c.get_received() if e["name"] == name]


def _last(c, name):
    evs = _events(c, name)
    assert evs, f"no {name} event"
    return evs[-1]


def make_room(A, team="CSK", timer=10, mode="legacy", name="Host"):
    host = A.socketio.test_client(A.app)
    host.emit("create_room", {"name": name, "team": team, "is_public": False, "mode": mode, "bid_timer_seconds": timer})
    payload = _last(host, "room_joined")
    return host, payload["room_id"], payload


def join(A, rid, team=None, name="Guest"):
    c = A.socketio.test_client(A.app)
    data = {"room_id": rid, "name": name}
    if team:
        data["team"] = team
    c.emit("join_room_event", data)
    return c


def sid_of(A, rid, team):
    return next(sid for sid, p in A.rooms[rid]["participants"].items() if p.get("team") == team)


# ── 1. /room/<ID> links: join first, take a franchise in the lobby ───────────────────────────
def test_join_without_team_then_take_team(A):
    host, rid, _ = make_room(A)
    guest = join(A, rid)                                  # no team, like arriving from /room/<ID>
    joined = _last(guest, "room_joined")
    me = next(p for p in joined["participants"] if p["name"] == "Guest")
    assert me["team"] is None

    guest.emit("select_team", {"team": "MI"})
    upd = _last(host, "room_state_update")
    assert next(p for p in upd["participants"] if p["name"] == "Guest")["team"] == "MI"
    assert "MI" in A.rooms[rid]["game_state"]["_human_teams"]

    other = join(A, rid, name="Third")
    other.get_received()
    other.emit("select_team", {"team": "MI"})             # already taken
    assert "already taken" in _last(other, "room_error")["msg"]
    other.emit("select_team", {"team": "NOPE"})           # not a franchise
    assert "not a valid franchise" in _last(other, "room_error")["msg"]


def test_two_teamless_joiners_do_not_collide(A):
    host, rid, _ = make_room(A)
    a, b = join(A, rid, name="A"), join(A, rid, name="B")
    assert _last(a, "room_joined") and _last(b, "room_joined")
    assert sum(1 for p in A.rooms[rid]["participants"].values() if p["team"] is None) == 2


def test_join_with_invalid_team_still_rejected(A):
    host, rid, _ = make_room(A)
    c = join(A, rid, team="NOPE")
    assert "not a valid franchise" in _last(c, "room_error")["msg"]


# ── 2. host settings over the real socket event ─────────────────────────────────────────────
def test_settings_over_socket_are_host_only_and_change_the_room_timer(A):
    host, rid, _ = make_room(A, timer=10)
    guest = join(A, rid, team="MI")
    host.get_received(); guest.get_received()

    guest.emit("update_room_settings", {"room_id": rid, "settings": {"bid_timer_seconds": 3}})
    assert "Only the host" in _last(guest, "room_error")["msg"]
    assert A.rooms[rid]["bid_timer_seconds"] == 10

    host.emit("update_room_settings", {"room_id": rid, "settings": {
        "bid_timer_seconds": 8, "open_timer_seconds": 3, "ai_owners_enabled": False, "max_price_cap": 2000}})
    room = A.rooms[rid]
    assert room["bid_timer_seconds"] == 8                 # the value timer_arm() reads
    assert room["game_state"]["open_timer_seconds"] == 3
    assert room["game_state"]["_ai_owners_enabled"] is False
    assert room["game_state"]["max_price_cap"] == 2000
    st = _last(guest, "room_state_update")["auction"]["settings"]
    assert st["bid_timer_seconds"] == 8 and st["open_timer_seconds"] == 3 and st["max_price_cap"] == 2000
    assert "ai_trade_offers" not in st                    # no dead switches
    host.emit("update_room_settings", {"room_id": rid, "settings": {"bid_timer_seconds": 7}})   # invalid value
    assert A.rooms[rid]["bid_timer_seconds"] == 8


def test_settings_show_the_timer_the_room_was_created_with(A):
    host, rid, joined = make_room(A, timer=5)
    st = joined["auction"]["settings"]
    assert st["bid_timer_seconds"] == 5 and st["open_timer_seconds"] == 5


# ── 3. THE bug: a bid must restart the clock with the BID timer, not the opening timer ──────
def test_accepted_bid_uses_bid_timer_but_opening_uses_open_timer(A):
    host, rid, _ = make_room(A, team="CSK", timer=10)
    guest = join(A, rid, team="MI")
    host.emit("update_room_settings", {"room_id": rid, "settings": {"bid_timer_seconds": 5, "open_timer_seconds": 12}})
    room = A.rooms[rid]
    h = {"X-Room-Id": rid, "X-Participant-Id": sid_of(A, rid, "CSK")}
    g = {"X-Room-Id": rid, "X-Participant-Id": sid_of(A, rid, "MI")}
    with A.app.test_client() as c:
        r = c.post("/api/start_player", headers=h)
        assert r.status_code == 200, r.get_json()
        assert room["timer_total"] == 12                  # opening countdown = open timer
        r = c.post("/api/place_bid", headers=g)
        body = r.get_json()
        assert body.get("status") not in ("fail",), body
        assert room["timer_total"] == 5, "an accepted bid must restart the clock with the BID timer"


# ── 4. AI switches ──────────────────────────────────────────────────────────────────────────
def test_toggle_ai_team_rules(A):
    host, rid, _ = make_room(A, team="CSK")
    guest = join(A, rid, team="MI")
    host.get_received(); guest.get_received()
    guest.emit("toggle_ai_team", {"room_id": rid, "team": "RCB"})
    assert "Only the host" in _last(guest, "room_error")["msg"]
    host.emit("toggle_ai_team", {"room_id": rid, "team": "NOPE"})
    assert "not a valid franchise" in _last(host, "room_error")["msg"]
    host.emit("toggle_ai_team", {"room_id": rid, "team": "MI"})        # owned by a player
    assert "owned by a player" in _last(host, "room_error")["msg"]
    host.emit("toggle_ai_team", {"room_id": rid, "team": "RCB"})
    gs = A.rooms[rid]["game_state"]
    assert gs["_ai_disabled_teams"] == {"RCB"}
    assert A._is_ai_controlled_team(gs, "RCB") is False and A._is_ai_controlled_team(gs, "KKR") is True
    assert _last(guest, "room_state_update")["auction"]["ai_disabled_teams"] == ["RCB"]
    host.emit("toggle_ai_team", {"room_id": rid, "team": "RCB"})
    assert A.rooms[rid]["game_state"]["_ai_disabled_teams"] == set()


# ── 5. names are shown to everybody: no markup may get through ──────────────────────────────
def test_names_are_sanitised(A):
    host, rid, joined = make_room(A, name="<img src=x onerror=alert(1)>")
    guest = join(A, rid, team="MI", name="<script>x</script>\x00Bob")
    names = [p["name"] for p in A.rooms[rid]["participants"].values()]
    for n in names:
        assert not re.search(r"[<>&\"'`\x00-\x1f]", n), n
    assert "Bob" in " ".join(names)
    assert A._clean_display_name("   ") == "Player"
    assert len(A._clean_display_name("x" * 90)) == 24


# ── 6. page wiring (static guard against the 'buttons do nothing' regression) ───────────────
def _html():
    with open(os.path.join(PROJECT, "templates", "index.html"), encoding="utf-8") as fh:
        return fh.read()


def test_page_exposes_socket_and_lobby_does_not_use_missing_functions():
    html = _html()
    assert "window.mpSocket = socket;" in html
    assert "window.ensureSocketConnected" in html
    lobby = html[html.index("window.INITIAL_ROOM_ID"):]
    assert "startPlayer(" not in lobby                    # never existed; start goes through startAsTeam()
    assert "startAsTeam" in lobby
    assert "ai_trade_offers" not in html and "setAiTrades" not in html


def test_room_page_serves_and_injects_the_room_id(A):
    A.app.config["TESTING"] = True
    with A.app.test_client() as c:
        r = c.get("/room/ab12cd")
        assert r.status_code == 200
        assert 'window.INITIAL_ROOM_ID = "AB12CD"' in r.get_data(as_text=True)
