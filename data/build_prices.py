"""Rebuild data/real_prices.csv: what the IPL market actually paid for each player, 2022-2026.

Usage: python data/build_prices.py <clone of github.com/souhridm/cricKGet>
Source: data/auctions.json in that project (auction and retention amounts).
"""
import csv, json, os, sys

rows = json.load(open(os.path.join(sys.argv[1], "data", "auctions.json"), encoding="utf-8"))["buys"]
history = {}
for r in rows:
    if r["how"] in ("auction", "retained") and r["amount_lakh"] not in ("", None) and r["season"] >= 2022:
        history.setdefault(r["player"], {})[r["season"]] = float(r["amount_lakh"])
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "real_prices.csv")
with open(out, "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["name", "price_lakh", "last_season"])
    for name, seasons in sorted(history.items()):
        latest = sorted(seasons, reverse=True)[:3]
        weights = (3, 2, 1)[:len(latest)]          # recent seasons count for more
        price = sum(seasons[s] * k for s, k in zip(latest, weights)) / sum(weights)
        w.writerow([name, round(price), latest[0]])
print(len(history), "players")
