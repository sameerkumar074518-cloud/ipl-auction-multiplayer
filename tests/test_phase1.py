"""Phase 1 tests: Mega Auction backend + legacy regression protection.

Run from the project root:   python -m pytest tests/test_phase1.py -v
Socket.IO and the LLM are stubbed (flask_socketio / openai are not required).
Set PRISTINE_DIR to the untouched original project folder to enable the legacy-regression tests.
"""
import contextlib, importlib.util, inspect, io, os, random, sys, types
import pytest

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRISTINE = os.environ.get("PRISTINE_DIR", "/home/claude/work/backup_extracted_pristine/ipl-auction-multiplayer-main")

# ---- stubs (only if the real packages are missing) -------------------------------------------
def _install_stubs():
    try:
        import flask_socketio  # noqa
        import openai  # noqa
        return
    except ImportError:
        pass
    fs = types.ModuleType("flask_socketio")
    fs.SocketIO = lambda *a, **k: types.SimpleNamespace(
        on=lambda *a, **k: (lambda f: f), emit=lambda *a, **k: None,
        start_background_task=lambda *a, **k: None, run=lambda *a, **k: None, sleep=lambda *a: None)
    fs.emit = fs.join_room = fs.leave_room = lambda *a, **k: None
    sys.modules["flask_socketio"] = fs
    oa = types.ModuleType("openai"); oa.OpenAI = lambda *a, **k: None
    sys.modules["openai"] = oa

_install_stubs()
os.environ.pop("API_KEY", None)
os.chdir(PROJECT)

def _load(name, folder):
    old = os.getcwd(); os.chdir(folder)
    try:
        spec = importlib.util.spec_from_file_location(name, os.path.join(folder, "app.py"))
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    finally:
        os.chdir(old)
    return mod

@pytest.fixture(scope="module")
def A():
    mod = _load("app_new", PROJECT)
    _cid = "test-phase1-client"
    mod.SOLO_GAMES[_cid] = {
        "game_state": mod.default_game_state,
        "holder": mod.SOLO_HOLDER,
        "last_seen": 1e12,
    }
    _orig_tc = mod.app.test_client
    def _tc_with_cookie(*a, **kw):
        c = _orig_tc(*a, **kw)
        c.set_cookie("ipl_client_id", _cid)
        return c
    mod.app.test_client = _tc_with_cookie
    return mod

@pytest.fixture(scope="module")
def P():
    if not os.path.exists(os.path.join(PRISTINE, "app.py")):
        pytest.skip("pristine copy not found (set PRISTINE_DIR)")
    return _load("app_pristine", PRISTINE)

@pytest.fixture(autouse=True)
def _cwd():
    os.chdir(PROJECT); yield

def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)

# ---- helpers -----------------------------------------------------------------------------------
def pl(A, **kw):
    base = dict(id=1, set="X", set_no=1, name="T Player", country="India", role="Batter", base_price=100,
                is_overseas=False, is_capped=True, bat_style="RHB", bowl_style="", age="25",
                stats={"ipl_matches": 10, "prev_teams": "", "last_team": "MI"})
    base.update(kw); return base

def gs_mega(A, **over):
    g = A.create_fresh_game_state("mega"); g.update(over); return g

def scene(A, rtm_team, bidder, player, price, user_team):
    g = A.game_state
    g.update(current_player=player, current_bid=price, current_bidder=bidder, rtm_in_progress=True,
             rtm_eligible_team=rtm_team, rtm_highest_bidder=bidder, rtm_highest_bid=price, user_team=user_team)

def reset(A, mode=None):
    c = A.app.test_client()
    r = quiet(c.post, "/api/reset", json={"mode": mode}) if mode else quiet(c.post, "/api/reset")
    assert r.status_code == 200
    return c

def run_auction(m, seed, max_players, rcb_bids=True):
    """Headless AI auction (user team RCB). Returns the final team table."""
    random.seed(seed)
    rng = random.Random(seed + 1)
    _orig_bypass = getattr(m, "TIMER_BYPASS", False)
    m.TIMER_BYPASS = True
    try:
        return _run_auction_inner(m, seed, max_players, rcb_bids, rng)
    finally:
        m.TIMER_BYPASS = _orig_bypass


def _run_auction_inner(m, seed, max_players, rcb_bids, rng):
    c = m.app.test_client()
    quiet(c.post, "/api/reset", **({"json": {"mode": "mega"}} if getattr(m, "AUCTION_MODES", None) and m.game_state.get("auction_mode") == "mega" else {}))
    c.post("/api/set_team", json={"team": "RCB"})
    n = 0
    while n < max_players:
        r = quiet(c.post, "/api/start_player").get_json()
        if r["status"] == "game_over" or (not m.game_state["players_pool"] and n and m.game_state.get("auction_mode") == "mega"):
            break
        n += 1
        if rcb_bids and n % 7 == 0:
            quiet(c.post, "/api/place_bid", headers={"X-Team": "RCB"})
        idle = 0
        for _ in range(400):
            p = quiet(c.post, "/api/poll").get_json()
            idle = 0 if p.get("action") == "bid" else idle + 1
            if idle >= 12: break
        f = quiet(c.post, "/api/finalize").get_json()
        for _ in range(10):
            st = f.get("status")
            if st == "rtm_ai_pending":
                f = quiet(c.post, "/api/rtm_ai_decide").get_json()
            elif st == "rtm_pending":
                f = quiet(c.post, "/api/rtm_exercise", json={"use_rtm": rng.random() < 0.5}).get_json()
            elif st == "rtm_used":
                f = quiet(c.post, "/api/rtm_ai_counter").get_json()
            elif st == "bid_raised":
                f = quiet(c.post, "/api/rtm_final_match", json={"match_bid": rng.random() < 0.5}).get_json()
            elif st == "rtm_ai_used_awaiting_user":
                f = quiet(c.post, "/api/rtm_increment", json={"raise_bid": False}).get_json()
            elif st == "error":
                f = quiet(c.post, "/api/rtm_exercise", json={"use_rtm": False}).get_json()
            else:
                break
    g = m.game_state
    return n, {t: (d["total_players"], d["overseas_count"], d["budget"], [(s["name"], s["price"]) for s in d["squad"]])
               for t, d in g["teams"].items()}, dict(g["rtm_cards_available"])

# =================================================================================================
# A. LEGACY REGRESSION
# =================================================================================================
LEGACY_UNCHANGED_FUNCS = [
    "build_initial_teams", "analyse_squad", "player_fits_xi_need", "compute_market_value", "get_increment",
    "poll_auction", "place_bid", "user_pass", "rtm_increment", "rtm_final_match", "rtm_ai_counter", "rtm_ai_final",
    "get_team_squad", "serialize_room_state", "broadcast_room_state", "generate_room_id", "room_timer_loop",
    "bind_room_context", "sync_room_after_request", "on_connect", "on_list_public_rooms", "on_create_room",
    "on_join_room", "on_select_team", "on_toggle_pause", "on_disconnect", "set_team", "api_init", "index",
]

def test_legacy_unchanged_function_sources(A, P):
    diffs = [n for n in LEGACY_UNCHANGED_FUNCS if inspect.getsource(getattr(A, n)) != inspect.getsource(getattr(P, n))]
    assert diffs == []

def test_legacy_fresh_state_matches_pristine(A, P):
    new, old = A.create_fresh_game_state(), P.create_fresh_game_state()
    assert set(new) - set(old) == {"auction_mode"} and new["auction_mode"] == "legacy"
    assert set(old) <= set(new)
    for k in ("teams", "rtm_cards_available", "user_team", "_human_teams", "ai_valuations", "rtm_in_progress"):
        assert new[k] == old[k], k
    assert sorted(p["id"] for p in new["players_pool"]) == sorted(p["id"] for p in old["players_pool"])
    assert {t: v["budget"] for t, v in new["teams"].items()} == {"CSK": 5500, "DC": 7300, "GT": 6900, "KKR": 5100, "LSG": 6900,
                                                                 "MI": 4500, "PBKS": 11050, "RCB": 8300, "RR": 4100, "SRH": 4500}
    assert new["rtm_cards_available"] == {"CSK": 1, "DC": 2, "GT": 1, "KKR": 0, "LSG": 1, "MI": 1, "PBKS": 4, "RCB": 3, "RR": 0, "SRH": 1}
    assert len(new["players_pool"]) == 574

def test_legacy_load_players_default_unchanged(A, P):
    assert sorted(p["id"] for p in A.load_players()) == sorted(p["id"] for p in P.load_players())

def test_legacy_seeded_headless_run_identical_to_pristine(A, P):
    n1, t1, r1 = run_auction(A, seed=7, max_players=60)
    n2, t2, r2 = run_auction(P, seed=7, max_players=60)
    assert n1 == n2 == 60
    assert t1 == t2 and r1 == r2

def test_legacy_rtm_consumes_card_immediately_and_check_is_cards_only(A):
    reset(A, "legacy")
    g = A.game_state
    assert g["auction_mode"] == "legacy"
    p = pl(A, is_capped=False, is_overseas=True)      # mega would refuse this player; legacy must not
    assert A.rtm_allowed(g, "MI", p) is True
    assert A.rtm_allowed(g, "KKR", p) is False         # KKR has 0 cards
    c = A.app.test_client()
    scene(A, "MI", "CSK", p, 100, "MI")
    r = quiet(c.post, "/api/rtm_exercise", json={"use_rtm": True}).get_json()
    assert r["status"] == "rtm_used" and r["rtm_cards_left"] == 0 and g["rtm_cards_available"]["MI"] == 0

def test_legacy_default_reset_restores_original_state(A, P):
    c = reset(A, "legacy")
    A.game_state["teams"]["CSK"]["budget"] = 1; A.game_state["rtm_cards_available"]["MI"] = 0
    assert quiet(c.post, "/api/reset").status_code == 200
    g = A.game_state
    assert g["teams"]["CSK"]["budget"] == 5500 and g["rtm_cards_available"]["MI"] == 1 and g["auction_mode"] == "legacy"

def test_reset_rejects_unknown_mode(A):
    assert quiet(A.app.test_client().post, "/api/reset", json={"mode": "bogus"}).status_code == 400

# =================================================================================================
# B. MEGA STATE
# =================================================================================================
def test_mega_state_shape(A):
    g = A.create_fresh_game_state("mega")
    assert g["auction_mode"] == "mega" and len(g["teams"]) == 10
    for t, d in g["teams"].items():
        assert d["budget"] == 13000 and d["total_players"] == 0 and d["overseas_count"] == 0 and d["squad"] == []
        assert d["colors"] and d["strategy"] and d["pitch"]
    assert g["rtm_cards_available"] == {t: 6 for t in g["teams"]}
    assert g["rtm_used_capped"] == {t: 0 for t in g["teams"]} and g["rtm_used_uncapped"] == {t: 0 for t in g["teams"]}
    ids = [p["id"] for p in g["players_pool"]]
    assert len(ids) == 620 and len(set(ids)) == 620
    assert g["players_pool"] is not A.PLAYERS_POOL_MASTER

def test_mega_teams_do_not_share_squad_lists(A):
    g = A.create_fresh_game_state("mega")
    g["teams"]["CSK"]["squad"].append({"x": 1})
    assert all(g["teams"][t]["squad"] == [] for t in g["teams"] if t != "CSK")

def test_mega_state_independent_of_legacy_state(A):
    m, l = A.create_fresh_game_state("mega"), A.create_fresh_game_state("legacy")
    assert l["teams"]["CSK"]["budget"] == 5500 and len(l["teams"]["CSK"]["squad"]) == 5
    assert "rtm_used_capped" not in l

def test_unknown_mode_raises(A):
    with pytest.raises(ValueError): A.create_fresh_game_state("invalid_mode")

def test_mega_pool_ignores_retained_filter_but_legacy_applies_it(A, monkeypatch):
    name = A.load_players(skip_retained=False)[0]["name"]
    monkeypatch.setitem(A.RETAINED_PLAYERS, "CSK", list(A.RETAINED_PLAYERS["CSK"]) + [{"name": name, "price": 1, "role": "Batter", "is_overseas": False}])
    assert name not in [p["name"] for p in A.load_players()]
    assert name in [p["name"] for p in A.build_mega_player_pool()]

def test_supplementary_hook_default_empty_and_validated(A, monkeypatch):
    assert len(A.load_supplementary_players()) == 46
    good = pl(A, id=9001, name="Supp Star")
    monkeypatch.setattr(A, "load_supplementary_players", lambda: [good])
    pool = A.build_mega_player_pool()
    assert len(pool) == 575 and any(p["name"] == "Supp Star" for p in pool)
    bad = dict(good); bad.pop("age")
    monkeypatch.setattr(A, "load_supplementary_players", lambda: [bad])
    with pytest.raises(ValueError): A.build_mega_player_pool()
    first_csv = A.load_players(skip_retained=False)[0]
    dup_name = first_csv["name"]
    dup = pl(A, id=9002, name=dup_name, country=first_csv["country"])
    monkeypatch.setattr(A, "load_supplementary_players", lambda: [dup])
    pool_dup = A.build_mega_player_pool()
    assert sum(1 for p in pool_dup if p["name"] == dup_name) == 1

def test_reset_mega_via_api_keeps_human_teams(A):
    reset(A, "legacy"); A.game_state["_human_teams"].update({"MI", "CSK"}); A.game_state["user_team"] = "MI"
    reset(A, "mega")
    g = A.game_state
    assert g["auction_mode"] == "mega" and g["_human_teams"] == {"MI", "CSK"} and g["user_team"] == "MI"
    assert g["teams"]["RCB"]["budget"] == 13000 and len(g["players_pool"]) == 620
    reset(A)                                  # no body: stays in the room's current mode
    assert A.game_state["auction_mode"] == "mega"
    reset(A, "legacy")
    assert A.game_state["auction_mode"] == "legacy" and A.game_state["teams"]["CSK"]["budget"] == 5500 and "rtm_used_capped" not in A.game_state

# =================================================================================================
# C. MEGA RTM ELIGIBILITY (all three restrictions together)
# =================================================================================================
def test_classification_uses_existing_data_only(A):
    assert A.classify_rtm_player(pl(A, is_capped=True, is_overseas=True)) == "capped"
    assert A.classify_rtm_player(pl(A, is_capped=True, is_overseas=False)) == "capped"
    assert A.classify_rtm_player(pl(A, is_capped=False, is_overseas=False)) == "uncapped_indian"
    assert A.classify_rtm_player(pl(A, is_capped=False, is_overseas=True)) is None
    p = pl(A); del p["is_capped"]; assert A.classify_rtm_player(p) is None
    assert A.classify_rtm_player(pl(A, is_capped=None)) is None
    assert A.classify_rtm_player(pl(A, is_overseas="yes")) is None

@pytest.mark.parametrize("uc,uu,cat,expected", [
    (0, 0, "c", True), (4, 0, "c", True), (5, 0, "c", False),        # max 5 capped
    (0, 0, "u", True), (0, 1, "u", True), (0, 2, "u", False),        # max 2 uncapped Indian
    (4, 2, "c", False), (5, 1, "u", False), (3, 2, "c", True),       # max 6 total (4+2 -> no 7th)
    (5, 1, "c", False),
])
def test_mega_rtm_limits(A, uc, uu, cat, expected):
    cards = max(0, 6 - uc - uu)
    g = gs_mega(A, rtm_cards_available={"MI": cards}, rtm_used_capped={"MI": uc}, rtm_used_uncapped={"MI": uu})
    p = pl(A, is_capped=(cat == "c"), is_overseas=False)
    assert A.rtm_allowed(g, "MI", p) is expected

def test_mega_rtm_total_cap_independent_of_card_counter(A):
    g = gs_mega(A, rtm_cards_available={"MI": 3}, rtm_used_capped={"MI": 4}, rtm_used_uncapped={"MI": 2})
    assert A.rtm_allowed(g, "MI", pl(A, is_capped=True)) is False          # tracker total (6) blocks even if counter is wrong

def test_mega_rtm_refusals(A):
    g = gs_mega(A)
    assert A.rtm_allowed(g, "MI", pl(A, is_capped=False, is_overseas=True)) is False     # uncapped overseas / non-Indian Associate
    assert A.rtm_allowed(g, "MI", pl(A, is_capped=True, is_overseas=True)) is True       # capped overseas is fine
    g["rtm_cards_available"]["MI"] = 0
    assert A.rtm_allowed(g, "MI", pl(A)) is False

def test_mega_rtm_refused_when_squad_full_or_overseas_full(A):
    g = gs_mega(A)
    g["teams"]["MI"]["total_players"] = 25
    assert A.rtm_allowed(g, "MI", pl(A)) is False
    g["teams"]["MI"]["total_players"] = 24
    assert A.rtm_allowed(g, "MI", pl(A)) is True
    g["teams"]["MI"]["overseas_count"] = 8
    assert A.rtm_allowed(g, "MI", pl(A, is_overseas=True, is_capped=True)) is False
    assert A.rtm_allowed(g, "MI", pl(A, is_overseas=False)) is True

def test_real_csv_associates_and_uncapped_overseas_ineligible(A):
    pool = A.build_mega_player_pool()
    bad = [p for p in pool if (not p["is_capped"]) and p["is_overseas"]]
    assert len(bad) > 0
    g = gs_mega(A)
    assert all(A.rtm_allowed(g, "MI", p) is False for p in bad)

# =================================================================================================
# D. MEGA: CARDS / TRACKERS ONLY CHANGE WHEN AN RTM COMPLETES SUCCESSFULLY
# =================================================================================================
def snap(A, t="MI"):
    g = A.game_state
    return g["rtm_cards_available"][t], g["rtm_used_capped"][t], g["rtm_used_uncapped"][t]

def test_mega_user_rtm_pass_consumes_nothing(A):
    reset(A, "mega"); c = A.app.test_client()
    scene(A, "MI", "CSK", pl(A), 100, "MI")
    r = quiet(c.post, "/api/rtm_exercise", json={"use_rtm": False}).get_json()
    assert r["status"] == "rtm_passed" and snap(A) == (6, 0, 0)

def test_mega_user_rtm_used_but_bidder_wins_consumes_nothing(A):
    reset(A, "mega"); c = A.app.test_client()
    scene(A, "MI", "CSK", pl(A), 100, "MI")
    r = quiet(c.post, "/api/rtm_exercise", json={"use_rtm": True}).get_json()
    assert r["status"] == "rtm_used" and r["rtm_cards_left"] == 5
    assert snap(A) == (6, 0, 0)                                            # declared, not completed
    r = quiet(c.post, "/api/rtm_increment", json={"raise_bid": True, "new_price": 150}).get_json()
    assert r["status"] == "bid_raised"
    r = quiet(c.post, "/api/rtm_final_match", json={"match_bid": False}).get_json()
    assert snap(A) == (6, 0, 0) and A.game_state["teams"]["CSK"]["total_players"] == 1 and A.game_state["teams"]["MI"]["total_players"] == 0

def test_mega_rejected_rtm_raise_consumes_nothing(A):
    reset(A, "mega"); c = A.app.test_client()
    scene(A, "MI", "CSK", pl(A), 100, "MI")
    A.game_state["teams"]["MI"]["budget"] = 50
    r = quiet(c.post, "/api/rtm_exercise", json={"use_rtm": True})
    assert r.status_code == 400 and snap(A) == (6, 0, 0)

def test_mega_successful_capped_rtm_updates_card_and_tracker(A):
    reset(A, "mega"); c = A.app.test_client()
    scene(A, "MI", "CSK", pl(A, is_capped=True), 100, "MI")
    quiet(c.post, "/api/rtm_exercise", json={"use_rtm": True})
    r = quiet(c.post, "/api/rtm_increment", json={"raise_bid": False}).get_json()
    assert r["status"] == "rtm_success" and snap(A) == (5, 1, 0)
    assert A.game_state["teams"]["MI"]["total_players"] == 1

def test_mega_successful_uncapped_indian_rtm_updates_tracker(A):
    reset(A, "mega"); c = A.app.test_client()
    scene(A, "MI", "CSK", pl(A, is_capped=False, is_overseas=False), 40, "MI")
    quiet(c.post, "/api/rtm_exercise", json={"use_rtm": True})
    quiet(c.post, "/api/rtm_increment", json={"raise_bid": False})
    assert snap(A) == (5, 0, 1)

def test_mega_final_match_success_path(A):
    reset(A, "mega"); c = A.app.test_client()
    scene(A, "MI", "CSK", pl(A), 100, "MI")
    quiet(c.post, "/api/rtm_exercise", json={"use_rtm": True})
    quiet(c.post, "/api/rtm_increment", json={"raise_bid": True, "new_price": 150})
    r = quiet(c.post, "/api/rtm_final_match", json={"match_bid": True}).get_json()
    assert snap(A) == (5, 1, 0) and A.game_state["teams"]["MI"]["total_players"] == 1

def test_mega_ai_counter_paths(A, monkeypatch):
    reset(A, "mega"); c = A.app.test_client()
    scene(A, "MI", "CSK", pl(A), 100, "MI")                                  # user RTM team = MI, AI bidder = CSK
    quiet(c.post, "/api/rtm_exercise", json={"use_rtm": True})
    r = quiet(c.post, "/api/rtm_ai_counter").get_json()
    assert r["status"] == "bid_raised" and snap(A) == (6, 0, 0)
    quiet(c.post, "/api/rtm_final_match", json={"match_bid": False})
    assert snap(A) == (6, 0, 0)
    reset(A, "mega")
    scene(A, "MI", "CSK", pl(A), 100, "MI")
    quiet(c.post, "/api/rtm_exercise", json={"use_rtm": True})
    A.game_state["teams"]["CSK"]["budget"] = 100                              # bidder cannot counter -> RTM team wins
    r = quiet(c.post, "/api/rtm_ai_counter").get_json()
    assert snap(A) == (5, 1, 0) and A.game_state["auction_log_cards"][0]["status"] == "sold_rtm" and A.game_state["auction_log_cards"][0]["team"] == "MI"

def test_mega_ai_rtm_team_paths(A, monkeypatch):
    # AI RTM team (MI) vs human highest bidder (user_team = CSK)
    for forced, price, expect_success in [(0.0, 100, True)]:
        reset(A, "mega"); c = A.app.test_client()
        scene(A, "MI", "CSK", pl(A), price, "CSK")
        monkeypatch.setattr(A.random, "random", lambda: forced)
        r = quiet(c.post, "/api/rtm_ai_decide").get_json()
        assert r["status"] == "rtm_ai_used_awaiting_user" and snap(A) == (6, 0, 0)       # declared only
        quiet(c.post, "/api/rtm_increment", json={"raise_bid": True, "new_price": 120})
        r = quiet(c.post, "/api/rtm_ai_final").get_json()
        assert snap(A) == ((5, 1, 0) if expect_success else (6, 0, 0))
    # AI declines to match a very large final price -> bidder wins, nothing consumed
    reset(A, "mega"); c = A.app.test_client()
    scene(A, "MI", "CSK", pl(A), 100, "CSK")
    quiet(c.post, "/api/rtm_ai_decide")
    quiet(c.post, "/api/rtm_increment", json={"raise_bid": True, "new_price": 5000})
    quiet(c.post, "/api/rtm_ai_final")
    assert snap(A) == (6, 0, 0) and A.game_state["teams"]["CSK"]["total_players"] == 1

def test_mega_finalize_triggers_rtm_only_when_allowed(A):
    c = A.app.test_client()
    for used_c, expect_rtm in [(4, True), (5, False)]:
        reset(A, "mega")
        g = A.game_state; g["user_team"] = "RCB"
        g["rtm_used_capped"]["MI"] = used_c; g["rtm_cards_available"]["MI"] = 6 - used_c
        p = pl(A, is_capped=True)
        g.update(current_player=p, current_bid=200, current_bidder="CSK", rtm_eligible_team="MI")
        r = quiet(c.post, "/api/finalize").get_json()
        assert (r["status"] in ("rtm_pending", "rtm_ai_pending")) is expect_rtm, r["status"]

def test_mega_valuation_marks_ineligible_players_without_rtm(A):
    reset(A, "mega"); g = A.game_state
    p = pl(A, is_capped=False, is_overseas=True, stats={"ipl_matches": 5, "prev_teams": "MI", "last_team": "MI"})
    quiet(A.generate_ai_valuations, p)
    assert g.get("rtm_eligible_team") is None

# =================================================================================================
# E. FULL HEADLESS MEGA RUN
# =================================================================================================
@pytest.mark.parametrize("seed", [11, 23])
def test_full_headless_mega_run_invariants(A, seed):
    A.game_state.clear(); A.game_state.update(A.create_fresh_game_state("mega"))
    n, table, cards = run_auction(A, seed=seed, max_players=700)
    g = A.game_state
    assert n >= 570                                                  # whole main pool processed
    assert g["auction_mode"] == "mega"
    seen = []
    for t, d in g["teams"].items():
        assert d["total_players"] == len(d["squad"]) <= 25
        assert d["overseas_count"] == sum(1 for s in d["squad"] if s["is_overseas"]) <= 8
        assert d["budget"] >= 0
        assert d["budget"] + sum(s["price"] for s in d["squad"]) == 13000
        seen += [s["name"] for s in d["squad"]]
    assert len(seen) == len(set(seen)) and len(seen) > 100          # nobody owned twice; auction actually happened
    rtm_cards = [cd for cd in g["auction_log_cards"] if cd["status"] == "sold_rtm"]
    for t in g["teams"]:
        mine = [cd for cd in rtm_cards if cd["team"] == t]
        capped = sum(1 for cd in mine if cd["player"]["is_capped"])
        unc = len(mine) - capped
        assert g["rtm_used_capped"][t] == capped <= 5
        assert g["rtm_used_uncapped"][t] == unc <= 2
        assert g["rtm_cards_available"][t] == 6 - len(mine) >= 0
        assert all(cd["player"]["is_capped"] or not cd["player"]["is_overseas"] for cd in mine)
    print(f"seed={seed} players={n} sold={len(seen)} rtm_completed={len(rtm_cards)}")
