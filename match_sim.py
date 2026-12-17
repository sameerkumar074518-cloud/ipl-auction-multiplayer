import random
OUT = (0, 1, 2, 3, 4, 6)

def bowls(p): r = p.get("role", "").lower(); return "bowl" in r or "all" in r
def keeps(p): r = p.get("role", "").lower(); return "wk" in r or "keeper" in r

def skill(p, kind):
    r = p.get("role", "").lower()
    base = {"bat": 30 if "bowl" in r else 55 if "all" in r else 62,
            "bowl": 62 if "bowl" in r else 55 if "all" in r else 18}[kind]
    return base + min(30, (p.get("price") or 30) ** .5 * .72)

def auto_sheet(squad, first):
    """Balanced XI (keeper, 5-6 bowling options, max 4 overseas) plus 5 impact options."""
    main = "bat" if first == "bat" else "bowl"
    ranked = sorted(squad, key=lambda p: -skill(p, main))
    xi = []
    def take(ok, n):
        for p in ranked:
            if n <= 0 or len(xi) >= 11: return
            if p not in xi and ok(p) and not (p.get("is_overseas") and sum(bool(q.get("is_overseas")) for q in xi) >= 4):
                xi.append(p); n -= 1
    take(keeps, 1); take(bowls, 5 if first == "bat" else 6); take(lambda p: not bowls(p), 5); take(lambda p: True, 11)
    other = "bowl" if first == "bat" else "bat"
    subs = sorted((p for p in squad if p not in xi), key=lambda p: -skill(p, other))[:5]
    return {"xi": [p["name"] for p in xi], "subs": [p["name"] for p in subs]}

def _impact(xi, subs, kind, keep):
    """Bring in the best eligible sub for the weakest player, only if it improves the side."""
    for new in sorted(subs, key=lambda p: -skill(p, kind)):
        for old in sorted(xi, key=lambda p: skill(p, kind)):
            os = sum(bool(q.get("is_overseas")) for q in xi) - bool(old.get("is_overseas")) + bool(new.get("is_overseas"))
            if old is not keep and not keeps(old) and os <= 4 and skill(new, kind) > skill(old, kind):
                return [new if q is old else q for q in xi], f"{new['name']} for {old['name']}"
    return xi, ""

def _innings(bat, bowl, edge, target=None):
    order = sorted(bat, key=lambda p: -skill(p, "bat"))
    attack = sorted(bowl, key=lambda p: (not bowls(p), -skill(p, "bowl")))[:6]
    overs, last, runs, wk, i, ball = {}, None, 0, 0, 0, 0
    striker, other = 0, 1
    for over in range(20):
        opts = [p for p in attack if overs.get(p["name"], 0) < 4 and p is not last] or [p for p in bowl if p is not last]
        b = max(opts, key=lambda p: skill(p, "bowl") + random.random() * 12)
        overs[b["name"]] = overs.get(b["name"], 0) + 1; last = b
        for _ in range(6):
            need = (target - runs) / max(1, 120 - ball) * 6 if target else 9
            push = 1.35 if over >= 16 or need > 11 else 1.15 if over < 6 else 1.0
            if target and need < 6: push = .8
            d = (skill(order[striker], "bat") - skill(b, "bowl") + edge) / 100
            ball += 1
            if random.random() < max(.015, (.048 - d * .06) * push):
                wk += 1; i = max(striker, other) + 1
                if wk == 10: return runs, wk, ball
                striker = i
            else:
                r = random.choices(OUT, (max(5, 36 - d * 30), 37, 7, 1, max(3, 12 * push + d * 20), max(1, 5.5 * push + d * 14)))[0]
                runs += r
                if r % 2: striker, other = other, striker
            if target and runs >= target: return runs, wk, ball
        striker, other = other, striker
    return runs, wk, ball

def play(a, b, squads, sheets):
    """Simulate one match. Returns (winner, summary)."""
    first = random.choice((a, b)); second = b if first == a else a
    side = {}
    for t, kind in ((first, "bat"), (second, "bowl")):
        by = {p["name"]: p for p in squads[t]}
        s = sheets[t][kind]
        xi = [by[n] for n in s["xi"] if n in by]; subs = [by[n] for n in s["subs"] if n in by]
        bench = sorted((skill(p, "bat") + skill(p, "bowl") for p in squads[t] if p not in xi), reverse=True)[:7]
        side[t] = (xi, subs, (sum(bench) / 14 - 50) / 5 if bench else -5)
    (x1, s1, e1), (x2, s2, e2) = side[first], side[second]
    y1, imp1 = _impact(x1, s1, "bowl", None)   # bat-first side adds a bowler to defend
    y2, imp2 = _impact(x2, s2, "bat", None)    # chasing side adds a batter
    r1, w1, _ = _innings(x1, x2, e1 - e2)
    r2, w2, balls = _innings(y2, y1, e2 - e1, r1 + 1)
    if r2 > r1: win, how = second, f"by {10 - w2} wickets ({120 - balls} balls left)"
    elif r2 < r1: win, how = first, f"by {r1 - r2} runs"
    else: win, how = random.choice((a, b)), "in the Super Over"
    text = f"{first} {r1}/{w1}, {second} {r2}/{w2} ({balls // 6}.{balls % 6} ov). {win} won {how}."
    imps = [f"{t}: {m}" for t, m in ((first, imp1), (second, imp2)) if m]
    return win, text + (" Impact: " + "; ".join(imps) + "." if imps else "")
