"""Verifies data/ipl2027_retained_official.json against the official IPL table (iplt20.com, 18 Nov 2026).
Copy the JSON to data/ and this file to tests/. Needs data/ipl2027_shortlist.json too."""
import collections, json, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
R = json.load(open(os.path.join(ROOT, "data", "ipl2027_retained_official.json"), encoding="utf-8"))["teams"]
S = json.load(open(os.path.join(ROOT, "data", "ipl2027_shortlist.json"), encoding="utf-8"))["players"]
COUNTS = {"CSK":19,"DC":16,"GT":22,"KKR":17,"LSG":18,"MI":16,"PBKS":19,"RCB":20,"RR":19,"SRH":18}
OVERSEAS = {"CSK":6,"DC":4,"GT":6,"KKR":5,"LSG":5,"MI":6,"PBKS":6,"RCB":7,"RR":5,"SRH":5}
PURSE = {"CSK":28.05,"DC":39.50,"GT":8.75,"KKR":41.65,"LSG":47.45,"MI":32.60,"PBKS":18.60,"RCB":14.15,"RR":27.05,"SRH":40.15}
SLOTS = {"CSK":6,"DC":9,"GT":3,"KKR":8,"LSG":7,"MI":9,"PBKS":6,"RCB":5,"RR":6,"SRH":7}

def test_per_team_counts():
    for t, n in COUNTS.items():
        pl = R[t]["retained"]
        assert len(pl) == n, t
        assert sum(p["is_overseas"] for p in pl) == OVERSEAS[t], t
        assert R[t]["purse_cr"] == PURSE[t] and R[t]["open_slots"] == SLOTS[t], t
        assert len(pl) + R[t]["open_slots"] == 25, t              # squad max 25
        assert round(R[t]["purse_cr"] + R[t]["spent_cr"], 2) == 130.0, t

def test_league_totals():
    allp = [p["name"] for t in R.values() for p in t["retained"]]
    assert len(allp) == 184 and sum(p["is_overseas"] for t in R.values() for p in t["retained"]) == 55
    assert round(sum(t["purse_cr"] for t in R.values()), 2) == 297.95
    assert sum(t["open_slots"] for t in R.values()) == 66 and sum(t["open_overseas_slots"] for t in R.values()) == 25
    assert sum(p["traded_in"] for t in R.values() for p in t["retained"]) == 14

def test_no_duplicates_and_no_overlap_with_shortlist():
    allp = [p["name"] for t in R.values() for p in t["retained"]]
    assert len(set(allp)) == len(allp)
    assert not (set(allp) & {p["name"] for p in S})

def test_known_trades():
    names = lambda t: {p["name"] for p in R[t]["retained"]}
    assert "Rishabh Pant" in names("DC") and "Rishabh Pant" not in names("LSG")
    assert "Arshdeep Singh" in names("MI") and "Arshdeep Singh" not in names("PBKS")
    assert "Hardik Pandya" in names("PBKS") and "Hardik Pandya" not in names("MI")
