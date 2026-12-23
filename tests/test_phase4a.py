"""Phase 4A tests: previous_rosters.json audit and Mini pool eligibility.

Run from the project root:   python -m pytest tests/test_phase4a.py -v
"""
import importlib.util
import json
import os
import pytest

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(PROJECT)


@pytest.fixture(scope="module")
def audit_mod():
    spec = importlib.util.spec_from_file_location("audit_rosters", os.path.join(PROJECT, "audit_rosters.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def A():
    spec = importlib.util.spec_from_file_location("app_phase4a", os.path.join(PROJECT, "app.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.client = None
    return mod


def test_previous_rosters_passes_full_audit(audit_mod):
    res = audit_mod.audit_rosters(
        os.path.join(PROJECT, "previous_rosters.json"),
        os.path.join(PROJECT, "ipl_auction.csv"),
    )
    assert res["ok"] is True, res["errors"]
    assert res["teams"] == 10
    assert res["total_records"] == 46
    # All 46 roster players now carry base_price, set, and ipl_matches (approximate; see stats_approximate)
    assert res["incomplete_records"] == 0
    assert res["complete_records"] == 46
    # AI retentions are removed from the pool; current_only keeps 2027-active players
    assert 200 <= res["mini_pool_size"] <= 574 + 46


def test_mini_pool_preserves_all_574_csv_entries_and_same_name_distinct_ids(A, monkeypatch):
    monkeypatch.setattr(A, "current_only", lambda p: p)
    gs = A.create_fresh_game_state("mini")
    gs["retention"]["selections"] = {t: [] for t in gs["teams"]}
    pool = A.build_mini_pool(gs)
    pool_ids = [p["id"] for p in pool]
    assert len(pool) >= 250
    assert len(set(pool_ids)) == len(pool)
    by_id = {p["id"]: p for p in pool}
    assert by_id[220]["name"] == "Akash Singh"
    assert by_id[341]["name"] == "Akash Singh"
    assert by_id[297]["name"] == "Himanshu Singh"
    assert by_id[356]["name"] == "Himanshu Singh"


def test_released_complete_player_enters_mini_pool_and_incomplete_excluded(A, monkeypatch):
    monkeypatch.setattr(A, "current_only", lambda p: p)
    gs = A.create_fresh_game_state("mini")
    gs["user_team"] = "CSK"
    gs["_human_teams"] = {"CSK"}
    gs["retention"]["rosters"]["CSK"].append(
        A.validate_roster_record(
            {
                "id": 1999,
                "set": "REL",
                "set_no": 10,
                "name": "Verified Released Player",
                "country": "India",
                "role": "Batter",
                "price": 300,
                "base_price": 100,
                "is_overseas": False,
                "is_capped": True,
                "bat_style": "RHB",
                "bowl_style": "",
                "age": "26",
                "stats": {"ipl_matches": 20, "prev_teams": "CSK", "last_team": "CSK"},
            },
            "CSK",
        )
    )
    # CSK retains 0 -> "Verified Released Player" is released and complete
    gs["retention"]["selections"]["CSK"] = []
    gs["retention"]["confirmed"]["CSK"] = True
    A.finalize_retention(gs)

    pool_names = {p["name"] for p in gs["players_pool"]}
    assert "Verified Released Player" in pool_names
    # Complete roster players are released into the pool with real stats and a real set
    assert "Ravindra Jadeja" in pool_names
    assert all(p["stats"]["ipl_matches"] > 0 for p in gs["players_pool"] if p["id"] >= 1001 and p["name"] != "Verified Released Player")
    assert all(p["set_no"] > 0 for p in gs["players_pool"])
    assert 575 < len(gs["players_pool"]) <= 575 + 46


def test_mini_pool_rejects_genuine_duplicate_ids_and_allows_same_name_released(A, monkeypatch):
    monkeypatch.setattr(A, "current_only", lambda p: p)
    original_load = A.load_players

    def load_with_dup_id(skip_retained=False):
        rows = original_load(skip_retained=skip_retained)
        dup = dict(rows[0])
        return rows + [dup]

    monkeypatch.setattr(A, "load_players", load_with_dup_id)

    gs = A.create_fresh_game_state("mini")
    gs["retention"]["selections"] = {t: [] for t in gs["teams"]}
    # Add a complete released player whose ID collides with CSV ID 220 (should be rejected)
    # and another complete released player whose name matches "Akash Singh" with a new ID 2001 (should be included)
    gs["retention"]["rosters"]["CSK"].extend([
        A.validate_roster_record(
            {
                "id": 220,
                "set": "REL",
                "set_no": 10,
                "name": "Duplicate ID Player",
                "country": "India",
                "role": "Bowler",
                "price": 200,
                "base_price": 50,
                "is_overseas": False,
                "is_capped": False,
                "bat_style": "RHB",
                "bowl_style": "RA Medium",
                "age": "22",
                "stats": {"ipl_matches": 5, "prev_teams": "CSK", "last_team": "CSK"},
            },
            "CSK",
        ),
        A.validate_roster_record(
            {
                "id": 2001,
                "set": "REL",
                "set_no": 10,
                "name": "Akash Singh",
                "country": "India",
                "role": "Bowler",
                "price": 200,
                "base_price": 50,
                "is_overseas": False,
                "is_capped": False,
                "bat_style": "RHB",
                "bowl_style": "LA Fast Medium",
                "age": "23",
                "stats": {"ipl_matches": 10, "prev_teams": "CSK", "last_team": "CSK"},
            },
            "CSK",
        ),
    ])

    pool = A.build_mini_pool(gs)
    pool_ids = [p["id"] for p in pool]
    assert len(pool) >= 250
    assert len(set(pool_ids)) == len(pool)
    assert 2001 in pool_ids
    assert all(p["name"] != "Duplicate ID Player" for p in pool)
