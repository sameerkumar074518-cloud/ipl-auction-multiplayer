import app as A


def test_browse_page_and_public_rooms_api():
    c = A.app.test_client()
    assert c.get("/browse").status_code == 200
    r = c.get("/api/public_rooms")
    assert r.status_code == 200
    assert "rooms" in r.get_json()


def test_quick_match_creates_and_joins_busiest_room():
    c = A.app.test_client()
    r1 = c.post("/api/quick_match", json={"mode": "mega"}).get_json()
    assert r1["status"] == "created"
    rid = r1["room_id"]
    assert r1["auto_start_at"] is not None

    r2 = c.post("/api/quick_match", json={"mode": "mega"}).get_json()
    assert r2["status"] == "joined"
    assert r2["room_id"] == rid


def test_mid_auction_ai_takeover_preserves_purse_and_squad():
    s1 = A.socketio.test_client(A.app)
    s2 = A.socketio.test_client(A.app)
    try:
        s1.emit("create_room", {"name": "Host", "team": "CSK", "mode": "mega", "public": True})
        rid = [e["args"][0] for e in s1.get_received() if e["name"] == "room_joined"][0]["room_id"]
        with A.rooms_lock:
            gs = A.rooms[rid]["game_state"]
            gs["auction_started"] = True
            gs["teams"]["MI"]["budget"] = 9500
            gs["teams"]["MI"]["squad"].append({"name": "Bought Star", "price": 2500, "role": "Batter", "is_overseas": False})
            gs["teams"]["MI"]["total_players"] = 1

        s2.emit("join_room_event", {"room_id": rid, "name": "Joiner", "team": "MI"})
        joined = [e["args"][0] for e in s2.get_received() if e["name"] == "room_joined"][0]
        assert joined["room_id"] == rid
        with A.rooms_lock:
            gs = A.rooms[rid]["game_state"]
            assert gs["teams"]["MI"]["budget"] == 9500
            assert len(gs["teams"]["MI"]["squad"]) == 1
            assert "MI" in A.get_human_teams(gs)
    finally:
        s1.disconnect()
        s2.disconnect()
