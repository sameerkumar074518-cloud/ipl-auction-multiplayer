"""Phase 3A tests: Mini Auction multiplayer backend integration.

Run from the project root:   python -m pytest tests/test_phase3a.py -v
"""
import importlib.util
import os
import pytest

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(PROJECT)


@pytest.fixture(scope="module")
def A():
    old = os.getcwd()
    os.chdir(PROJECT)
    try:
        spec = importlib.util.spec_from_file_location("app_phase3a", os.path.join(PROJECT, "app.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.client = None
        return mod
    finally:
        os.chdir(old)


@pytest.fixture(autouse=True)
def _cleanup_rooms(A):
    yield
    with A.rooms_lock:
        A.rooms.clear()
        A.sid_to_room.clear()


def _create_two_player_mini_room(A, host_team="CSK", p2_team="KKR", mode="mini"):
    c1 = A.socketio.test_client(A.app)
    c2 = A.socketio.test_client(A.app)
    c1.emit("create_room", {"name": "Host", "team": host_team, "mode": mode})
    joined1 = [e["args"][0] for e in c1.get_received() if e["name"] == "room_joined"][0]
    rid = joined1["room_id"]
    sid1 = joined1["host_sid"]
    tok1 = joined1["participant_token"]

    c2.emit("join_room_event", {"room_id": rid, "name": "P2", "team": p2_team})
    joined2 = [e["args"][0] for e in c2.get_received() if e["name"] == "room_joined"][0]
    sid2 = [p["sid"] for p in joined2["participants"] if p["sid"] != sid1][0]
    tok2 = joined2["participant_token"]
    c1.get_received()
    c2.get_received()
    return c1, c2, rid, sid1, sid2, tok1, tok2


# 1 & 2. Creating multiplayer rooms in legacy (default), mega, and mini + invalid mode
def test_create_room_modes_and_legacy_default(A):
    c = A.socketio.test_client(A.app)

    # Default (no mode) -> legacy
    c.emit("create_room", {"name": "H1", "team": "CSK"})
    p_def = [e["args"][0] for e in c.get_received() if e["name"] == "room_joined"][0]
    assert p_def["auction_mode"] == "legacy"
    assert p_def["retention"] is None

    # Mega
    c2 = A.socketio.test_client(A.app)
    c2.emit("create_room", {"name": "H2", "team": "MI", "mode": "mega"})
    p_mega = [e["args"][0] for e in c2.get_received() if e["name"] == "room_joined"][0]
    assert p_mega["auction_mode"] == "mega"
    assert p_mega["auction"]["players_remaining"] == len(A.build_mega_player_pool()) > 0
    assert p_mega["retention"] is None

    # Mini
    c3 = A.socketio.test_client(A.app)
    c3.emit("create_room", {"name": "H3", "team": "RCB", "mode": "mini"})
    p_mini = [e["args"][0] for e in c3.get_received() if e["name"] == "room_joined"][0]
    assert p_mini["auction_mode"] == "mini"
    assert p_mini["phase"] == "retention"
    assert p_mini["retention"]["phase"] == "retention"
    assert p_mini["retention"]["finalized"] is False

    # Invalid mode -> room_error
    c4 = A.socketio.test_client(A.app)
    c4.emit("create_room", {"name": "H4", "team": "GT", "mode": "bogus_mode"})
    errs = [e["args"][0] for e in c4.get_received() if e["name"] == "room_error"]
    assert len(errs) == 1 and "Invalid auction mode" in errs[0]["msg"]

    c.disconnect(); c2.disconnect(); c3.disconnect(); c4.disconnect()


# 3. Serialized room state includes mode, phase, selections, confirmations, remaining purse
def test_serialized_room_state_retention_fields(A):
    c1, c2, rid, sid1, sid2, _tok1, _tok2 = _create_two_player_mini_room(A, "CSK", "KKR", "mini")
    try:
        with A.rooms_lock:
            payload = A.serialize_room_state(A.rooms[rid])
        assert payload["auction_mode"] == "mini"
        assert payload["phase"] == "retention"
        assert payload["auction"]["auction_mode"] == "mini"
        assert payload["auction"]["phase"] == "retention"
        ret = payload["retention"]
        assert set(ret["human_teams"]) == {"CSK", "KKR"}
        assert ret["selections"]["CSK"] == []
        assert ret["confirmed"]["CSK"] is False
        assert ret["teams"]["CSK"]["remaining_purse"] == 13000
        assert ret["teams"]["KKR"]["remaining_purse"] == 13000
        # No internal server objects exposed
        assert "ai_valuations" not in payload
        assert "_human_teams" not in payload
    finally:
        c1.disconnect(); c2.disconnect()


# 4, 5, 6. Retention select, confirm, and host-only finish synchronize across room participants
def test_retention_select_confirm_finish_sync(A):
    c1, c2, rid, sid1, sid2, tok1, tok2 = _create_two_player_mini_room(A, "CSK", "KKR", "mini")
    http = A.app.test_client()
    try:
        # KKR selects Sunil Narine (1200L)
        r_sel = http.post("/api/retention/select",
                          headers={"X-Room-Id": rid, "X-Participant-Id": sid2, "X-Participant-Token": tok2},
                          json={"players": ["Sunil Narine"]})
        assert r_sel.status_code == 200
        updates_c1 = [e["args"][0] for e in c1.get_received() if e["name"] == "room_state_update"]
        assert updates_c1[-1]["retention"]["selections"]["KKR"] == ["Sunil Narine"]
        assert updates_c1[-1]["retention"]["teams"]["KKR"]["remaining_purse"] == 11800

        # KKR confirms
        c1.get_received()
        r_conf2 = http.post("/api/retention/confirm",
                            headers={"X-Room-Id": rid, "X-Participant-Id": sid2, "X-Participant-Token": tok2},
                            json={})
        assert r_conf2.status_code == 200
        updates_c1 = [e["args"][0] for e in c1.get_received() if e["name"] == "room_state_update"]
        assert updates_c1[-1]["retention"]["confirmed"]["KKR"] is True

        # CSK confirms
        r_conf1 = http.post("/api/retention/confirm",
                            headers={"X-Room-Id": rid, "X-Participant-Id": sid1, "X-Participant-Token": tok1},
                            json={})
        assert r_conf1.status_code == 200

        # Non-host finish blocked (403)
        r_nonhost = http.post("/api/retention/finish",
                              headers={"X-Room-Id": rid, "X-Participant-Id": sid2, "X-Participant-Token": tok2})
        assert r_nonhost.status_code == 403

        # Host finish succeeds and broadcasts auction phase to P2
        c2.get_received()
        r_fin = http.post("/api/retention/finish",
                          headers={"X-Room-Id": rid, "X-Participant-Id": sid1, "X-Participant-Token": tok1})
        assert r_fin.status_code == 200
        updates_c2 = [e["args"][0] for e in c2.get_received() if e["name"] == "room_state_update"]
        last = updates_c2[-1]
        assert last["phase"] == "auction"
        assert last["retention"]["finalized"] is True
        assert last["auction"]["teams"]["KKR"]["budget"] == 11800
        assert last["auction"]["teams"]["KKR"]["total_players"] == 1
        assert last["auction"]["players_remaining"] > 0
    finally:
        c1.disconnect(); c2.disconnect()


# 7. Host transfer on disconnect updates gs['user_team']
def test_host_transfer_updates_user_team(A):
    c1, c2, rid, sid1, sid2, _tok1, _tok2 = _create_two_player_mini_room(A, "CSK", "KKR", "mini")
    try:
        c1.disconnect()
        with A.rooms_lock:
            for p in A.rooms[rid]["participants"].values():
                if not p.get("connected"):
                    p["disconnected_at"] = 0
            A._prune_disconnected_locked()
        updates_c2 = [e["args"][0] for e in c2.get_received() if e["name"] == "room_state_update"]
        assert updates_c2[-1]["host_sid"] == sid2
        with A.rooms_lock:
            gs = A.rooms[rid]["game_state"]
            assert gs["user_team"] == "KKR"
            assert A.get_human_teams(gs) == {"KKR"}
    finally:
        c2.disconnect()


# 8. Empty human ownership in active multiplayer room does not fall back to stale user_team
def test_empty_human_teams_in_active_room_no_stale_fallback(A):
    c1 = A.socketio.test_client(A.app)
    try:
        c1.emit("create_room", {"name": "H", "team": None, "mode": "mini"})
        joined = [e["args"][0] for e in c1.get_received() if e["name"] == "room_joined"][0]
        rid = joined["room_id"]
        with A.rooms_lock:
            gs = A.rooms[rid]["game_state"]
            assert gs.get("_is_multiplayer_room") is True
            assert gs["_human_teams"] == set()
            assert A.get_human_teams(gs) == set()
    finally:
        c1.disconnect()
