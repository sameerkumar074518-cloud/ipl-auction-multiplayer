"""Phase 3B tests: Live AI retention ownership sync & Mini frontend integration checks.

Run from the project root:   python -m pytest tests/test_phase3b.py -v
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
        spec = importlib.util.spec_from_file_location("app_phase3b", os.path.join(PROJECT, "app.py"))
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


def test_mini_room_initializes_ai_retentions_live(A):
    c1 = A.socketio.test_client(A.app)
    try:
        c1.emit("create_room", {"name": "Host", "team": "CSK", "mode": "mini"})
        joined = [e["args"][0] for e in c1.get_received() if e["name"] == "room_joined"][0]
        ret = joined["retention"]
        assert ret["teams"]["CSK"]["is_human"] is True
        assert ret["teams"]["CSK"]["retained_players"] == []
        assert ret["teams"]["CSK"]["confirmed"] is False
        # AI teams already have live auto-selected retentions
        for t in A.TEAM_COLORS:
            if t != "CSK":
                assert ret["teams"][t]["is_human"] is False
                assert ret["teams"][t]["confirmed"] is True
                assert len(ret["teams"][t]["retained_players"]) > 0
                assert ret["teams"][t]["remaining_purse"] < 13000
    finally:
        c1.disconnect()


def test_serialize_room_state_does_not_mutate_state(A):
    c1 = A.socketio.test_client(A.app)
    try:
        c1.emit("create_room", {"name": "Host", "team": "CSK", "mode": "mini"})
        joined = [e["args"][0] for e in c1.get_received() if e["name"] == "room_joined"][0]
        rid = joined["room_id"]
        with A.rooms_lock:
            room = A.rooms[rid]
            room["game_state"]["retention"]["selections"]["MI"] = []
            room["game_state"]["retention"]["confirmed"]["MI"] = False
            snap = A.serialize_room_state(room)
            assert snap["retention"]["selections"]["MI"] == []
            assert snap["retention"]["confirmed"]["MI"] is False
    finally:
        c1.disconnect()


def test_human_join_switch_and_disconnect_updates_ai_and_human_teams(A):
    c1 = A.socketio.test_client(A.app)
    c2 = A.socketio.test_client(A.app)
    try:
        c1.emit("create_room", {"name": "Host", "team": "CSK", "mode": "mini"})
        rid = [e["args"][0] for e in c1.get_received() if e["name"] == "room_joined"][0]["room_id"]

        # P2 joins as KKR -> KKR's AI retentions must be cleared and unconfirmed
        c2.emit("join_room_event", {"room_id": rid, "name": "P2", "team": "KKR"})
        joined2 = [e["args"][0] for e in c2.get_received() if e["name"] == "room_joined"][0]
        assert joined2["retention"]["teams"]["KKR"]["is_human"] is True
        assert joined2["retention"]["teams"]["KKR"]["retained_players"] == []
        assert joined2["retention"]["teams"]["KKR"]["confirmed"] is False

        # P2 switches from KKR to MI -> KKR becomes AI (auto-selected), MI becomes human (cleared)
        c1.get_received()
        c2.emit("select_team", {"team": "MI"})
        upd = [e["args"][0] for e in c1.get_received() if e["name"] == "room_state_update"][-1]
        assert upd["retention"]["teams"]["KKR"]["is_human"] is False
        assert upd["retention"]["teams"]["KKR"]["confirmed"] is True
        assert len(upd["retention"]["teams"]["KKR"]["retained_players"]) > 0
        assert upd["retention"]["teams"]["MI"]["is_human"] is True
        assert upd["retention"]["teams"]["MI"]["confirmed"] is False
        assert upd["retention"]["teams"]["MI"]["retained_players"] == []

        # P2 disconnects -> expire hold timer -> MI returns to AI and auto-selects
        c1.get_received()
        c2.disconnect()
        with A.rooms_lock:
            for p in A.rooms[rid]["participants"].values():
                if not p.get("connected"):
                    p["disconnected_at"] = 0
            A._prune_disconnected_locked()
        A.broadcast_room_state(rid)
        upd2 = [e["args"][0] for e in c1.get_received() if e["name"] == "room_state_update"][-1]
        assert upd2["retention"]["teams"]["MI"]["is_human"] is False
        assert upd2["retention"]["teams"]["MI"]["confirmed"] is True
        assert len(upd2["retention"]["teams"]["MI"]["retained_players"]) > 0
    finally:
        c1.disconnect()


def test_frontend_contains_mode_selector_and_retention_ui():
    with open(os.path.join(PROJECT, "templates", "index.html"), "r", encoding="utf-8") as f:
        html = f.read()
    assert 'id="mp-mode-select"' in html
    assert 'value="legacy"' in html
    assert 'value="mega"' in html
    assert 'value="mini"' in html
    assert 'id="retentionScreen"' in html
    assert 'id="retFinishBtn"' in html
    assert "/api/retention/select" in html
    assert "/api/retention/confirm" in html
    assert "/api/retention/finish" in html
