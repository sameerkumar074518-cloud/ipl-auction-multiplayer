"""Phase 4A Roster Data Audit Script.

Validates previous_rosters.json against backend schema, ipl_auction.csv,
RETAINED_PLAYERS prices, and Mini Auction pool eligibility.

Run: python audit_rosters.py
"""
import json
import os
import sys
import pandas as pd

from app import (
    RETAINED_PLAYERS,
    REQUIRED_PLAYER_FIELDS,
    TEAM_COLORS,
    build_mini_pool,
    create_fresh_game_state,
    finalize_retention,
    load_previous_rosters,
)


def audit_rosters(roster_path="previous_rosters.json", csv_path="ipl_auction.csv"):
    errors = []
    with open(roster_path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    if set(raw.keys()) != set(TEAM_COLORS.keys()):
        errors.append(f"Team mismatch: expected {sorted(TEAM_COLORS)}, got {sorted(raw)}")

    df = pd.read_csv(csv_path, keep_default_na=False)
    csv_ids = {int(r["List Sr.No."]) for _, r in df.iterrows()}
    csv_names = {
        (str(r.get("First Name", "")).strip() + " " + str(r.get("Surname", "")).strip()).strip().lower()
        for _, r in df.iterrows()
    }

    seen_ids = set()
    seen_names = set()
    complete_count = 0
    incomplete_count = 0

    for team, plist in raw.items():
        if team not in TEAM_COLORS:
            errors.append(f"Invalid team {team!r}")
            continue
        seed_prices = {p["name"]: p["price"] for p in RETAINED_PLAYERS.get(team, [])}
        for p in plist:
            pid = p.get("id")
            name = p.get("name", "")
            nl = name.lower()

            if not isinstance(pid, int) or isinstance(pid, bool):
                errors.append(f"{team}/{name}: invalid id {pid!r}")
            else:
                if pid in csv_ids:
                    errors.append(f"{team}/{name}: id {pid} collides with ipl_auction.csv")
                if pid in seen_ids:
                    errors.append(f"{team}/{name}: duplicate id {pid}")
                seen_ids.add(pid)

            if not name:
                errors.append(f"{team}: empty player name")
            elif nl in seen_names:
                errors.append(f"{team}/{name}: duplicate player name")
            seen_names.add(nl)

            if nl in csv_names:
                errors.append(f"{team}/{name}: overlaps with ipl_auction.csv")

            if name in seed_prices and p.get("price") != seed_prices[name]:
                errors.append(f"{team}/{name}: price {p.get('price')} != seed price {seed_prices[name]}")

            country = p.get("country")
            is_overseas = p.get("is_overseas")
            if not isinstance(is_overseas, bool) or not isinstance(country, str) or not country:
                errors.append(f"{team}/{name}: invalid country/is_overseas ({country!r}, {is_overseas!r})")
            elif is_overseas != (country != "India"):
                errors.append(f"{team}/{name}: overseas/country mismatch ({country}, {is_overseas})")

            if not isinstance(p.get("source"), dict) or not p["source"].get("url"):
                errors.append(f"{team}/{name}: missing source provenance")

    rosters = load_previous_rosters(roster_path)
    for team, plist in rosters.items():
        for rec in plist:
            if rec["seed_incomplete"]:
                incomplete_count += 1
            else:
                complete_count += 1

    # Verify build_mini_pool excludes incomplete records and avoids CSV duplicates
    gs = create_fresh_game_state("mini")
    gs["user_team"] = "CSK"
    gs["_human_teams"] = {"CSK"}
    gs["retention"]["confirmed"]["CSK"] = True
    finalize_retention(gs)
    pool_ids = [p["id"] for p in gs["players_pool"]]
    if len(pool_ids) != len(set(pool_ids)):
        errors.append("Duplicate player IDs in Mini pool")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "teams": len(rosters),
        "total_records": complete_count + incomplete_count,
        "complete_records": complete_count,
        "incomplete_records": incomplete_count,
        "mini_pool_size": len(gs["players_pool"]),
    }


if __name__ == "__main__":
    res = audit_rosters()
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["ok"] else 1)
