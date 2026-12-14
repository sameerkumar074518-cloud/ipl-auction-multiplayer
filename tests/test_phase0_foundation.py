import app as A


def test_health_endpoint_does_not_touch_game_state():
    before = len(A.SOLO_GAMES)
    client = A.app.test_client()
    r = client.get("/health")
    assert r.status_code == 200
    assert r.get_json() == {"status": "ok"}
    assert "ipl_client_id" not in r.headers.get("Set-Cookie", "")
    assert len(A.SOLO_GAMES) == before


def test_two_solo_clients_are_isolated():
    c1 = A.app.test_client()
    c2 = A.app.test_client()

    r1 = c1.post("/api/reset", json={"mode": "legacy", "user_team": "MI"})
    r2 = c2.post("/api/reset", json={"mode": "mega", "user_team": "CSK"})
    assert r1.status_code == 200 and r2.status_code == 200

    cid1 = c1.get_cookie("ipl_client_id").value
    cid2 = c2.get_cookie("ipl_client_id").value
    assert cid1 != cid2
    assert A.SOLO_GAMES[cid1]["game_state"] is not A.SOLO_GAMES[cid2]["game_state"]
    assert A.SOLO_GAMES[cid1]["holder"] is not A.SOLO_GAMES[cid2]["holder"]

    # Start a player in c1 only; c2 must remain untouched
    p1 = c1.post("/api/start_player").get_json()
    assert p1["status"] == "active"
    assert A.SOLO_GAMES[cid1]["game_state"].get("current_player") is not None
    assert A.SOLO_GAMES[cid2]["game_state"].get("current_player") is None

    # Pass in c1; c2's state remains untouched
    up = c1.post("/api/user_pass")
    assert up.status_code == 200
    assert A.SOLO_GAMES[cid2]["game_state"].get("current_player") is None


def test_mode_rules_characterization():
    # Legacy & Mega keep existing increments and tiered reserve
    assert A.get_increment(50, "legacy") == 10
    assert A.get_increment(200, "legacy") == 25
    assert A.get_increment(500, "legacy") == 50
    assert A.get_increment(1000, "mega") == 25
    assert A.get_increment(50, "mega") == 5
    assert A.get_mode_rules("mega")["reserve_per_slot"] == 30

    assert A._reserve_multiplier(0) == 25
    assert A._reserve_multiplier(5) == 50
    assert A._reserve_multiplier(10) == 30

    # Mini 2027 uses reference increments and flat 30L reserve
    assert A.get_increment(50, "mini_2027") == 5
    assert A.get_increment(100, "mini_2027") == 10
    assert A.get_increment(200, "mini_2027") == 20
    assert A.get_increment(500, "mini_2027") == 25
    assert A.get_mode_rules("mini_2027")["reserve_per_slot"] == 30
    assert A.get_mode_rules("mini_2027")["min_squad"] == 18
    assert A.get_mode_rules("mini_2027")["max_squad"] == 25
    assert A.get_mode_rules("mini_2027")["max_overseas"] == 8


def test_lazy_solo_creation():
    before = len(A.SOLO_GAMES)
    c = A.app.test_client()
    assert c.get("/").status_code == 200
    assert c.get("/health").status_code == 200
    assert c.get("/api/init").status_code == 200
    assert len(A.SOLO_GAMES) == before


def test_header_only_isolation_without_cookies():
    c = A.app.test_client(use_cookies=False)
    h1 = {"X-Client-Id": "header-client-alpha-1"}
    h2 = {"X-Client-Id": "header-client-beta-2"}
    assert c.post("/api/reset", json={"mode": "legacy", "user_team": "MI"}, headers=h1).status_code == 200
    assert c.post("/api/reset", json={"mode": "mega", "user_team": "CSK"}, headers=h2).status_code == 200
    assert c.post("/api/start_player", headers=h1).status_code == 200
    assert A.SOLO_GAMES["header-client-alpha-1"]["game_state"].get("current_player") is not None
    assert A.SOLO_GAMES["header-client-beta-2"]["game_state"].get("current_player") is None


def test_returning_visitor_gets_existing_game_on_init():
    c = A.app.test_client(use_cookies=False)
    h = {"X-Client-Id": "returning-visitor-1"}
    assert c.post("/api/reset", json={"mode": "mega", "user_team": "MI"}, headers=h).status_code == 200
    assert c.post("/api/start_player", headers=h).status_code == 200
    r = c.get("/api/init", headers=h)
    assert r.status_code == 200
    data = r.get_json()
    assert data["teams"]["CSK"]["budget"] == 13000


def test_spam_cannot_evict_active_game_and_hits_ip_limit():
    c = A.app.test_client(use_cookies=False)
    active_id = "active-visitor-stay-1"
    assert c.post("/api/reset", json={"mode": "legacy", "user_team": "MI"}, headers={"X-Client-Id": active_id}).status_code == 200
    # Spam random X-Client-Id values from the same IP; should hit 429 and never evict active_id
    statuses = []
    for i in range(A.SOLO_IP_LIMIT + 2):
        r = c.post("/api/reset", json={"mode": "legacy", "user_team": "CSK"}, headers={"X-Client-Id": f"spam-client-{i:04d}"})
        statuses.append(r.status_code)
    assert 429 in statuses
    assert active_id in A.SOLO_GAMES
    A._SOLO_IP_CREATES.clear()


def test_reset_mega_and_mini_keeps_default_game_state_unchanged():
    c = A.app.test_client(use_cookies=False)
    h = {"X-Client-Id": "reset-iso-visitor-1"}
    orig_mode = A.default_game_state.get("auction_mode", "legacy")
    assert c.post("/api/reset", json={"mode": "mega"}, headers=h).status_code == 200
    assert A.SOLO_GAMES["reset-iso-visitor-1"]["game_state"]["auction_mode"] == "mega"
    assert A.default_game_state["auction_mode"] == orig_mode
    assert c.post("/api/reset", json={"mode": "mini"}, headers=h).status_code == 200
    assert A.SOLO_GAMES["reset-iso-visitor-1"]["game_state"]["auction_mode"] == "mini"
    assert A.default_game_state["auction_mode"] == orig_mode


def test_rtm_ai_decide_requires_budget_plus_increment():
    c = A.app.test_client(use_cookies=False)
    h = {"X-Client-Id": "rtm-budget-visitor-1"}
    assert c.post("/api/reset", json={"mode": "mega"}, headers=h).status_code == 200
    gs = A.SOLO_GAMES["rtm-budget-visitor-1"]["game_state"]
    gs["teams"]["KKR"]["budget"] = 178
    gs["rtm_in_progress"] = True
    gs["rtm_eligible_team"] = "KKR"
    gs["current_bid"] = 170
    gs["current_bidder"] = "MI"
    gs["rtm_highest_bidder"] = "MI"
    gs["rtm_original_price"] = 170
    gs["current_player"] = {"id": 999, "name": "Test Player", "country": "India", "role": "Batter", "is_overseas": False, "is_capped": True, "base_price": 100}
    r = c.post("/api/rtm_ai_decide", headers=h)
    assert r.status_code == 200
    assert r.get_json()["status"] == "completed"
    assert gs["teams"]["KKR"]["budget"] == 178
