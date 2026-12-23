"""Phase 6 tests: host-changeable bid timer, public/private seat policy, private rejoin, team PDF + saved games.

Run from the project root:   python -m pytest tests/test_phase6_rooms.py -v
Needs the real packages (flask, flask-socketio, reportlab, pdfplumber).
"""
import importlib.util
import io
import os
import time

import pytest

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(PROJECT)
os.environ.pop("API_KEY", None)
os.environ.pop("AUCTION_TIMER_BYPASS", None)


@pytest.fixture(scope="module")
def A(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("app_phase6", os.path.join(PROJECT, "app.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.client = None
    mod.SAVED_GAMES_DIR = str(tmp_path_factory.mktemp("saved_games"))
    return mod


def _events(c, name):
    return [e["args"][0] for e in c.get_received() if e["name"] == name]


def _room_joined(c):
    got = [e for e in c.get_received() if e["name"] == "room_joined"]
    assert got, "no room_joined event"
    return got[-1]["args"][0]


def make_room(A, public=False, team="CSK", timer=10, mode="legacy"):
    host = A.socketio.test_client(A.app)
    host.emit("create_room", {"name": "Host", "team": team, "is_public": public, "mode": mode, "bid_timer_seconds": timer})
    payload = _room_joined(host)
    return host, payload["room_id"], payload["participant_token"]


def join(A, rid, team, name="Guest"):
    c = A.socketio.test_client(A.app)
    c.emit("join_room_event", {"room_id": rid, "name": name, "team": team})
    return c


# ───────────────────────── 1. host changes the bid timer ─────────────────────────
def test_only_host_can_change_timer_and_everyone_sees_it(A):
    host, rid, _ = make_room(A, timer=10)
    guest = join(A, rid, "MI")
    host.get_received(); guest.get_received()

    guest.emit("set_bid_timer", {"seconds": 5})
    err = _events(guest, "bid_timer_changed")
    assert err and err[0]["ok"] is False
    assert A.rooms[rid]["bid_timer_seconds"] == 10

    host.emit("set_bid_timer", {"seconds": 5})                      # before the auction starts
    assert A.rooms[rid]["bid_timer_seconds"] == 5
    assert A.rooms[rid]["game_state"]["bid_timer_seconds"] == 5
    for c in (host, guest):
        evs = _events(c, "bid_timer_changed")
        assert evs and evs[-1]["ok"] and evs[-1]["bid_timer_seconds"] == 5

    host.emit("set_bid_timer", {"seconds": 7})                      # only 5 / 10 exist
    assert A.rooms[rid]["bid_timer_seconds"] == 5
    assert _events(host, "bid_timer_changed")[-1]["ok"] is False


def test_running_countdown_is_not_cut_short_or_stretched(A):
    host, rid, _ = make_room(A, timer=10)
    room = A.rooms[rid]
    with A.rooms_lock, A.AUCTION_LOCK:                              # loop thread cannot interleave in here
        A.timer_arm(room)
        deadline = room["timer_deadline"]
        assert room["timer_total"] == 10

        A.apply_bid_timer_setting(room, 5)                          # mid-countdown change
        assert room["timer_deadline"] == deadline                   # untouched
        assert room["bid_timer_seconds"] == 5 and room["timer_total"] == 10
        snap = A.timer_snapshot(room)
        assert snap["bid_timer_seconds"] == 5 and snap["timer_total_seconds"] == 10

        A.timer_arm(room)                                           # the NEXT accepted bid
        assert room["timer_total"] == 5
        assert 4.9 <= A.timer_remaining(room) <= 5.0

        A.apply_bid_timer_setting(room, 10)
        assert A.timer_remaining(room) <= 5.0                       # still not stretched
        A.timer_arm(room)
        assert 9.9 <= A.timer_remaining(room) <= 10.0
        A.timer_stop(room)


def test_timer_can_change_while_paused(A):
    host, rid, _ = make_room(A, timer=10)
    room = A.rooms[rid]
    with A.rooms_lock, A.AUCTION_LOCK:
        A.timer_arm(room)
        room["paused"] = True
        A.timer_pause(room)
        frozen = A.timer_remaining(room)
        A.apply_bid_timer_setting(room, 5)
        assert abs(A.timer_remaining(room) - frozen) < 0.05
        room["paused"] = False
        A.timer_resume(room)
        A.timer_stop(room)


# ───────────────────────── 4. private rejoin by Room ID ─────────────────────────
def test_private_room_rejoin_with_room_id_and_token_only(A):
    host, rid, _ = make_room(A, public=False)
    guest = join(A, rid, "MI")
    token = _room_joined(guest)["participant_token"]
    gs = A.rooms[rid]["game_state"]

    guest.disconnect()
    assert "MI" in gs["_disconnected_ai_teams"]                      # private: AI plays during the hold
    assert "MI" not in gs.get("_held_teams", set())

    stranger = join(A, rid, "MI", "Stranger")                        # seat is reserved for its owner
    assert _events(stranger, "room_error")

    back = A.socketio.test_client(A.app)
    back.emit("rejoin_room_event", {"room_id": rid, "team": "", "token": token})   # NO franchise typed
    payload = _room_joined(back)
    me = [p for p in payload["participants"] if p["connected"] is not False and p["team"] == "MI"]
    assert me and me[0]["name"] == "Guest"
    assert "MI" not in gs["_disconnected_ai_teams"]


def test_private_rejoin_wrong_token_is_refused(A):
    host, rid, _ = make_room(A, public=False)
    guest = join(A, rid, "MI")
    guest.disconnect()
    thief = A.socketio.test_client(A.app)
    thief.emit("rejoin_room_event", {"room_id": rid, "team": "MI", "token": "nope"})
    assert _events(thief, "room_error")
    thief.emit("rejoin_room_event", {"room_id": rid, "team": "", "token": "nope"})
    assert _events(thief, "room_error")


def test_private_seat_released_after_ten_minutes(A):
    host, rid, _ = make_room(A, public=False)
    guest = join(A, rid, "MI")
    guest.disconnect()
    room = A.rooms[rid]
    p = next(p for p in room["participants"].values() if p["team"] == "MI")
    p["disconnected_at"] = time.time() - 599
    with A.rooms_lock:
        A._prune_disconnected_locked()
    assert any(q["team"] == "MI" for q in room["participants"].values())
    p["disconnected_at"] = time.time() - 601
    with A.rooms_lock:
        A._prune_disconnected_locked()
    assert not any(q["team"] == "MI" for q in room["participants"].values())
    assert "MI" not in room["game_state"]["_human_teams"]


# ───────────────────────── 5. public room: 5 min HOLD (nobody plays), then AI + open seat ─────────────────────────
def _age_seat(A, rid, team, seconds):
    p = next(p for p in A.rooms[rid]["participants"].values() if p["team"] == team)
    p["disconnected_at"] = time.time() - seconds
    with A.rooms_lock:
        A._prune_disconnected_locked()


def test_public_seat_hold_then_ai_open_then_released(A):
    host, rid, _ = make_room(A, public=True)
    guest = join(A, rid, "MI", "Rohit")
    token = _room_joined(guest)["participant_token"]
    room = A.rooms[rid]
    gs = room["game_state"]
    guest.disconnect()

    # minutes 0-5: RESERVED for the owner - AI plays meanwhile, nobody else can join it
    assert "MI" in gs["_disconnected_ai_teams"]
    assert A._is_ai_controlled_team(gs, "MI") is True
    lobby = A.socketio.test_client(A.app)
    lobby.emit("list_public_rooms")
    listed = [r for r in _events(lobby, "public_rooms_list")[-1]["rooms"] if r["room_id"] == rid][0]
    assert "MI" not in listed["available_teams"] and listed["open_seats"] == []
    assert [o["team"] for o in listed["held_seats"]] == ["MI"]
    early = join(A, rid, "MI", "Early")
    assert _events(early, "room_error")

    # rejoin with Room ID + franchise only: wrong / missing name is refused, same name works (no token needed)
    for bad in ("", "Somebody Else"):
        c = A.socketio.test_client(A.app)
        c.emit("rejoin_room_event", {"room_id": rid, "team": "MI", "name": bad})
        assert _events(c, "room_error")
    back = A.socketio.test_client(A.app)
    back.emit("rejoin_room_event", {"room_id": rid, "team": "MI", "name": "rohit"})
    assert _room_joined(back)["room_id"] == rid
    assert "MI" not in gs["_disconnected_ai_teams"] and "MI" in gs["_human_teams"]      # AI steps off
    back.disconnect()

    # minute 5+: AI plays the team and the seat is open
    _age_seat(A, rid, "MI", 301)
    assert "MI" in gs["_disconnected_ai_teams"]
    assert A._is_ai_controlled_team(gs, "MI") is True
    lobby.emit("list_public_rooms")
    listed = [r for r in _events(lobby, "public_rooms_list")[-1]["rooms"] if r["room_id"] == rid][0]
    assert "MI" in listed["available_teams"] and [o["team"] for o in listed["open_seats"]] == ["MI"]

    # the original owner may still return (token) while nobody took the seat
    owner = A.socketio.test_client(A.app)
    owner.emit("rejoin_room_event", {"room_id": rid, "team": "MI", "token": token})
    assert _room_joined(owner)["room_id"] == rid
    assert "MI" not in gs["_disconnected_ai_teams"] and "MI" in gs["_human_teams"]

    # leaves again: the owner can keep coming back for as long as nobody else took the seat (even after 10 min)
    owner.disconnect()
    _age_seat(A, rid, "MI", 700)
    late = A.socketio.test_client(A.app)
    late.emit("rejoin_room_event", {"room_id": rid, "team": "MI", "name": "Rohit"})
    assert _room_joined(late)["room_id"] == rid
    late.disconnect()
    # ... and only a seat nobody returns to for 30 minutes is cleaned up; the team stays AI and joinable
    _age_seat(A, rid, "MI", 1801)
    assert not any(q["team"] == "MI" for q in room["participants"].values())
    assert "MI" not in gs["_human_teams"]
    assert A._is_ai_controlled_team(gs, "MI") is True
    newcomer = join(A, rid, "MI", "NewGuy")
    assert _room_joined(newcomer)["room_id"] == rid


def test_public_open_seat_taken_removes_ai_and_cycle_repeats(A):
    host, rid, _ = make_room(A, public=True)
    guest = join(A, rid, "MI", "Original")
    old_token = _room_joined(guest)["participant_token"]
    gs = A.rooms[rid]["game_state"]
    guest.disconnect()
    _age_seat(A, rid, "MI", 305)
    assert A._is_ai_controlled_team(gs, "MI") is True              # AI is playing the empty seat

    taker = join(A, rid, "MI", "Replacement")
    payload = _room_joined(taker)
    mine = [p for p in payload["participants"] if p["team"] == "MI"]
    assert len(mine) == 1 and mine[0]["name"] == "Replacement" and mine[0]["seat_phase"] == "online"
    assert "MI" not in gs["_held_teams"] and "MI" not in gs["_disconnected_ai_teams"]
    assert A._is_ai_controlled_team(gs, "MI") is False             # AI removed from that team

    back = A.socketio.test_client(A.app)                             # the original can no longer claim it
    back.emit("rejoin_room_event", {"room_id": rid, "team": "MI", "token": old_token})
    assert _events(back, "room_error")
    back2 = A.socketio.test_client(A.app)
    back2.emit("rejoin_room_event", {"room_id": rid, "team": "MI", "name": "Original"})
    assert _events(back2, "room_error")

    taker.disconnect()                                               # the replacement leaves: same cycle again
    assert A._is_ai_controlled_team(gs, "MI") is True
    assert _events(join(A, rid, "MI", "Too Early"), "room_error")    # reserved for the replacement for 5 min
    _age_seat(A, rid, "MI", 301)
    assert A._is_ai_controlled_team(gs, "MI") is True


def test_public_room_everybody_gone_new_player_becomes_host(A):
    host, rid, _ = make_room(A, public=True, team="CSK")
    host.disconnect()                                                # nobody online; seat held 5 min, then open
    assert _events(join(A, rid, "CSK", "TooEarly"), "room_error")
    _age_seat(A, rid, "CSK", 301)
    taker = join(A, rid, "CSK", "Fresh")
    payload = _room_joined(taker)
    assert payload["host_sid"] == [p for p in payload["participants"] if p["name"] == "Fresh"][0]["sid"]


# ───────────────────────── 3. team PDF + saved games ─────────────────────────
def _fake_buy(gs, team, name, price, role="Batter", overseas=False):
    p = {"name": name, "price": price, "role": role, "is_overseas": overseas, "country": "India"}
    gs["teams"][team]["squad"].append(dict(p))
    gs["teams"][team]["total_players"] += 1
    gs["teams"][team]["budget"] -= price
    if overseas:
        gs["teams"][team]["overseas_count"] += 1
    gs["sold_history"].insert(0, {**p, "team": team, "status": "sold", "player": {"name": name, "role": role}})
    gs["total_sold"] += 1


def test_report_lists_only_what_the_team_bought(A):
    gs = A.create_fresh_game_state("mega")
    _fake_buy(gs, "CSK", "Alpha Bat", 1000)
    _fake_buy(gs, "CSK", "Beta Bowl", 650, role="Bowler")
    _fake_buy(gs, "CSK", "Gamma AR", 2250, role="All-Rounder", overseas=True)
    _fake_buy(gs, "MI", "Other Team Guy", 500)
    gs["teams"]["CSK"]["squad"].append({"name": "Retained Star", "price": 1800, "role": "Batter", "is_overseas": False})
    gs["teams"]["CSK"]["total_players"] += 1
    r = A._team_purchase_report(gs, "CSK")
    assert [x["name"] for x in r["purchases"]] == ["Alpha Bat", "Beta Bowl", "Gamma AR"]   # retained player excluded
    assert r["players_bought"] == 3 and r["overseas_bought"] == 1
    assert r["total_spent"] == 3900 and r["purse_left"] == 13000 - 3900
    assert A._team_purchase_report(gs, "RR")["players_bought"] == 0


def _pdf_text(data):
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def test_pdf_contents(A):
    gs = A.create_fresh_game_state("mega")
    _fake_buy(gs, "CSK", "Alpha Bat", 1000)
    _fake_buy(gs, "CSK", "Beta Bowl", 650, role="Bowler")
    _fake_buy(gs, "CSK", "Gamma AR", 2250, role="All-Rounder", overseas=True)
    data = A.build_team_pdf(A._team_purchase_report(gs, "CSK", "ROOM1", "My Room"))
    assert data.startswith(b"%PDF")
    text = _pdf_text(data)
    for needle in ("CSK", "Alpha Bat", "Beta Bowl", "Gamma AR", "Bowler", "All-Rounder", "Rs. 10.00 Cr",
                   "Rs. 6.50 Cr", "Rs. 22.50 Cr", "Rs. 39.00 Cr", "Rs. 91.00 Cr", "Overseas"):
        assert needle in text, needle
    assert "Other Team Guy" not in text
    empty = _pdf_text(A.build_team_pdf(A._team_purchase_report(gs, "RR")))
    assert "did not buy any player" in empty


def test_pdf_routes_and_saved_game_survives_room_removal(A):
    host, rid, token = make_room(A, public=False, team="CSK", mode="mega")
    room = A.rooms[rid]
    gs = room["game_state"]
    host_sid = room["host_sid"]
    _fake_buy(gs, "CSK", "Alpha Bat", 1000)
    _fake_buy(gs, "CSK", "Beta Bowl", 650, role="Bowler")
    _fake_buy(gs, "CSK", "Gamma AR", 2250, role="All-Rounder", overseas=True)
    gs["auction_started"] = True

    web = A.app.test_client()
    r = web.get("/api/team_pdf?team=CSK", headers={"X-Room-Id": rid, "X-Participant-Id": host_sid})
    assert r.status_code == 200 and r.mimetype == "application/pdf"
    assert "Gamma AR" in _pdf_text(r.data)
    assert web.get("/api/team_pdf?team=XXX", headers={"X-Room-Id": rid}).status_code == 400

    r = web.get(f"/api/saved_game/{rid}/pdf?team=CSK")                # live room, no headers needed
    assert r.status_code == 200 and "Alpha Bat" in _pdf_text(r.data)

    with A.rooms_lock:                                                 # room disappears (everyone left, hold over)
        A._save_game_snapshot(room)
        A.rooms.pop(rid)
    r = web.get(f"/api/saved_game/{rid}/pdf?team=CSK")
    assert r.status_code == 200 and "Beta Bowl" in _pdf_text(r.data)
    A.finished_games.clear()                                           # and from disk after a server restart
    r = web.get(f"/api/saved_game/{rid}/pdf?team=CSK")
    assert r.status_code == 200 and "Rs. 39.00 Cr" in _pdf_text(r.data)
    assert web.get("/api/saved_game/NOSUCH/pdf?team=CSK").status_code == 404
    assert web.get("/api/saved_game/../../etc/passwd/pdf?team=CSK").status_code == 404


def test_empty_room_is_saved_when_pruned(A):
    host, rid, _ = make_room(A, public=False, team="CSK", mode="mega")
    room = A.rooms[rid]
    _fake_buy(room["game_state"], "CSK", "Delta Pacer", 800, role="Bowler")
    room["game_state"]["auction_started"] = True
    host.disconnect()
    room["participants"][next(iter(room["participants"]))]["disconnected_at"] = time.time() - 700
    with A.rooms_lock:
        A._prune_disconnected_locked()
    assert rid not in A.rooms
    r = A.app.test_client().get(f"/api/saved_game/{rid}/pdf?team=CSK")
    assert r.status_code == 200 and "Delta Pacer" in _pdf_text(r.data)


# ───────────────────────── 6. sold announcement in chat + sold card, in-auction PDF count ─────────────────────────
def test_sale_is_announced_in_chat_and_as_sold_card(A):
    host, rid, _ = make_room(A, public=True)
    guest = join(A, rid, "MI", "Rohit")
    host.get_received(); guest.get_received()
    room = A.rooms[rid]
    gs = room["game_state"]
    player = {"name": "Test Star", "role": "Batter", "base_price": 200, "is_overseas": False, "country": "India"}
    tok = A._current_game_state.set(gs)
    try:
        A.create_player_card(player, "MI", 1250, "sold")
        A.create_player_card(player, "CSK", 1500, "sold_rtm")
        A.create_player_card({**player, "name": "Nobody"}, None, 0, "unsold")
    finally:
        A._current_game_state.reset(tok)
    for c in (host, guest):
        chats = _events(c, "chat_message")
        assert [m["text"] for m in chats] == [
            "🔨 Test Star SOLD to MI for ₹12.50 Cr",
            "🔨 Test Star SOLD to CSK for ₹15.00 Cr (via RTM)",
            "❌ Nobody went UNSOLD"]
        assert all(m.get("system") for m in chats)
    ev = _events(host, "sale_announcement") or []
    assert not ev                                                    # already drained above by get_received()
    assert [m["text"] for m in room["chat"]][0].startswith("🔨 Test Star SOLD to MI")


def test_sale_card_event_and_next_player_waits(A):
    host, rid, _ = make_room(A, public=True)
    host.get_received()
    gs = A.rooms[rid]["game_state"]
    player = {"name": "Card Guy", "role": "Bowler", "base_price": 100, "is_overseas": True, "country": "AUS"}
    tok = A._current_game_state.set(gs)
    try:
        A.create_player_card(player, "CSK", 800, "sold")
    finally:
        A._current_game_state.reset(tok)
    evs = [e["args"][0] for e in host.get_received() if e["name"] == "sale_announcement"]
    assert len(evs) == 1 and evs[0]["sold"] and evs[0]["team"] == "CSK" and evs[0]["price"] == 800
    assert 3000 <= evs[0]["hold_ms"] <= 4000
    # start_player right after a sale must wait out the 3.5 s card
    c = A.app.test_client()
    t0 = time.monotonic()
    gs["auction_started"] = True
    host_sid = A.rooms[rid]["host_sid"]
    host_tok = A.rooms[rid]["participants"][host_sid]["participant_token"]
    # Spoofing without token is rejected
    assert c.post("/api/start_player", headers={"X-Room-Id": rid, "X-Participant-Id": host_sid}).status_code == 403
    r = c.post("/api/start_player", headers={"X-Room-Id": rid, "X-Participant-Id": host_sid, "X-Participant-Token": host_tok})
    assert r.status_code == 200
    assert time.monotonic() - t0 >= 3.0


def test_bought_counts_drive_pdf_button(A):
    host, rid, _ = make_room(A, public=True, team="CSK")
    gs = A.rooms[rid]["game_state"]
    for i in range(3):
        _fake_buy(gs, "CSK", f"Buy {i}", 500 + i)
    gs["total_sold"] = 3
    payload = A.serialize_room_state(A.rooms[rid])
    assert payload["auction"]["bought_counts"]["CSK"] == 3
    assert payload["auction"]["bought_counts"]["MI"] == 0
    pdf = A.app.test_client().get("/api/team_pdf?team=CSK", headers={"X-Room-Id": rid})
    assert pdf.status_code == 200 and pdf.data[:4] == b"%PDF"        # works mid-auction, not only after it ends


# ───────────────────────── 7. auto-pause while nobody is online, resume when someone returns ─────────────────────────
def test_auction_auto_pauses_when_no_human_online_and_resumes(A):
    host, rid, token = make_room(A, public=True)
    room = A.rooms[rid]
    gs = room["game_state"]
    gs["current_player"] = {"name": "On Block", "role": "Batter", "base_price": 200}
    tok = A._current_game_state.set(gs)
    try:
        A.timer_arm(room)
    finally:
        A._current_game_state.reset(tok)
    assert room["timer_running"] and not room["paused"]

    host.disconnect()                                         # the only human leaves
    with A.rooms_lock, A.AUCTION_LOCK:
        assert rid in A._auto_pause_sync_locked()
    assert room["paused"] and room["auto_paused"]
    frozen = A.timer_remaining(room)
    time.sleep(0.4)
    assert abs(A.timer_remaining(room) - frozen) < 0.05       # the countdown does not move while paused
    assert A.serialize_room_state(room)["auto_paused"] is True

    back = A.socketio.test_client(A.app)                      # someone comes back -> auto-resume
    back.emit("rejoin_room_event", {"room_id": rid, "team": "CSK", "token": token})
    assert _room_joined(back)["room_id"] == rid
    with A.rooms_lock, A.AUCTION_LOCK:
        assert rid in A._auto_pause_sync_locked()
    assert not room["paused"] and not room["auto_paused"]


def test_manual_host_pause_is_not_undone_by_auto_resume(A):
    host, rid, token = make_room(A, public=True)
    room = A.rooms[rid]
    room["game_state"]["current_player"] = {"name": "On Block", "role": "Batter", "base_price": 200}
    host.emit("toggle_pause")
    assert room["paused"] and not room["auto_paused"]
    with A.rooms_lock, A.AUCTION_LOCK:
        A._auto_pause_sync_locked()
    assert room["paused"]                                     # still paused by the host
