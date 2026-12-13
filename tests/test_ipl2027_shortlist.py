"""Checks data/ipl2027_shortlist.json against the published IPL 2027 auction totals.
Copy the JSON to data/ and this file to tests/, then run: python -m pytest tests/test_ipl2027_shortlist.py -q"""
import collections, json, os
P = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "ipl2027_shortlist.json")
D = json.load(open(P, encoding="utf-8")); PL = D["players"]

def test_totals():
    assert len(PL) == 282 == D["meta"]["total_players"]
    assert sum(not p["is_overseas"] for p in PL) == 208
    assert sum(p["is_overseas"] for p in PL) == 74

def test_capped_uncapped_split():
    c = collections.Counter((p["status"] == "Capped", p["is_overseas"]) for p in PL)
    assert c[(True, False)] == 12 and c[(True, True)] == 64      # capped Indian / capped overseas
    assert c[(False, False)] == 196 and c[(False, True)] == 10   # uncapped Indian / uncapped overseas (incl. 2 associate)

def test_base_price_breakdown():
    c = collections.Counter(p["base_price_lakh"] for p in PL)
    assert dict(c) == {200: 25, 150: 7, 125: 2, 100: 16, 75: 26, 50: 6, 40: 4, 30: 196}

def test_sets_and_uniqueness():
    assert sorted({p["set_no"] for p in PL}) == list(range(1, 40))
    assert len({p["name"] for p in PL}) == 282 and len({p["id"] for p in PL}) == 282
    for p in PL:
        assert p["role"] in {"Batter", "All-rounder", "Wicketkeeper", "Bowler"}
        assert p["status"] in {"Capped", "Uncapped", "Associate"}

def test_overseas_cap_candidates_exist():
    assert any(p["is_overseas"] and p["base_price_lakh"] == 200 for p in PL)  # for the 18 Cr overseas price cap tests
