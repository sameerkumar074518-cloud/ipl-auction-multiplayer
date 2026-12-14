"""Phase 5B regression tests: Mini Auction retention eligibility rules.

Run from the project root:   python -m pytest tests/test_phase5b.py -v
"""
import importlib.util
import json
import os
import pytest

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(PROJECT)


@pytest.fixture(scope="module")
def A():
    spec = importlib.util.spec_from_file_location("app_phase5b", os.path.join(PROJECT, "app.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.client = None
    return mod


def make_player(name, price, is_capped=True, is_overseas=False, pid=97000):
    return {
        "id": pid,
        "set": "REL",
        "set_no": 10,
        "name": name,
        "country": "Australia" if is_overseas else "India",
        "role": "Batter",
        "base_price": 100,
        "price": price,
        "is_overseas": is_overseas,
        "is_capped": is_capped,
        "bat_style": "RHB",
        "bowl_style": "",
        "age": "25",
        "stats": {"ipl_matches": 15 if is_capped else 2, "prev_teams": "CSK", "last_team": "CSK"},
    }


def _csk_mixed_roster(A):
    players = [
        make_player(f"Cap{i}", 1000, is_capped=True, is_overseas=(i == 0), pid=97100 + i)
        for i in range(6)
    ] + [
        make_player(f"UncapInd{i}", 400, is_capped=False, is_overseas=False, pid=97200 + i)
        for i in range(3)
    ] + [
        make_player("UncapOS", 400, is_capped=False, is_overseas=True, pid=97300)
    ]
    return [A.validate_roster_record(p, "CSK") for p in players]


def test_1_zero_retentions_accepted(A):
    gs = A.create_fresh_game_state("mini")
    res = A.validate_retention(gs, "CSK", [])
    assert res["valid"] is True
    assert res["total_cost"] == 0
    assert res["remaining_purse"] == 12000


def test_2_exactly_one_retention_accepted(A):
    gs = A.create_fresh_game_state("mini")
    res = A.validate_retention(gs, "CSK", ["Ravindra Jadeja"])
    assert res["valid"] is True
    assert len(res["selected"]) == 1
    assert res["total_cost"] == 1800
    assert res["remaining_purse"] == 10200


def test_3_six_eligible_retentions_accepted(A):
    gs = A.create_fresh_game_state("mini")
    gs["retention"]["rosters"]["CSK"] = _csk_mixed_roster(A)
    # 5 capped + 1 uncapped Indian = 6 eligible
    sel_5_1 = ["Cap0", "Cap1", "Cap2", "Cap3", "Cap4", "UncapInd0"]
    res = A.validate_retention(gs, "CSK", sel_5_1)
    assert res["valid"] is True
    assert len(res["selected"]) == 6


def test_4_seven_retentions_rejected(A):
    gs = A.create_fresh_game_state("mini")
    gs["retention"]["rosters"]["CSK"] = _csk_mixed_roster(A)
    sel_7 = ["Cap0", "Cap1", "Cap2", "Cap3", "Cap4", "UncapInd0", "UncapInd1"]
    res = A.validate_retention(gs, "CSK", sel_7)
    assert res["valid"] is False
    assert "6" in res["error"]


def test_5_six_capped_players_rejected(A):
    gs = A.create_fresh_game_state("mini")
    gs["retention"]["rosters"]["CSK"] = _csk_mixed_roster(A)
    sel_6_cap = [f"Cap{i}" for i in range(6)]
    res = A.validate_retention(gs, "CSK", sel_6_cap)
    assert res["valid"] is False
    assert "5 capped" in res["error"]


def test_6_more_than_two_uncapped_indian_rejected(A):
    gs = A.create_fresh_game_state("mini")
    gs["retention"]["rosters"]["CSK"] = _csk_mixed_roster(A)
    sel_3_uncap = ["UncapInd0", "UncapInd1", "UncapInd2"]
    res = A.validate_retention(gs, "CSK", sel_3_uncap)
    assert res["valid"] is False
    assert "2 uncapped Indian" in res["error"]


def test_7_uncapped_overseas_rejected(A):
    gs = A.create_fresh_game_state("mini")
    gs["retention"]["rosters"]["CSK"] = _csk_mixed_roster(A)
    res = A.validate_retention(gs, "CSK", ["UncapOS"])
    assert res["valid"] is False
    assert "Uncapped overseas" in res["error"]


def test_8_valid_capped_and_uncapped_indian_combination_accepted(A):
    gs = A.create_fresh_game_state("mini")
    gs["retention"]["rosters"]["CSK"] = _csk_mixed_roster(A)
    # 4 capped (1 overseas) + 2 uncapped Indian = 6 valid
    sel = ["Cap0", "Cap1", "Cap2", "Cap3", "UncapInd0", "UncapInd1"]
    res = A.validate_retention(gs, "CSK", sel)
    assert res["valid"] is True
    assert res["overseas_count"] == 1
    assert res["total_cost"] == 4800
    assert res["remaining_purse"] == 7200


def test_9_purse_limit_enforced(A):
    gs = A.create_fresh_game_state("mini")
    gs["retention"]["rosters"]["CSK"] = [
        A.validate_roster_record(make_player("Exp1", 7000, pid=97401), "CSK"),
        A.validate_roster_record(make_player("Exp2", 6000, pid=97402), "CSK"),
    ]
    res = A.validate_retention(gs, "CSK", ["Exp1", "Exp2"])
    assert res["valid"] is False
    assert "exceeds base purse" in res["error"]


def test_10_squad_overseas_and_missing_classification_enforced(A):
    gs = A.create_fresh_game_state("mini")
    gs["retention"]["rosters"]["CSK"] = [
        A.validate_roster_record(make_player(f"Ind{i}", 50, pid=97500 + i), "CSK")
        for i in range(26)
    ]
    assert A.validate_retention(gs, "CSK", [f"Ind{i}" for i in range(26)])["valid"] is False

    gs["retention"]["rosters"]["DC"] = [
        A.validate_roster_record(make_player(f"OS{i}", 50, is_overseas=True, pid=97600 + i), "DC")
        for i in range(9)
    ]
    assert A.validate_retention(gs, "DC", [f"OS{i}" for i in range(9)])["valid"] is False

    # Missing is_capped must not be guessed as eligible
    gs["retention"]["rosters"]["MI"] = [
        A.validate_roster_record(
            {"name": "UnknownCap", "price": 500, "role": "Batter", "is_overseas": False},
            "MI",
        )
    ]
    res_unk = A.validate_retention(gs, "MI", ["UnknownCap"])
    assert res_unk["valid"] is False
    assert "classification" in res_unk["error"]


def test_11_ai_follows_all_retention_restrictions_and_skips_human_team(A):
    gs = A.create_fresh_game_state("mini")
    gs["user_team"] = "RCB"
    gs["_human_teams"] = {"RCB"}
    gs["retention"]["rosters"]["CSK"] = _csk_mixed_roster(A)
    # Give UncapOS a very high price to ensure AI still skips uncapped overseas
    gs["retention"]["rosters"]["CSK"][-1]["price"] = 2500

    A.run_ai_retention(gs)
    assert gs["retention"]["confirmed"]["RCB"] is False
    assert gs["retention"]["selections"]["RCB"] == []

    csk_sel = gs["retention"]["selections"]["CSK"]
    assert len(csk_sel) <= 6
    assert "UncapOS" not in csk_sel
    res = A.validate_retention(gs, "CSK", csk_sel)
    assert res["valid"] is True


def test_12_existing_46_roster_records_remain_compatible(A):
    with open(os.path.join(PROJECT, "previous_rosters.json"), "r", encoding="utf-8") as f:
        raw = json.load(f)
    total = sum(len(v) for v in raw.values())
    assert total == 46

    gs = A.create_fresh_game_state("mini")
    for team, roster in gs["retention"]["rosters"].items():
        names = [p["name"] for p in roster]
        res = A.validate_retention(gs, team, names)
        assert res["valid"] is True, f"{team} failed: {res['error']}"
