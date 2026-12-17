import json
import os
import app as A


def test_mini_2027_data_file_totals():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "ipl2027_mini.json")
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["meta"]["published_shortlist_count"] == 282
    assert data["meta"]["published_total_slots"] == 66
    assert data["meta"]["published_overseas_slots"] == 25
    teams = data["teams"]
    assert len(teams) == 10
    assert sum(t["open_slots"] for t in teams.values()) == 66
    assert sum(t["overseas_slots"] for t in teams.values()) == 25
    assert sum(t["purse_lakh"] for t in teams.values()) == 29795  # ₹297.95 Cr combined purse


def test_mini_2027_game_state_reuses_legacy_and_applies_purses():
    gs = A.create_fresh_game_state("mini_2027")
    assert gs["auction_mode"] == "mini_2027"
    assert gs["teams"]["LSG"]["budget"] == 4745
    assert gs["teams"]["GT"]["budget"] == 875
    assert 25 - gs["teams"]["MI"]["total_players"] == 9
    assert 8 - gs["teams"]["DC"]["overseas_count"] == 4


def test_mini_2027_loads_282_shortlist_in_set_order():
    gs = A.create_fresh_game_state("mini_2027")
    pool = gs["players_pool"]
    assert len(pool) == 282
    set_nos = [p["set_no"] for p in pool]
    assert set_nos == sorted(set_nos)
    assert set_nos[0] == 1 and set_nos[-1] == 39
    rules = A.get_mode_rules("mini_2027")
    assert rules["max_overseas_price_lakh"] == 1800
    assert rules["max_squad"] == 25
    assert rules["max_overseas"] == 8


def test_mini_2027_18cr_overseas_cap_human_and_ai():
    gs = A.create_fresh_game_state("mini_2027")
    os_player = {"id": 9901, "name": "OS Star", "is_overseas": True, "role": "Batter", "base_price": 200}
    ind_player = {"id": 9902, "name": "IND Star", "is_overseas": False, "role": "Batter", "base_price": 200}
    # Overseas bid > 1800L (18 Cr) rejected
    err = A.validate_bid_rules(gs, "LSG", os_player, 1825)
    assert err is not None and "18" in err
    # Overseas bid == 1800L allowed
    assert A.validate_bid_rules(gs, "LSG", os_player, 1800) is None
    # Indian player > 1800L allowed
    assert A.validate_bid_rules(gs, "LSG", ind_player, 2000) is None


def test_mini_2027_through_api_reset():
    c = A.app.test_client(use_cookies=False)
    h = {"X-Client-Id": "mini-2027-reset-1"}
    r = c.post("/api/reset", json={"mode": "mini_2027"}, headers=h)
    assert r.status_code == 200
    assert r.get_json()["mode"] == "mini_2027"
    gs = A.SOLO_GAMES["mini-2027-reset-1"]["game_state"]
    assert gs["auction_mode"] == "mini_2027"
    assert len(gs["players_pool"]) == 282


def test_mini_2027_retained_squads_invariants():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "ipl2027_mini.json")
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    short_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "ipl2027_shortlist.json")
    with open(short_path, "r", encoding="utf-8") as f:
        short_names = {p["name"].strip().lower() for p in json.load(f)["players"]}

    all_names = []
    for t, info in data["teams"].items():
        ret = info["retained"]
        assert len(ret) + info["open_slots"] <= 25
        for p in ret:
            all_names.append(p["name"].strip().lower())
    assert len(all_names) == 184
    assert len(set(all_names)) == 184
    assert len(set(all_names) & short_names) == 0


def test_mini_2027_full_headless_auction():
    orig_bypass = A.TIMER_BYPASS
    A.TIMER_BYPASS = True
    try:
        c = A.app.test_client(use_cookies=False)
        h = {"X-Client-Id": "mini2027-headless-1"}
        assert c.post("/api/reset", json={"mode": "mini_2027"}, headers=h).status_code == 200
        assert c.post("/api/set_team", json={"team": "CSK"}, headers=h).status_code == 200
        for _ in range(300):
            r = c.post("/api/start_player", headers=h).get_json()
            if r["status"] == "game_over":
                break
            idle = 0
            for _ in range(100):
                p = c.post("/api/poll", headers=h).get_json()
                idle = 0 if p.get("action") == "bid" else idle + 1
                if idle >= 6:
                    break
            c.post("/api/finalize", headers=h)
        gs = A.SOLO_GAMES["mini2027-headless-1"]["game_state"]
        seen = []
        for t, d in gs["teams"].items():
            assert d["budget"] >= 0
            assert d["total_players"] <= 25
            assert d["overseas_count"] <= 8
            seen.extend(s["name"] for s in d["squad"])
        assert len(seen) == len(set(seen))
    finally:
        A.TIMER_BYPASS = orig_bypass


def test_mini_2027_solo_and_room_start_no_retained_in_pool():
    # Solo via /api/reset
    c = A.app.test_client(use_cookies=False)
    h = {"X-Client-Id": "mini2027-room-check-1"}
    assert c.post("/api/reset", json={"mode": "mini_2027"}, headers=h).status_code == 200
    gs = A.SOLO_GAMES["mini2027-room-check-1"]["game_state"]
    assert gs["teams"]["MI"]["budget"] == 3260
    assert gs["teams"]["MI"]["total_players"] == 16
    assert len(gs["teams"]["MI"]["squad"]) == 16
    pool_names = {p["name"].strip().lower() for p in gs["players_pool"]}
    for t, d in gs["teams"].items():
        for r in d["squad"]:
            assert r["name"].strip().lower() not in pool_names

    # Multiplayer room
    s1 = A.socketio.test_client(A.app)
    s1.emit("create_room", {"name": "Host", "team": "CSK", "mode": "mini_2027"})
    rid = [e["args"][0] for e in s1.get_received() if e["name"] == "room_joined"][0]["room_id"]
    with A.rooms_lock:
        rgs = A.rooms[rid]["game_state"]
        assert rgs["auction_mode"] == "mini_2027"
        assert rgs["teams"]["CSK"]["budget"] == 2805
        assert len(rgs["teams"]["CSK"]["squad"]) == 19
    s1.disconnect()


def test_mini_2027_capped_uncapped_counts_and_stats_merge():
    gs = A.create_fresh_game_state("mini_2027")
    pool = gs["players_pool"]
    capped = sum(1 for p in pool if p["is_capped"])
    uncapped = sum(1 for p in pool if not p["is_capped"])
    assert capped == 76 and uncapped == 206


def test_mini_2027_generate_ai_valuations_all_282_players():
    gs = A.create_fresh_game_state("mini_2027")
    with A.app.app_context():
        for p in gs["players_pool"]:
            vals = A.generate_ai_valuations(p)
            assert isinstance(vals, dict) and len(vals) > 0


def test_mini_2027_retained_salaries_and_roles():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "ipl2027_mini.json")
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    expected_spent = {
        "CSK": 9995, "DC": 8500, "GT": 12125, "KKR": 8235, "LSG": 8255,
        "MI": 9740, "PBKS": 11140, "RCB": 11585, "RR": 10295, "SRH": 8985,
    }
    for team, exp in expected_spent.items():
        ret = data["teams"][team]["retained"]
        assert sum(p["price_lakh"] for p in ret) == exp
        for p in ret:
            assert p.get("role"), f"Missing role for {team} {p['name']}"
            assert p.get("country"), f"Missing country for {team} {p['name']}"
            assert "is_overseas" in p
