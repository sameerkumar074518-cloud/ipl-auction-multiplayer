"""Mega Retain, marquee limits and the Playing XI knockout."""
import app as A


def client(cid):
    return A.app.test_client(use_cookies=False), {"X-Client-Id": cid}


def test_mega_retain_slabs_limit_and_rtm():
    c, h = client("retain-test-1")
    c.post("/api/reset", json={"mode": "mega_retain"}, headers=h)
    gs = A.SOLO_GAMES[h["X-Client-Id"]]["game_state"]
    assert gs["phase"] == "retention"
    assert c.post("/api/retention/limit", json={"limit": 7}, headers=h).status_code == 400
    assert c.post("/api/retention/limit", json={"limit": 3}, headers=h).status_code == 200
    roster = sorted((p for p in gs["retention"]["rosters"]["RCB"] if p["is_capped"]), key=lambda p: -p["price"])
    four = [p["name"] for p in roster[:4]]
    r = c.post("/api/retention/select", json={"team": "RCB", "players": four}, headers=h)
    assert r.status_code == 400 and "more than 3" in r.get_json()["msg"]
    r = c.post("/api/retention/select", json={"team": "RCB", "players": four[:3]}, headers=h).get_json()
    assert sorted(p["price"] for p in r["summary"]["retained_players"]) == [1100, 1400, 1800]
    assert c.post("/api/retention/confirm", json={"team": "RCB"}, headers=h).status_code == 200
    assert c.post("/api/retention/finish", headers=h).status_code == 200
    assert gs["teams"]["RCB"]["budget"] == 13000 - 4300
    assert gs["rtm_cards_available"]["RCB"] == 3 and gs["rtm_used_capped"]["RCB"] == 3
    pool = {p["name"] for p in gs["players_pool"]}
    assert not pool & set(four[:3])
    assert all(t["total_players"] <= 3 for t in gs["teams"].values())


def test_marquee_limits():
    gs = A.create_fresh_game_state("mega")
    gs["marquee_rules"] = A.parse_marquee({"enabled": True, "cap_cr": 80})
    log = gs["auction_log_cards"]
    buy = lambda price: log.append({"team": "CSK", "status": "sold", "price": price})
    assert A.marquee_error(gs, "CSK", 2500) is None
    buy(2100)
    assert "only one" in A.marquee_error(gs, "CSK", 2025)
    gs["marquee_rules"]["cap"] = 3500
    assert "capped" in A.validate_bid_rules(gs, "CSK", {"is_overseas": False}, 1500)
    gs["marquee_rules"]["cap"] = 8000
    for _ in range(3):
        buy(1500)
    assert "only 4" in A.marquee_error(gs, "CSK", 1500)
    assert A.marquee_error(gs, "CSK", 1475) is None
    gs["marquee_rules"] = A.parse_marquee({"enabled": False})
    assert A.marquee_error(gs, "CSK", 2500) is None


def test_xi_from_squad_and_knockout():
    c, h = client("knockout-test-1")
    c.post("/api/reset", json={"mode": "mega"}, headers=h)
    gs = A.SOLO_GAMES[h["X-Client-Id"]]["game_state"]
    gs["user_team"] = "CSK"
    for n, team in enumerate(("CSK", "MI")):
        gs["teams"][team]["squad"] = [
            {"name": f"{team}{i}", "role": "WK-Batter" if i == 0 else "Bowler" if i < 7 else "Batter",
             "is_overseas": False, "price": 100 + n * 500} for i in range(16)]
    names = [f"CSK{i}" for i in range(11)]
    subs = [f"CSK{i}" for i in range(11, 16)]
    bad_sheet = {"xi": names[:10] + ["MI1"], "subs": subs}
    assert c.post("/api/post_auction/xi", json={"bat": bad_sheet, "bowl": bad_sheet}, headers=h).status_code == 400
    assert c.post("/api/post_auction/xi", json={"bat": {"xi": names, "subs": ["CSK1"] * 5}, "bowl": {"xi": names, "subs": subs}}, headers=h).status_code == 400
    good_sheet = {"xi": names, "subs": subs}
    assert c.post("/api/post_auction/xi", json={"bat": good_sheet, "bowl": good_sheet}, headers=h).get_json()["status"] == "ok"
    state = c.get("/api/post_auction/state", headers=h).get_json()
    assert state["teams"]["CSK"]["chosen"] and not state["teams"]["MI"]["chosen"]
    assert c.post("/api/post_auction/vote", json={"team": "MI"}, headers=h).status_code == 400   # solo
    assert c.post("/api/post_auction/knockout", json={}, headers=h).get_json()["winner"] == "MI"


def _full_squads(gs, teams):
    for n, team in enumerate(teams):
        gs["teams"][team]["squad"] = [
            {"name": f"{team}{i}", "role": "WK-Batter" if i == 0 else "Bowler" if i < 7 else "Batter",
             "is_overseas": False, "price": 100 + n * 50} for i in range(16)]


def test_bracket_rounds_byes_and_champion():
    c, h = client("bracket-test-1")
    c.post("/api/reset", json={"mode": "mega"}, headers=h)
    gs = A.SOLO_GAMES[h["X-Client-Id"]]["game_state"]
    gs["user_team"] = "CSK"
    _full_squads(gs, list(gs["teams"]))
    sheet = {"xi": [f"CSK{i}" for i in range(11)], "subs": [f"CSK{i}" for i in range(11, 16)]}
    assert c.post("/api/post_auction/xi", json={"bat": sheet, "bowl": sheet}, headers=h).status_code == 200
    d = c.post("/api/post_auction/knockout", json={"action": "draw"}, headers=h).get_json()
    first = d["bracket"]["rounds"][0]
    assert len(first) == 8 and sum(m["b"] is None for m in first) == 6
    names = [t for m in first for t in (m["a"], m["b"]) if t]
    assert sorted(names) == sorted(gs["teams"])
    for round_no in (1, 2, 3, 4):
        r = c.post("/api/post_auction/knockout", json={"action": "round", "round": round_no}, headers=h)
        assert r.status_code == 200
    d = r.get_json()
    assert d["bracket"]["champion"] == d["winner"] and d["winner"] in gs["teams"]
    assert all(m["why"] for rnd in d["bracket"]["rounds"] for m in rnd)
    assert c.post("/api/post_auction/knockout", json={"action": "round", "round": 4}, headers=h).status_code == 400
    c.post("/api/reset", json={"mode": "mega"}, headers=h)
    assert "bracket" not in gs


def test_room_vote_decides_a_match():
    host, guest = A.socketio.test_client(A.app), A.socketio.test_client(A.app)
    host.emit("create_room", {"mode": "mega", "team": "CSK", "name": "H"})
    rid = next(e["args"][0]["room_id"] for e in host.get_received() if e["name"] == "room_joined")
    guest.emit("join_room_event", {"room_id": rid, "team": "MI", "name": "G"})
    room = A.rooms[rid]
    gs = room["game_state"]
    _full_squads(gs, ["DC", "GT", "CSK", "MI"])
    sid = {v["team"]: k for k, v in room["participants"].items()}
    tok = {v["team"]: v["participant_token"] for v in room["participants"].values()}
    head = lambda t: {"X-Room-Id": rid, "X-Participant-Id": sid[t], "X-Participant-Token": tok[t]}
    c = A.app.test_client(use_cookies=False)
    for t in ("CSK", "MI"):
        sh = {"xi": [f"{t}{i}" for i in range(11)], "subs": [f"{t}{i}" for i in range(11, 16)]}
        assert c.post("/api/post_auction/xi", json={"bat": sh, "bowl": sh}, headers=head(t)).status_code == 200
    assert c.post("/api/post_auction/knockout", json={"action": "draw"}, headers=head("MI")).status_code == 403
    first = c.post("/api/post_auction/knockout", json={"action": "draw"},
                   headers=head("CSK")).get_json()["bracket"]["rounds"][0]
    match = next(m for m in first if "MI" not in (m["a"], m["b"]))
    underdog = match["b"]
    if "CSK" not in (match["a"], match["b"]):
        assert c.post("/api/post_auction/vote", json={"team": underdog}, headers=head("MI")).status_code == 200
        assert c.post("/api/post_auction/vote", json={"team": underdog}, headers=head("CSK")).status_code == 200
    else:
        underdog = next(t for t in (match["a"], match["b"]) if t != "CSK")
        assert c.post("/api/post_auction/vote", json={"team": underdog}, headers=head("CSK")).status_code == 400
        assert c.post("/api/post_auction/vote", json={"team": underdog}, headers=head("MI")).status_code == 200
    d = c.post("/api/post_auction/knockout", json={"action": "round", "method": "vote", "round": 1},
               headers=head("CSK")).get_json()
    assert underdog in [m["winner"] for m in d["bracket"]["rounds"][0]]
