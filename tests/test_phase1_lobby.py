import os
import sys
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as A


@pytest.fixture
def client():
    A.app.config["TESTING"] = True
    with A.app.test_client() as c:
        yield c


def test_room_url_route_renders(client):
    r = client.get("/room/ABC123")
    assert r.status_code == 200


def test_max_price_cap_enforced_in_validate_bid_rules():
    gs = A.create_fresh_game_state("mega")
    gs["max_price_cap"] = 1500
    player = {"name": "Test Player", "is_overseas": False, "base_price": 200}
    assert A.validate_bid_rules(gs, "CSK", player, 1500) is None
    err = A.validate_bid_rules(gs, "CSK", player, 1525)
    assert err is not None and "capped" in err.lower()


def test_room_settings_api_host_only_and_enforces_trades(client):
    room_id = "SET01"
    gs = A.create_fresh_game_state("mega")
    gs["_is_multiplayer_room"] = True
    with A.rooms_lock:
        A.rooms[room_id] = {
            "id": room_id,
            "name": "Settings Test",
            "is_public": False,
            "host_sid": "host-1",
            "participants": {
                "host-1": {"sid": "host-1", "name": "Host", "team": "CSK", "is_host": True},
                "p2": {"sid": "p2", "name": "P2", "team": "MI", "is_host": False},
            },
            "game_state": gs,
            "timer_seconds": 10,
            "timer_running": False,
            "paused": False,
            "settings": dict(A.DEFAULT_ROOM_SETTINGS),
        }
    try:
        # Non-host rejected
        r_non = client.post("/api/room/settings",
                            headers={"X-Room-Id": room_id, "X-Participant-Id": "p2"},
                            json={"max_price_cap": 2000})
        assert r_non.status_code == 403

        # Host updates settings
        r_ok = client.post("/api/room/settings",
                           headers={"X-Room-Id": room_id, "X-Participant-Id": "host-1"},
                           json={"max_price_cap": 2000, "allow_trades": False, "bid_timer_seconds": 5})
        assert r_ok.status_code == 200
        assert gs["max_price_cap"] == 2000
        assert gs["bid_timer_seconds"] == 5
        # timer_arm() reads the ROOM's value: this is the one that must change
        assert A.rooms[room_id]["bid_timer_seconds"] == 5
        assert gs["_allow_trades"] is False

        # Trades blocked when allow_trades=False
        r_tr = client.post("/api/trades/create",
                           headers={"X-Room-Id": room_id, "X-Participant-Id": "host-1"},
                           json={"to_team": "MI", "give_player": "X", "receive_player": "Y"})
        assert r_tr.status_code == 403

        # Re-enable allow_trades, disable trades_during_auction -> blocked during auction
        client.post("/api/room/settings",
                    headers={"X-Room-Id": room_id, "X-Participant-Id": "host-1"},
                    json={"allow_trades": True, "trades_during_auction": False,
                          "open_timer_seconds": 8, "ai_owners_enabled": False,
                          "reauction_unsold": False})
        assert gs["open_timer_seconds"] == 8
        assert gs["_ai_owners_enabled"] is False
        assert gs["_reauction_unsold"] is False
        r_tr2 = client.post("/api/trades/create",
                            headers={"X-Room-Id": room_id, "X-Participant-Id": "host-1"},
                            json={"to_team": "MI", "give_player": "X", "receive_player": "Y"})
        assert r_tr2.status_code == 403

        # Behaviour: ai_owners_enabled=False disables AI for all teams
        assert A._is_ai_controlled_team(gs, "RCB") is False
        gs["_ai_owners_enabled"] = True
        assert A._is_ai_controlled_team(gs, "RCB") is True

        # Behaviour: _ai_disabled_teams disables AI for that specific team
        gs["_ai_disabled_teams"] = {"RCB"}
        assert A._is_ai_controlled_team(gs, "RCB") is False
        assert A._is_ai_controlled_team(gs, "KKR") is True

        # Behaviour: open_timer_seconds used on opening timer_arm
        room_holder = {"game_state": gs, "bid_timer_seconds": 5}
        A.timer_arm(room_holder, opening=True)
        assert room_holder["timer_seconds"] == 8
        A.timer_arm(room_holder, opening=False)
        assert room_holder["timer_seconds"] == 5
    finally:
        with A.rooms_lock:
            A.rooms.pop(room_id, None)
