"""Compute 50-99 ratings, base prices, and auction sets for ODI, Test, and T20I CSVs."""
import csv
import math
import os

DATA_DIR = os.path.dirname(os.path.abspath(__file__))

FORMATS = {
    "odi": os.path.join(DATA_DIR, "odi_players.csv"),
    "test": os.path.join(DATA_DIR, "test_players.csv"),
    "t20i": os.path.join(DATA_DIR, "t20i_players.csv"),
}

ROLE_CODE = {
    "Batter": "BA",
    "All-Rounder": "AL",
    "WK-Batter": "WK",
    "Pace Bowler": "FA",
    "Spinner": "SP",
}
ROLE_CYCLE = ("BA", "AL", "WK", "FA", "SP")


def _f(val):
    try:
        s = str(val or "").strip()
        return float(s) if s else None
    except ValueError:
        return None


def _normalize_role(r, fmt):
    """Ensure specialist batters/bowlers aren't misclassified as All-Rounders."""
    role = (r.get("role") or "Batter").strip()
    mat = max(1.0, _f(r.get("matches")) or 1.0)
    runs = _f(r.get("runs")) or 0.0
    bavg = _f(r.get("bat_avg")) or 0.0
    wkts = _f(r.get("wickets")) or 0.0
    stump = _f(r.get("stumpings")) or 0.0
    bowl_s = str(r.get("bowl_style") or "").lower()
    is_spin = any(k in bowl_s for k in ("spin", "slow", "orthodox", "unorthodox", "leg break", "off break", "googly", "chinaman"))

    if role == "WK-Batter":
        # Only keep WK-Batter if they actually kept or have stumpings; otherwise Batter
        return "WK-Batter"
    if stump > 0:
        return "WK-Batter"

    # Specialist bowler check (e.g. Warne, Murali, Steyn, Rabada, Starc, Cummins, Broad)
    wkt_rate = wkts / mat
    if fmt == "test" and wkt_rate >= 1.5 and bavg < 28.0:
        return "Spinner" if is_spin else "Pace Bowler"
    if fmt == "odi" and wkt_rate >= 0.85 and bavg < 24.0:
        return "Spinner" if is_spin else "Pace Bowler"
    if fmt == "t20i" and wkt_rate >= 0.65 and bavg < 21.0:
        return "Spinner" if is_spin else "Pace Bowler"

    # Specialist batter check (e.g. Tendulkar, Viv Richards, Joe Root, Michael Clarke)
    if fmt == "test" and runs >= 3000 and wkts < mat * 0.45:
        return "Batter"
    if fmt == "odi" and runs >= 3000 and wkts < mat * 0.40:
        return "Batter"
    if fmt == "t20i" and runs >= 1200 and wkts < mat * 0.35:
        return "Batter"

    return role


def _pct_ranks(values, higher_is_better=True):
    """Map list of (idx, val_or_None) -> {idx: 0..100 percentile}."""
    valid = [(i, v) for i, v in values if v is not None]
    if not valid:
        return {i: 50.0 for i, _ in values}
    valid.sort(key=lambda x: x[1], reverse=not higher_is_better)
    n = len(valid)
    out = {}
    for rank, (i, _) in enumerate(valid):
        out[i] = 100.0 if n == 1 else round(100.0 * rank / (n - 1), 2)
    for i, v in values:
        if v is None:
            out[i] = 35.0
    return out


def _weighted_avg(parts):
    num, den = 0.0, 0.0
    for w, v in parts:
        if v is not None and w > 0:
            num += w * v
            den += w
    return (num / den) if den > 0 else 40.0


def base_price_from_rating(rating):
    if rating >= 90:
        return 200
    if rating >= 80:
        return 150
    if rating >= 70:
        return 100
    if rating >= 60:
        return 50
    return 30


def score_and_set_format(csv_path, fmt):
    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return rows

    for r in rows:
        r["role"] = _normalize_role(r, fmt)

    n = len(rows)
    # Compute batting percentiles among batters/WKs/all-rounders, and bowling percentiles among bowlers/all-rounders
    bat_idx = {i for i, r in enumerate(rows) if r["role"] in ("Batter", "WK-Batter", "All-Rounder")}
    bowl_idx = {i for i, r in enumerate(rows) if r["role"] in ("Pace Bowler", "Spinner", "All-Rounder")}

    r_mat = _pct_ranks([(i, _f(r.get("matches"))) for i, r in enumerate(rows)], True)
    r_runs = _pct_ranks([(i, _f(r.get("runs")) if i in bat_idx else None) for i, r in enumerate(rows)], True)
    r_bavg = _pct_ranks([(i, _f(r.get("bat_avg")) if i in bat_idx else None) for i, r in enumerate(rows)], True)
    r_sr = _pct_ranks([(i, _f(r.get("strike_rate")) if i in bat_idx else None) for i, r in enumerate(rows)], True)
    r_100 = _pct_ranks([(i, _f(r.get("hundreds")) if i in bat_idx else None) for i, r in enumerate(rows)], True)

    r_wkts = _pct_ranks([(i, _f(r.get("wickets")) if (i in bowl_idx and (_f(r.get("wickets")) or 0) > 0) else None) for i, r in enumerate(rows)], True)
    r_boavg = _pct_ranks([(i, _f(r.get("bowl_avg")) if (i in bowl_idx and (_f(r.get("wickets")) or 0) > 0) else None) for i, r in enumerate(rows)], False)
    r_econ = _pct_ranks([(i, _f(r.get("economy")) if (i in bowl_idx and (_f(r.get("wickets")) or 0) > 0) else None) for i, r in enumerate(rows)], False)
    r_bosr = _pct_ranks([(i, _f(r.get("bowl_strike_rate")) if (i in bowl_idx and (_f(r.get("wickets")) or 0) > 0) else None) for i, r in enumerate(rows)], False)
    r_dism = _pct_ranks([
        (i, ((_f(r.get("catches")) or 0.0) + (_f(r.get("stumpings")) or 0.0)) if r["role"] == "WK-Batter" else None)
        for i, r in enumerate(rows)
    ], True)

    # Major nation factor so associate-only high-volume players don't eclipse world-cup/Test icons
    top_nations = {
        "odi": {"India", "Australia", "England", "South Africa", "New Zealand", "Sri Lanka", "West Indies", "Bangladesh", "Afghanistan"},
        "test": {"India", "Australia", "England", "South Africa", "New Zealand", "Sri Lanka", "West Indies"},
        "t20i": {"India", "Australia", "England", "South Africa", "New Zealand", "Sri Lanka", "West Indies", "Afghanistan"},
    }[fmt]

    raw_scores = []
    for i, r in enumerate(rows):
        role = r.get("role", "Batter")
        has_sr = _f(r.get("strike_rate")) is not None
        if fmt in ("odi", "t20i"):
            bat_score = _weighted_avg([
                (0.40 if fmt == "odi" else 0.30, r_bavg[i]),
                (0.25 if fmt == "odi" else 0.30, r_runs[i]),
                ((0.25 if fmt == "odi" else 0.40) if has_sr else 0.0, r_sr[i] if has_sr else None),
                (0.10 if fmt == "odi" else 0.0, r_100[i]),
            ])
            bowl_score = _weighted_avg([
                (0.35, r_wkts[i]),
                (0.35 if fmt == "odi" else 0.25, r_boavg[i]),
                (0.30 if fmt == "odi" else 0.40, r_econ[i]),
            ])
        else:  # test
            bat_score = _weighted_avg([
                (0.50, r_bavg[i]),
                (0.30, r_runs[i]),
                (0.20, r_100[i]),
            ])
            bowl_score = _weighted_avg([
                (0.40, r_wkts[i]),
                (0.40, r_boavg[i]),
                (0.20, r_bosr[i]),
            ])

        if role == "WK-Batter":
            sc = 0.82 * bat_score + 0.18 * r_dism[i]
        elif role == "All-Rounder":
            # Only reward true dual-threat (both disciplines strong), capped so they don't crowd out legends
            sc = 0.62 * max(bat_score, bowl_score) + 0.38 * min(bat_score, bowl_score)
        elif role in ("Pace Bowler", "Spinner"):
            sc = bowl_score
        else:
            sc = bat_score

        # Blend 12% career longevity (matches) + slight major-nation calibration
        sc = 0.88 * sc + 0.12 * r_mat[i]
        if r.get("country") not in top_nations:
            sc *= 0.88
        raw_scores.append((i, sc))

    lo = min(s for _, s in raw_scores)
    hi = max(s for _, s in raw_scores)
    span = max(1e-6, hi - lo)
    for i, sc in raw_scores:
        rating = int(round(50 + 49 * (sc - lo) / span))
        rating = max(50, min(99, rating))
        rows[i]["rating"] = str(rating)
        rows[i]["base_price"] = str(base_price_from_rating(rating))

    # Top 20 -> M1 (10), M2 (10)
    ranked_idx = sorted(range(n), key=lambda i: (-int(rows[i]["rating"]), -(_f(rows[i].get("runs")) or 0), -(_f(rows[i].get("wickets")) or 0)))
    for pos, idx in enumerate(ranked_idx[:20]):
        rows[idx]["set"] = "M1" if pos < 10 else "M2"
        rows[idx]["set_no"] = "1" if pos < 10 else "2"

    # Rest -> role sets BA1, AL1, WK1, FA1, SP1, BA2... of ~8
    rest = ranked_idx[20:]
    by_rc = {rc: [] for rc in ROLE_CYCLE}
    for idx in rest:
        rc = ROLE_CODE.get(rows[idx].get("role"), "BA")
        by_rc[rc].append(idx)

    set_counter = 3
    max_rounds = max((math.ceil(len(v) / 8) for v in by_rc.values()), default=0)
    for rnd in range(1, max_rounds + 1):
        for rc in ROLE_CYCLE:
            grp = by_rc[rc][(rnd - 1) * 8 : rnd * 8]
            if not grp:
                continue
            code = f"{rc}{rnd}"
            for idx in grp:
                rows[idx]["set"] = code
                rows[idx]["set_no"] = str(set_counter)
            set_counter += 1

    fieldnames = list(rows[0].keys())
    for col in ("rating", "base_price", "set", "set_no"):
        if col not in fieldnames:
            fieldnames.append(col)
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
    return rows


if __name__ == "__main__":
    for fmt, path in FORMATS.items():
        if os.path.exists(path):
            rows = score_and_set_format(path, fmt)
            top10 = sorted(rows, key=lambda r: -int(r["rating"]))[:10]
            print(f"{fmt.upper()}: {len(rows)} players | Top 10:", [(r["name"], r["role"], r["rating"], r["set"]) for r in top10])
