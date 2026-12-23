import app as A


def _squad_18(prefix="P"):
    return [
        {"name": f"{prefix}{i}",
         "role": "WK-Batter" if i == 0 else ("Bowler" if i >= 6 and i < 12 else "Batter"),
         "is_overseas": i < 4,
         "price": 100}
        for i in range(18)
    ]


def test_post_auction_xi_validation_and_rating():
    c = A.app.test_client(use_cookies=False)
    h = {"X-Client-Id": "phase4-xi-1"}
    c.post("/api/reset", json={"mode": "mega"}, headers=h)
    gs = A.SOLO_GAMES[h["X-Client-Id"]]["game_state"]
    gs["user_team"] = "CSK"
    gs["teams"]["CSK"]["squad"] = _squad_18("P")

    sheet = {"xi": [f"P{i}" for i in range(11)], "subs": [f"P{i}" for i in range(11, 16)]}
    r = c.post("/api/post_auction/xi", json={"team": "CSK", "bat": sheet, "bowl": sheet}, headers=h)
    assert r.status_code == 200
    assert r.get_json()["status"] == "ok"

    # Too many overseas (> 4) in XI -> rejected by _sheet_ok
    gs["teams"]["CSK"]["squad"][4]["is_overseas"] = True
    bad_xi = {"xi": [f"P{i}" for i in range(11)], "subs": [f"P{i}" for i in range(11, 16)]}
    r_bad = c.post("/api/post_auction/xi", json={"team": "CSK", "bat": bad_xi, "bowl": bad_xi}, headers=h)
    assert r_bad.status_code == 400
    assert "overseas" in r_bad.get_json()["msg"].lower()


def test_post_auction_knockout_solo():
    c = A.app.test_client(use_cookies=False)
    h = {"X-Client-Id": "phase4-ko-1"}
    c.post("/api/reset", json={"mode": "mega"}, headers=h)
    gs = A.SOLO_GAMES[h["X-Client-Id"]]["game_state"]
    gs["user_team"] = "CSK"
    for t in gs["teams"]:
        gs["teams"][t]["squad"] = _squad_18(t)
    sheet = {"xi": [f"CSK{i}" for i in range(11)], "subs": [f"CSK{i}" for i in range(11, 16)]}
    assert c.post("/api/post_auction/xi", json={"team": "CSK", "bat": sheet, "bowl": sheet}, headers=h).status_code == 200
    r = c.post("/api/post_auction/knockout", json={}, headers=h)
    assert r.status_code == 200
    d = r.get_json()
    assert d["winner"] in gs["teams"]
    assert "why_won" in d
