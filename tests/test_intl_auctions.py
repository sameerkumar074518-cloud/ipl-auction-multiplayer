import csv
import os
import app as A


def test_intl_csv_datasets_and_ratings():
    expected_teams = {
        "odi": {"India", "New Zealand", "South Africa", "Australia", "England", "Sri Lanka", "Afghanistan", "Bangladesh", "West Indies", "Zimbabwe"},
        "test": {"South Africa", "Australia", "New Zealand", "India", "England", "West Indies", "Bangladesh", "Sri Lanka", "Zimbabwe", "Afghanistan"},
        "t20i": {"England", "India", "Australia", "New Zealand", "South Africa", "West Indies", "Bangladesh", "Sri Lanka", "Afghanistan", "Ireland"},
    }
    base_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    for fmt, teams in expected_teams.items():
        path = os.path.join(base_dir, f"{fmt}_players.csv")
        assert os.path.exists(path)
        with open(path, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 250
        assert {r["country"] for r in rows} == teams
        assert all(r["country"] != "Pakistan" for r in rows)
        for t in teams:
            assert sum(1 for r in rows if r["country"] == t) == 25
        marquee = [r for r in rows if r["set"] in ("M1", "M2")]
        assert len(marquee) == 20
        for r in rows:
            rating = int(r["rating"])
            assert 50 <= rating <= 99
            assert r["source_url"].startswith("https://")
            assert r["as_of"]


def test_intl_modes_rules_overseas_and_valuation():
    for mode, expected_teams in A.INTL_MODE_TEAMS.items():
        gs = A.create_fresh_game_state(mode)
        assert list(gs["teams"].keys()) == list(expected_teams)
        assert all(t["budget"] == 12000 for t in gs["teams"].values())
        assert all(v == 0 for v in gs["rtm_cards_available"].values())
        assert len(gs["players_pool"]) == 250
        rules = A.get_mode_rules(mode)
        assert (rules["min_squad"], rules["max_squad"], rules["max_overseas"], rules["max_xi_overseas"]) == (18, 25, 8, 4)

        # Overseas is dynamic per bidding team's country
        ind_player = next(p for p in gs["players_pool"] if p["country"] == "India")
        aus_player = next(p for p in gs["players_pool"] if p["country"] == "Australia")
        assert A.is_player_overseas_for(gs, "IND", ind_player) is False
        assert A.is_player_overseas_for(gs, "IND", aus_player) is True
        assert A.is_player_overseas_for(gs, "AUS", ind_player) is True
        assert A.is_player_overseas_for(gs, "AUS", aus_player) is False

        # anchor_price uses rating/format, not IPL real_prices.csv
        assert A.anchor_price(ind_player) >= ind_player["base_price"]


def test_intl_room_lobby_select_team_and_sim_disabled():
    c = A.app.test_client(use_cookies=False)
    r = c.get("/room/TEST99")
    assert r.status_code == 200

    host = A.socketio.test_client(A.app)
    guest = A.socketio.test_client(A.app)
    host.emit("create_room", {"name": "Host", "team": "IND", "mode": "intl_odi"})
    joined = [e["args"][0] for e in host.get_received() if e["name"] == "room_joined"][0]
    rid = joined["room_id"]
    assert joined["auction_mode"] == "intl_odi"
    assert set(joined["auction"]["teams"].keys()) == set(A.INTL_MODE_TEAMS["intl_odi"])

    guest.emit("join_room_event", {"room_id": rid, "name": "Guest", "team": "AUS"})
    guest.emit("select_team", {"team": "ENG"})
    upd = [e["args"][0] for e in guest.get_received() if e["name"] == "room_state_update"][-1]
    assert any(p["name"] == "Guest" and p["team"] == "ENG" for p in upd["participants"])

    # Season & knockout sim disabled in intl_* modes
    h = {"X-Client-Id": "intl-sim-check"}
    c.post("/api/reset", json={"mode": "intl_odi"}, headers=h)
    assert c.get("/api/league_sim", headers=h).status_code == 400
    assert c.post("/api/post_auction/knockout", json={}, headers=h).status_code == 400


def test_marquee_cap_and_rtm_limit_all_formats():
    # 1. Host RTM limit 0..5 in ODI and Mega
    host = A.socketio.test_client(A.app)
    for lim in (0, 2, 5):
        host.emit("create_room", {"name": "H", "team": "IND", "mode": "intl_odi", "rtm_limit": lim, "marquee": {"cap_cr": 75}})
        joined = [e["args"][0] for e in host.get_received() if e["name"] == "room_joined"][-1]
        gs = A.rooms[joined["room_id"]]["game_state"]
        assert gs["rtm_max_cards"] == lim
        assert all(v == lim for v in gs["rtm_cards_available"].values())
        assert gs["marquee_rules"]["enabled"] is True
        assert gs["marquee_rules"]["cap"] == 7500

    # 2. Marquee ₹75 Cr cap blocks bids once exceeded in ODI and IPL Mega
    for mode, team in (("intl_odi", "IND"), ("mega", "CSK")):
        gs = A.create_fresh_game_state(mode)
        gs["marquee_rules"] = A.parse_marquee({"cap_cr": 75})
        p1 = {"name": "Star 1", "set": "M1", "set_no": 1, "is_overseas": False, "base_price": 200, "country": "India"}
        gs["current_player"] = p1
        assert A.validate_bid_rules(gs, team, p1, 6000) is None
        gs["auction_log_cards"].append({"team": team, "price": 6000, "status": "sold", "player": p1})
        p2 = {"name": "Star 2", "set": "M1", "set_no": 1, "is_overseas": False, "base_price": 200, "country": "India"}
        gs["current_player"] = p2
        assert A.validate_bid_rules(gs, team, p2, 1500) is None  # 60 + 15 = 75 Cr OK
        err = A.validate_bid_rules(gs, team, p2, 1600)          # 60 + 16 = 76 Cr blocked
        assert err is not None and "75" in err

    # 3. National player in ODI has last_team set to country code for RTM
    gs_odi = A.create_fresh_game_state("intl_odi")
    gs_odi["rtm_cards_available"]["IND"] = 3
    ind_p = next(p for p in gs_odi["players_pool"] if p["country"] == "India")
    assert ind_p["stats"]["last_team"] == "IND"
    gs_odi["current_bid"] = 500
    assert A.rtm_allowed(gs_odi, "IND", ind_p) is True

