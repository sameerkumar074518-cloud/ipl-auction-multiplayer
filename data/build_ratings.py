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
    """parts = [(weight, value_or_None), ...] -> 0..100."""
    num, den = 0.0, 0.0
    for w, v in parts:
        if v is not None:
            num += w * v
            den += w
    return (num / den) if den > 0 else 50.0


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

    n = len(rows)
    r_runs = _pct_ranks([(i, _f(r.get("runs"))) for i, r in enumerate(rows)], True)
    r_bavg = _pct_ranks([(i, _f(r.get("bat_avg"))) for i, r in enumerate(rows)], True)
    r_sr = _pct_ranks([(i, _f(r.get("strike_rate"))) for i, r in enumerate(rows)], True)
    r_100 = _pct_ranks([(i, _f(r.get("hundreds"))) for i, r in enumerate(rows)], True)
    r_wkts = _pct_ranks([(i, _f(r.get("wickets"))) for i, r in enumerate(rows)], True)
    r_boavg = _pct_ranks([(i, _f(r.get("bowl_avg"))) for i, r in enumerate(rows)], False)
    r_econ = _pct_ranks([(i, _f(r.get("economy"))) for i, r in enumerate(rows)], False)
    r_bosr = _pct_ranks([(i, _f(r.get("bowl_strike_rate"))) for i, r in enumerate(rows)], False)
    r_dism = _pct_ranks([
        (i, (_f(r.get("catches")) or 0.0) + (_f(r.get("stumpings")) or 0.0))
        for i, r in enumerate(rows)
    ], True)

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
            sc = 0.80 * bat_score + 0.20 * r_dism[i]
        elif role == "All-Rounder":
            sc = min(100.0, max(bat_score, bowl_score) + 0.25 * min(bat_score, bowl_score))
        elif role in ("Pace Bowler", "Spinner"):
            sc = bowl_score
        else:
            sc = bat_score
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

    # Write updated CSV preserving columns + rating, base_price, set, set_no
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
            top5 = sorted(rows, key=lambda r: -int(r["rating"]))[:5]
            print(f"{fmt.upper()}: {len(rows)} players | Top 5:", [(r["name"], r["country"], r["role"], r["rating"], r["set"]) for r in top5])
