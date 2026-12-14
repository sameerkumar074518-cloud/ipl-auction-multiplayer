"""Rebuild data/legends_players.csv from open IPL data (seasons 2008-2026).

Usage: python data/build_legends.py <dir-with-clones>
The directory must contain clones of:
  github.com/souhridm/cricKGet        (names, country, capped, season stats, Wikipedia roles)
  github.com/lucifer0096/IPL-Analytics (franchise per season)
Match data originates from Cricsheet (ODC-BY). base_price_lakh, set_no and rating
are game values derived from those stats, not official figures.
"""
import csv, json, os, re, sys

SRC = sys.argv[1]
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "legends_players.csv")
TEAMS = {"Chennai Super Kings": "CSK", "Delhi Capitals": "DC", "Delhi Daredevils": "DC",
         "Gujarat Titans": "GT", "Kolkata Knight Riders": "KKR", "Lucknow Super Giants": "LSG",
         "Mumbai Indians": "MI", "Punjab Kings": "PBKS", "Kings XI Punjab": "PBKS",
         "Royal Challengers Bangalore": "RCB", "Royal Challengers Bengaluru": "RCB",
         "Rajasthan Royals": "RR", "Sunrisers Hyderabad": "SRH", "Deccan Chargers": "DCH",
         "Pune Warriors": "PWI", "Kochi Tuskers Kerala": "KTK", "Gujarat Lions": "GL",
         "Rising Pune Supergiant": "RPS", "Rising Pune Supergiants": "RPS"}

DISPLAY_NAMES = {"SR Tendulkar": "Sachin Tendulkar", "K Rabada": "Kagiso Rabada", "DS Rathi": "Digvesh Rathi"}
# Hand-picked into the opening set even where their IPL totals are modest.
EXTRA_ICONS = {"Sachin Tendulkar", "Chris Gayle", "Shane Warne"}

def extract_players():
    s = open(os.path.join(SRC, "cricKGet/dashboard/index.html"), encoding="utf-8").read()
    dec, out = json.JSONDecoder(), {}
    for m in re.finditer(r'\{"id":"(?:[^"\\]|\\.)*","name":"(?:[^"\\]|\\.)*","cricinfo":', s):
        o, _ = dec.raw_decode(s, m.start())
        if "seasons" in o and "country" in o:
            rec = out.setdefault(o["id"], {**o, "matches": 0, "seen": set()})
            for year, stats in o["seasons"].items():
                key = (year, json.dumps(stats, sort_keys=True))
                if key not in rec["seen"]:
                    rec["seen"].add(key)
                    rec["matches"] += stats.get("m", 0)
    return out

def bowl_style(text):
    t = (text or "").lower()
    arm = "LA" if "left" in t else "RA"
    if any(k in t for k in ("fast", "medium")):
        return f"{arm} " + ("Fast" if t.split("arm")[-1].strip().startswith("fast") else "Medium")
    if "leg" in t or "wrist" in t or "unorthodox" in t:
        return f"{arm} Leg Spin"
    if "off" in t:
        return f"{arm} Off Spin"
    if "orthodox" in t:
        return "Slow Left Orthodox"
    return ""

def main():
    players = extract_players()
    with open(os.path.join(SRC, "cricKGet/data/wiki_roles.csv"), encoding="utf-8") as f:
        wiki = {r["cricinfo"]: r for r in csv.DictReader(f)}
    raw = json.load(open(os.path.join(SRC, "IPL-Analytics/data/ipl_players.json"), encoding="utf-8"))["players"]
    rows = []
    records = raw.values() if isinstance(raw, dict) else [v for _, v in raw]
    for rec in records:
        p = players.get(rec["name"])
        if not p:
            continue
        seasons = rec["seasons"]
        tot = {"m": 0, "r": 0, "w": 0, "st": 0, "ct": 0, "bb": 0, "bf": 0}
        # Matches per season come from cricKGet (one record per franchise, so sum them).
        tot["m"] = p["matches"]
        for s in seasons.values():
            tot["r"] += s["batting"]["runs"]
            tot["bf"] += s["batting"]["balls"]
            tot["w"] += s["bowling"]["wickets"]
            tot["bb"] += s["bowling"]["balls"]
            tot["ct"] += s["fielding"]["catches"]
            tot["st"] += s["fielding"]["stumpings"]
        if not tot["m"]:
            continue
        w = wiki.get(str(p.get("cricinfo")), {})
        listed = (w.get("role") or "").lower()
        if tot["st"] > 0 or "keeper" in listed:
            role = "WK-Batter"
        elif "all" in listed:
            role = "All-Rounder"
        elif "bowler" in listed:
            role = "Bowler"
        elif tot["bb"] / tot["m"] >= 10 and tot["bf"] / tot["m"] >= 8:
            role = "All-Rounder"
        elif tot["bb"] / tot["m"] >= 10:
            role = "Bowler"
        else:
            role = "Batter"
        prev = [TEAMS.get(seasons[y]["team"]) for y in sorted(seasons)]
        prev = [t for t in prev if t]
        score = tot["r"] + 25 * tot["w"] + 8 * tot["m"] + 8 * (tot["st"] + tot["ct"])
        rows.append({
            "name": p["name"], "country": p.get("country") or "", "role": role,
            "is_overseas": p.get("country") != "India",
            "is_capped": str(p.get("capped")) == "True",
            "bat_style": "LHB" if (w.get("batting") or "").startswith("Left") else ("RHB" if w.get("batting") else ""),
            "bowl_style": bowl_style(w.get("bowling")) if role in ("Bowler", "All-Rounder") else "",
            "ipl_teams": ",".join(dict.fromkeys(prev)), "last_team": prev[-1] if prev else "",
            "ipl_matches": tot["m"], "runs": tot["r"], "wickets": tot["w"],
            "first_season": min(seasons), "last_season": max(seasons), "_score": score,
        })
    rows.sort(key=lambda r: (-r["_score"], r["name"]))
    rows = rows[:320]
    top = rows[0]["_score"]
    for r in rows:
        r["name"] = DISPLAY_NAMES.get(r["name"], r["name"])
    order = ["Batter", "All-Rounder", "WK-Batter", "Bowler"]
    names = {"Batter": "Batters", "All-Rounder": "All-rounders", "WK-Batter": "Wicket-keepers", "Bowler": "Bowlers"}
    for i, r in enumerate(rows):
        r["rating"] = round(50 + 49 * (r["_score"] / top) ** 0.5)
        r["base_price_lakh"] = 200 if i < 60 else 150 if i < 100 else 100 if i < 140 else 50 if i < 200 else 30
        if r["name"] in EXTRA_ICONS:
            r["base_price_lakh"] = 200
        if i < 30 or r["name"] in EXTRA_ICONS:
            r["set_no"], r["set_name"] = 1, "Icons"
        else:
            tier = 0 if i < 170 else 1
            r["set_no"] = 2 + tier * 4 + order.index(r["role"])
            r["set_name"] = f"{names[r['role']]} {tier + 1}"
        del r["_score"]
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    print(len(rows), "players,", sum(r["is_overseas"] for r in rows), "overseas")

main()
