import os
import sys
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as A


def test_rebid_player_host_only_resets_bid_and_timer():
    host = A.socketio.test_client(A.app)
    guest = A.socketio.test_client(A.app)
    host.emit("create_room", {"name": "Host", "team": "CSK", "mode": "mega"})
    joined = [m for m in host.get_received() if m["name"] == "room_joined"][0]["args"][0]
    rid = joined["room_id"]

    guest.emit("join_room_event", {"room_id": rid, "name": "Guest", "team": "MI"})
    room = A.rooms[rid]
    gs = room["game_state"]
    gs["current_player"] = {"name": "Rebid Star", "role": "Batter", "is_overseas": False, "base_price": 200}
    gs["current_bid"] = 500
    gs["current_bidder"] = "MI"
    gs["_passed_teams"] = {"RCB"}
    gs["_ai_withdrawn"] = {"KKR"}

    # Non-host rejected
    guest.get_received()
    guest.emit("rebid_player", {"room_id": rid})
    errs = [m for m in guest.get_received() if m["name"] == "room_error"]
    assert errs
    assert gs["current_bid"] == 500

    # Host resets bidding
    host.emit("rebid_player", {"room_id": rid})
    assert gs["current_bid"] == 200
    assert gs["current_bidder"] is None
    assert gs["_passed_teams"] == set()
    assert gs["_ai_withdrawn"] == set()


def test_end_auction_host_only_ends_room():
    host = A.socketio.test_client(A.app)
    guest = A.socketio.test_client(A.app)
    host.emit("create_room", {"name": "Host", "team": "CSK", "mode": "mega"})
    joined = [m for m in host.get_received() if m["name"] == "room_joined"][0]["args"][0]
    rid = joined["room_id"]

    guest.emit("join_room_event", {"room_id": rid, "name": "Guest", "team": "MI"})
    room = A.rooms[rid]
    gs = room["game_state"]

    # Non-host rejected
    guest.get_received()
    guest.emit("end_auction", {"room_id": rid})
    assert [m for m in guest.get_received() if m["name"] == "room_error"]
    assert gs.get("auction_finished") is not True

    # Host ends auction
    host.emit("end_auction", {"room_id": rid})
    assert gs.get("auction_finished") is True
    assert gs["current_player"] is None
    assert room["timer_running"] is False


def test_coach_tips_toggle_on_and_off():
    host = A.socketio.test_client(A.app)
    host.emit("create_room", {"name": "Host", "team": "CSK", "mode": "mega"})
    joined = [m for m in host.get_received() if m["name"] == "room_joined"][0]["args"][0]
    rid = joined["room_id"]
    room = A.rooms[rid]

    # Default on -> coach_tips populated for human team CSK
    payload_on = A.serialize_room_state(room)
    assert "CSK" in payload_on["auction"]["coach_tips"]

    # Turn off -> coach_tips empty
    host.emit("update_room_settings", {"room_id": rid, "settings": {"coach_tips": False}})
    payload_off = A.serialize_room_state(room)
    assert payload_off["auction"]["coach_tips"] == {}

