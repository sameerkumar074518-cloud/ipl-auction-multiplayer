import app as A


def test_legends_league_15_franchises_and_rules():
    c = A.app.test_client(use_cookies=False)
    h = {"X-Client-Id": "legends-visitor-1"}
    r = c.post("/api/reset", json={"mode": "legends"}, headers=h)
    assert r.status_code == 200
    gs = A.SOLO_GAMES["legends-visitor-1"]["game_state"]
    assert gs["auction_mode"] == "legends"
    assert len(gs["teams"]) == 15
    for dt in ("DCH", "PWI", "KTK", "GL", "RPS"):
        assert dt in gs["teams"]
    for t, d in gs["teams"].items():
        assert d["budget"] == 13000
    assert all(v == 0 for v in gs["rtm_cards_available"].values())

    rules = A.get_mode_rules("legends")
    assert rules["min_squad"] == 15
    assert rules["max_squad"] == 20
    assert rules["max_xi_overseas"] == 6

    # 6 overseas in XI allowed in legends mode (_rate_xi)
    xi = [{"name": f"P{i}", "role": "WK-Batter" if i == 0 else ("Bowler" if i >= 6 else "Batter"), "is_overseas": i < 6} for i in range(11)]
    tok = A._current_game_state.set(gs)
    try:
        rx = A._rate_xi(xi)
    finally:
        A._current_game_state.reset(tok)
    assert rx["valid"] is True
