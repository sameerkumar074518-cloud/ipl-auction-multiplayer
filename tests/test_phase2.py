"""Phase 2 tests: Mini Auction backend & retention system.

Run from the project root:   python -m pytest tests/test_phase2.py -v
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import types
import pytest

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
    oa = types.ModuleType("openai")
    oa.OpenAI = lambda *a, **k: None
    sys.modules["openai"] = oa


_install_stubs()
os.chdir(PROJECT)


@pytest.fixture(scope="module")
def A():
    old = os.getcwd()
    os.chdir(PROJECT)
    try:
        spec = importlib.util.spec_from_file_location("app_phase2", os.path.join(PROJECT, "app.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.client = None  # keep tests offline and fast
        _cid = "test-phase2-client"
        mod.SOLO_GAMES[_cid] = {
            "game_state": mod.default_game_state,
            "holder": mod.SOLO_HOLDER,
            "last_seen": 1e12,
        }
        _orig_tc = mod.app.test_client
        def _tc(*a, **kw):
            c = _orig_tc(*a, **kw)
            c.set_cookie("ipl_client_id", _cid)
            return c
        mod.app.test_client = _tc
        return mod
    finally:
        os.chdir(old)


@pytest.fixture(autouse=True)
def _cwd():
    os.chdir(PROJECT)
    yield


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def reset_mode(A, mode):
    c = A.app.test_client()
    r = quiet(c.post, "/api/reset", json={"mode": mode})
    assert r.status_code == 200
    return c


def complete_player(name, price, role="Batter", is_overseas=False, pid=95001):
    return {
        "id": pid,
        "set": "REL",
        "set_no": 10,
        "name": name,
        "country": "England" if is_overseas else "India",
        "role": role,
        "base_price": 100,
        "price": price,
        "is_overseas": is_overseas,
        "is_capped": True,
        "bat_style": "RHB",
        "bowl_style": "",
        "stats": {"ipl_matches": 25, "prev_teams": "CSK", "last_team": "CSK"},
        "age": "26",
    }


# 1 & 2. Legacy & Mega regression sanity
def test_legacy_and_mega_modes_remain_intact(A):
    leg = A.create_fresh_game_state("legacy")
    assert leg["auction_mode"] == "legacy"
    assert leg["teams"]["CSK"]["budget"] == 5500
    assert len(leg["teams"]["CSK"]["squad"]) == 5

    mega = A.create_fresh_game_state("mega")
    assert mega["auction_mode"] == "mega"
    assert mega["teams"]["CSK"]["budget"] == 13000
    assert mega["teams"]["CSK"]["squad"] == []
    assert mega["rtm_cards_available"] == {t: 6 for t in mega["teams"]}
    assert len(mega["players_pool"]) == 620


# 3. Mini initialization
def test_mini_mode_initializes_correctly(A):
    gs = A.create_fresh_game_state("mini")
    assert gs["auction_mode"] == "mini"
    assert gs["phase"] == "retention"
    assert gs["players_pool"] == []
    assert gs["rtm_cards_available"] == {t: 0 for t in gs["teams"]}
    assert len(gs["teams"]) == 10
    for t, d in gs["teams"].items():
        assert d["budget"] == 12000
        assert d["squad"] == []
        assert d["total_players"] == 0
        assert d["overseas_count"] == 0
    rosters = gs["retention"]["rosters"]
    assert sum(len(v) for v in rosters.values()) == 46
    # Roster records now carry every required field (set, base_price, ipl_matches) -> complete
    assert all(p["seed_incomplete"] is False for r in rosters.values() for p in r)


# 4. Invalid auction modes rejected
def test_invalid_auction_mode_rejected(A):
    with pytest.raises(ValueError):
        A.create_fresh_game_state("invalid_mode")
    c = A.app.test_client()
    r = quiet(c.post, "/api/reset", json={"mode": "invalid_mode"})
    assert r.status_code == 400


# 5. Roster validation & cross-team rejection
def test_retention_rejects_other_teams_player(A):
    gs = A.create_fresh_game_state("mini")
    res = A.validate_retention(gs, "CSK", ["Virat Kohli"])
    assert res["valid"] is False
    assert "not on CSK's previous roster" in res["error"]


# 6. Duplicate retention selections rejected
def test_retention_rejects_duplicates(A):
    gs = A.create_fresh_game_state("mini")
    res = A.validate_retention(gs, "CSK", ["MS Dhoni", "ms dhoni"])
    assert res["valid"] is False
    assert "Duplicate" in res["error"]


# 7. Zero retentions allowed
def test_zero_retentions_allowed(A):
    gs = A.create_fresh_game_state("mini")
    res = A.validate_retention(gs, "CSK", [])
    assert res["valid"] is True
    assert res["total_cost"] == 0
    assert res["remaining_purse"] == 12000


# 8. Client-supplied price manipulation rejected
def test_price_tampering_rejected_and_server_price_used(A):
    c = reset_mode(A, "mini")
    A.game_state["user_team"] = "CSK"
    A.game_state["_human_teams"] = {"CSK"}

    # Dict with tampered price
    r1 = c.post("/api/retention/select", headers={"X-Team": "CSK"},
                json={"team": "CSK", "players": [{"name": "Ravindra Jadeja", "price": 1}]})
    assert r1.status_code == 400

    # Top-level price/budget override
    r2 = c.post("/api/retention/select", headers={"X-Team": "CSK"},
                json={"team": "CSK", "players": ["Ravindra Jadeja"], "prices": {"Ravindra Jadeja": 1}})
    assert r2.status_code == 400

    # Valid selection uses trusted server price (1800L)
    r3 = c.post("/api/retention/select", headers={"X-Team": "CSK"},
                json={"team": "CSK", "players": ["Ravindra Jadeja"]})
    assert r3.status_code == 200
    data = r3.get_json()
    assert data["summary"]["total_cost"] == 1800
    assert data["summary"]["remaining_purse"] == 10200


# 9. Squad limit (25), overseas limit (8), and purse limit enforced
def test_squad_overseas_and_purse_limits_enforced(A):
    gs = A.create_fresh_game_state("mini")
    # Build synthetic 26-player roster for CSK
    gs["retention"]["rosters"]["CSK"] = [
        A.validate_roster_record(complete_player(f"Ind{i}", 50, is_overseas=False, pid=91000 + i), "CSK")
        for i in range(26)
    ]
    res_26 = A.validate_retention(gs, "CSK", [f"Ind{i}" for i in range(26)])
    assert res_26["valid"] is False
    assert "25" in res_26["error"]

    # Overseas > 8 rejected
    gs["retention"]["rosters"]["DC"] = [
        A.validate_roster_record(complete_player(f"OS{i}", 50, is_overseas=True, pid=92000 + i), "DC")
        for i in range(9)
    ]
    res_os9 = A.validate_retention(gs, "DC", [f"OS{i}" for i in range(9)])
    assert res_os9["valid"] is False
    assert "8 overseas" in res_os9["error"]

    # Cost > base purse rejected
    gs["retention"]["rosters"]["RCB"] = [
        A.validate_roster_record(complete_player(f"Star{i}", 3000, is_overseas=False, pid=93000 + i), "RCB")
        for i in range(5)
    ]
    res_cost = A.validate_retention(gs, "RCB", [f"Star{i}" for i in range(5)])
    assert res_cost["valid"] is False
    assert "exceeds base purse" in res_cost["error"]


# 10. Purse deduction and reserve warning (warning, not rejection)
def test_purse_deduction_and_reserve_warning(A):
    gs = A.create_fresh_game_state("mini")
    gs["retention"]["rosters"]["MI"] = [
        A.validate_roster_record(complete_player("Big1", 6000, pid=94001), "MI"),
        A.validate_roster_record(complete_player("Big2", 5800, pid=94002), "MI"),
    ]
    # 2 retained, 11800 spent, 200 remaining < reserve (16 * 25 = 400) -> valid with warning
    res = A.validate_retention(gs, "MI", ["Big1", "Big2"])
    assert res["valid"] is True
    assert res["remaining_purse"] == 200
    assert len(res["warnings"]) == 1


# 11. AI retention prefers higher contract prices and respects limits
def test_ai_retention_prefers_high_price_and_respects_rules(A):
    gs = A.create_fresh_game_state("mini")
    gs["user_team"] = "RCB"
    gs["_human_teams"] = {"RCB"}
    A.run_ai_retention(gs)
    for t in gs["teams"]:
        if t == "RCB":
            assert gs["retention"]["confirmed"][t] is False
            continue
        assert gs["retention"]["confirmed"][t] is True
        sel = gs["retention"]["selections"][t]
        roster = gs["retention"]["rosters"][t]
        # Highest priced player on each AI roster should be retained first
        top_player = max(roster, key=lambda p: p["price"])["name"]
        assert top_player in sel
        res = A.validate_retention(gs, t, sel)
        assert res["valid"] is True
        assert res["warnings"] == []


# 12. Human ownership scenarios: 1, 2, 5, 9, 10 owners + cross-owner protection
@pytest.mark.parametrize("num_humans", [1, 2, 5, 9, 10])
def test_human_ownership_scenarios(A, num_humans):
    all_teams = list(A.TEAM_COLORS.keys())
    humans = set(all_teams[:num_humans])
    c = reset_mode(A, "mini")
    A.game_state["_human_teams"] = set(humans)
    A.game_state["user_team"] = all_teams[0]

    # Each human confirms (even with 0 retentions)
    for idx, t in enumerate(sorted(humans)):
        other = all_teams[(all_teams.index(t) + 1) % len(all_teams)]
        # Cannot modify another team
        r_forbid = c.post("/api/retention/select", headers={"X-Team": t},
                          json={"team": other, "players": []})
        assert r_forbid.status_code == 403

        # Confirm own team
        assert c.post("/api/retention/select", headers={"X-Team": t},
                      json={"team": t, "players": []}).status_code == 200
        assert c.post("/api/retention/confirm", headers={"X-Team": t},
                      json={"team": t}).status_code == 200

    r_fin = c.post("/api/retention/finish")
    assert r_fin.status_code == 200
    fin_data = r_fin.get_json()
    assert fin_data["phase"] == "auction"
    assert fin_data["rtm_cards_available"] == {t: 0 for t in all_teams}
    if num_humans == 10:
        # When all 10 teams are human-owned and retained 0, no AI retentions ran
        assert all(A.game_state["teams"][t]["total_players"] == 0 for t in all_teams)


def test_finish_blocked_until_all_human_owners_confirm(A):
    c = reset_mode(A, "mini")
    A.game_state["_human_teams"] = {"CSK", "KKR"}
    A.game_state["user_team"] = "CSK"
    assert c.post("/api/retention/confirm", headers={"X-Team": "CSK"}, json={"team": "CSK"}).status_code == 200
    r_fin = c.post("/api/retention/finish")
    assert r_fin.status_code == 409
    assert "KKR" in r_fin.get_json()["msg"]


# 13. Disconnected owner transfer to AI
def test_disconnected_owner_handled_by_ai(A):
    c = reset_mode(A, "mini")
    A.game_state["_human_teams"] = {"CSK", "KKR"}
    A.game_state["user_team"] = "CSK"
    assert c.post("/api/retention/confirm", headers={"X-Team": "CSK"}, json={"team": "CSK"}).status_code == 200
    # Simulate KKR disconnecting (Socket.IO on_disconnect discards from _human_teams)
    A.game_state["_human_teams"].discard("KKR")
    r_fin = c.post("/api/retention/finish")
    assert r_fin.status_code == 200
    assert A.game_state["retention"]["confirmed"]["KKR"] is True
    assert A.game_state["teams"]["KKR"]["total_players"] > 0


# 14 & 15. Mini pool excludes retained & incomplete records, includes complete released players, no duplicates
def test_mini_pool_and_previous_rosters_json(A, tmp_path):
    custom = {t: [] for t in A.TEAM_COLORS}
    custom["CSK"] = [
        complete_player("Complete Retained", 1000, pid=96001),
        complete_player("Complete Released", 500, pid=96002),
        {"name": "Incomplete Released", "price": 400, "role": "Batter", "is_overseas": False},
    ]
    pfile = tmp_path / "previous_rosters.json"
    pfile.write_text(json.dumps(custom), encoding="utf-8")

    rosters = A.load_previous_rosters(str(pfile))
    assert rosters["CSK"][0]["seed_incomplete"] is False
    assert rosters["CSK"][1]["seed_incomplete"] is False
    assert rosters["CSK"][2]["seed_incomplete"] is True

    gs = A.create_fresh_game_state("mini")
    gs["_human_teams"] = {"CSK"}
    gs["user_team"] = "CSK"
    gs["retention"]["rosters"] = rosters
    gs["retention"]["selections"]["CSK"] = ["Complete Retained"]
    gs["retention"]["confirmed"]["CSK"] = True

    A.finalize_retention(gs)
    pool_names = {p["name"] for p in gs["players_pool"]}
    pool_ids = [p["id"] for p in gs["players_pool"]]
    assert "Complete Retained" not in pool_names
    assert "Complete Released" in pool_names
    assert "Incomplete Released" not in pool_names
    assert len(set(pool_ids)) == len(gs["players_pool"])
    assert len(gs["players_pool"]) == 575
    assert gs["phase"] == "auction"
    assert gs["teams"]["CSK"]["budget"] == 11000


# 16. start_player blocked with 409 during retention, allowed after finish
def test_start_player_blocked_during_retention_then_allowed(A):
    c = reset_mode(A, "mini")
    A.game_state["_human_teams"] = {"CSK"}
    A.game_state["user_team"] = "CSK"
    r_block = quiet(c.post, "/api/start_player")
    assert r_block.status_code == 409

    assert c.post("/api/retention/confirm", headers={"X-Team": "CSK"}, json={"team": "CSK"}).status_code == 200
    assert c.post("/api/retention/finish").status_code == 200

    r_ok = quiet(c.post, "/api/start_player")
    assert r_ok.status_code == 200
    assert r_ok.get_json()["status"] == "active"


# 17. Reset and mode switching between mini, mega, and legacy
def test_reset_and_mode_switching(A):
    c = reset_mode(A, "mini")
    assert A.game_state["auction_mode"] == "mini"
    assert A.game_state["phase"] == "retention"

    # Empty reset stays in mini
    assert quiet(c.post, "/api/reset").status_code == 200
    assert A.game_state["auction_mode"] == "mini"

    # Switch to mega
    reset_mode(A, "mega")
    assert A.game_state["auction_mode"] == "mega"
    assert A.game_state["rtm_cards_available"]["CSK"] == 6

    # Switch to legacy
    reset_mode(A, "legacy")
    assert A.game_state["auction_mode"] == "legacy"
    assert A.game_state["teams"]["CSK"]["budget"] == 5500


# Host-only enforcement for finish in multiplayer room
def test_finish_is_host_only_in_room(A):
    c = reset_mode(A, "mini")
    room_gs = A.create_fresh_game_state("mini")
    room_gs["_human_teams"] = {"CSK", "KKR"}
    room_gs["retention"]["confirmed"]["CSK"] = True
    room_gs["retention"]["confirmed"]["KKR"] = True
    with A.rooms_lock:
        A.rooms["TESTRM"] = {
            "id": "TESTRM",
            "name": "Test",
            "is_public": False,
            "host_sid": "sid-host",
            "participants": {
                "sid-host": {"sid": "sid-host", "name": "Host", "team": "CSK", "is_host": True},
                "sid-p2": {"sid": "sid-p2", "name": "P2", "team": "KKR", "is_host": False},
            },
            "game_state": room_gs,
            "timer_seconds": 15,
            "timer_running": False,
            "paused": False,
        }
    try:
        r_nonhost = c.post("/api/retention/finish",
                           headers={"X-Room-Id": "TESTRM", "X-Participant-Id": "sid-p2"})
        assert r_nonhost.status_code == 403

        r_host = c.post("/api/retention/finish",
                        headers={"X-Room-Id": "TESTRM", "X-Participant-Id": "sid-host"})
        assert r_host.status_code == 200
    finally:
        with A.rooms_lock:
            A.rooms.pop("TESTRM", None)


def test_mega_retain_unused_slots_become_rtm_cards(A):
    c = reset_mode(A, "mega_retain")
    gs = A.game_state
    assert gs["auction_mode"] == "mega_retain"
    assert gs["phase"] == "retention"
    assert gs["retention"]["base_purse"] == 13000
    assert gs["teams"]["CSK"]["budget"] == 13000

    gs["_human_teams"] = {"CSK"}
    gs["user_team"] = "CSK"

    # Retain 2 players for CSK -> 4 unused slots become RTM cards
    csk_roster = gs["retention"]["rosters"]["CSK"]
    picks = [p["name"] for p in csk_roster[:2]]
    r_sel = c.post("/api/retention/select", headers={"X-Team": "CSK"}, json={"team": "CSK", "players": picks})
    assert r_sel.status_code == 200
    assert c.post("/api/retention/confirm", headers={"X-Team": "CSK"}, json={"team": "CSK"}).status_code == 200
    r_fin = c.post("/api/retention/finish")
    assert r_fin.status_code == 200

    assert gs["phase"] == "auction"
    assert len(gs["teams"]["CSK"]["squad"]) == 2
    assert gs["rtm_cards_available"]["CSK"] == 4

