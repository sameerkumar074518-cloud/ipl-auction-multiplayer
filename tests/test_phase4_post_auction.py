import app as A


def test_post_auction_xi_validation_and_rating():
    c = A.app.test_client(use_cookies=False)
    h = {"X-Client-Id": "phase4-xi-1"}
    xi = [
        {"name": f"P{i}", "role": "WK-Batter" if i == 0 else ("Bowler" if i >= 6 else "Batter"), "is_overseas": i < 4}
        for i in range(11)
    ]
    r = c.post("/api/post_auction/xi", json={"team": "CSK", "xi": xi, "impact_player": {"name": "Imp"}}, headers=h)
    assert r.status_code == 200
    d = r.get_json()
    assert d["valid"] is True
    assert d["breakdown"]["overall"] > 0
    assert "explanation" in d

    # Too many overseas (> 4) -> invalid
    xi_bad = [dict(p, is_overseas=(i < 5)) for i, p in enumerate(xi)]
    r_bad = c.post("/api/post_auction/xi", json={"team": "CSK", "xi": xi_bad}, headers=h).get_json()
    assert r_bad["valid"] is False
    assert any("overseas" in w.lower() for w in r_bad["warnings"])


def test_post_auction_knockout_solo():
    c = A.app.test_client(use_cookies=False)
    h = {"X-Client-Id": "phase4-ko-1"}
    r = c.post("/api/post_auction/knockout", json={}, headers=h)
    assert r.status_code == 200
    d = r.get_json()
    assert d["winner"] in A.create_fresh_game_state("legacy")["teams"]
    assert "why_won" in d
