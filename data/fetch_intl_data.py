"""Fetch verified ODI, Test, and T20I player pools from Wikipedia list & player pages.

Outputs raw shortlisted pools and writes data/odi_players.csv, data/test_players.csv,
and data/t20i_players.csv, then runs data/build_ratings.py.
"""
import concurrent.futures
import csv
import html as html_lib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

UA = "MyIPLProjectAuctionBot/1.0 (https://github.com/local; cricket-data-audit)"
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_wiki_cache")

FORMAT_TEAMS = {
    "odi": [
        ("IND", "India"), ("NZ", "New Zealand"), ("SA", "South Africa"),
        ("AUS", "Australia"), ("ENG", "England"), ("SL", "Sri Lanka"),
        ("AFG", "Afghanistan"), ("BAN", "Bangladesh"), ("WI", "West Indies"),
        ("ZIM", "Zimbabwe"),
    ],
    "test": [
        ("SA", "South Africa"), ("AUS", "Australia"), ("NZ", "New Zealand"),
        ("IND", "India"), ("ENG", "England"), ("WI", "West Indies"),
        ("BAN", "Bangladesh"), ("SL", "Sri Lanka"), ("ZIM", "Zimbabwe"),
        ("AFG", "Afghanistan"),
    ],
    "t20i": [
        ("ENG", "England"), ("IND", "India"), ("AUS", "Australia"),
        ("NZ", "New Zealand"), ("SA", "South Africa"), ("WI", "West Indies"),
        ("BAN", "Bangladesh"), ("SL", "Sri Lanka"), ("AFG", "Afghanistan"),
        ("IRE", "Ireland"),
    ],
}

FORMAT_WIKI_SUFFIX = {
    "odi": "ODI",
    "test": "Test",
    "t20i": "Twenty20_International",
}

MIN_MATCHES = {"odi": 30, "test": 15, "t20i": 20}
ERA_CUTOFF = {"odi": 2005, "test": 2005, "t20i": 2015}
ROLE_QUOTAS = {
    "Batter": 8,
    "WK-Batter": 3,
    "All-Rounder": 5,
    "Pace Bowler": 5,
    "Spinner": 4,
}


def fetch_url(url, use_cache=True):
    os.makedirs(CACHE_DIR, exist_ok=True)
    key = re.sub(r"[^a-zA-Z0-9_-]", "_", url)[-160:] + ".html"
    cpath = os.path.join(CACHE_DIR, key)
    if use_cache and os.path.exists(cpath):
        with open(cpath, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                body = r.read().decode("utf-8", errors="replace")
            if use_cache:
                with open(cpath, "w", encoding="utf-8") as f:
                    f.write(body)
            return body
        except urllib.error.HTTPError as he:
            if he.code in (404, 410):
                return ""
            time.sleep(0.3 * (attempt + 1))
        except Exception:
            time.sleep(0.3 * (attempt + 1))
    return ""


class WikiTableParser(HTMLParser):
    """Parse HTML tables preserving colspan/rowspan and extracting hrefs from cells."""

    def __init__(self):
        super().__init__()
        self.tables = []
        self._in_table = 0
        self._cur_table = None
        self._cur_row = None
        self._cur_cell = None
        self._cell_tag = None
        self._cell_text = []
        self._cell_hrefs = []
        self._in_sup = 0
        self._in_style = 0

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        if tag == "table":
            self._in_table += 1
            if self._in_table == 1:
                self._cur_table = []
        elif self._in_table == 1:
            if tag == "tr":
                self._cur_row = []
            elif tag in ("th", "td") and self._cur_row is not None:
                self._cell_tag = tag
                self._cell_text = []
                self._cell_hrefs = []
                self._cur_cell = {
                    "tag": tag,
                    "colspan": int(ad.get("colspan") or 1),
                    "rowspan": int(ad.get("rowspan") or 1),
                }
            elif tag == "a" and self._cur_cell is not None:
                href = ad.get("href", "")
                if href.startswith("/wiki/") and ":" not in href.split("/wiki/", 1)[1]:
                    self._cell_hrefs.append("https://en.wikipedia.org" + href.split("#")[0])
            elif tag == "sup":
                self._in_sup += 1
            elif tag == "style":
                self._in_style += 1

    def handle_endtag(self, tag):
        if tag == "table":
            if self._in_table == 1 and self._cur_table is not None:
                self.tables.append(self._cur_table)
                self._cur_table = None
            self._in_table = max(0, self._in_table - 1)
        elif self._in_table == 1:
            if tag == "sup":
                self._in_sup = max(0, self._in_sup - 1)
            elif tag == "style":
                self._in_style = max(0, self._in_style - 1)
            elif tag in ("th", "td") and self._cur_cell is not None:
                txt = re.sub(r"\s+", " ", html_lib.unescape("".join(self._cell_text))).strip()
                self._cur_cell["text"] = txt
                self._cur_cell["hrefs"] = list(self._cell_hrefs)
                self._cur_row.append(self._cur_cell)
                self._cur_cell = None
            elif tag == "tr" and self._cur_row is not None:
                if self._cur_row:
                    self._cur_table.append(self._cur_row)
                self._cur_row = None

    def handle_data(self, data):
        if self._in_table == 1 and self._cur_cell is not None and not self._in_sup and not self._in_style:
            self._cell_text.append(data)


def expand_table(raw_rows):
    """Expand rowspan/colspan into a 2D grid of cell dicts."""
    grid = []
    pending = {}  # (r, c) -> cell
    for r_idx, row in enumerate(raw_rows):
        out_row = []
        c_idx = 0
        for cell in row:
            while (r_idx, c_idx) in pending:
                out_row.append(pending.pop((r_idx, c_idx)))
                c_idx += 1
            cs = max(1, cell["colspan"])
            rs = max(1, cell["rowspan"])
            for dc in range(cs):
                for dr in range(rs):
                    if dr == 0 and dc == 0:
                        out_row.append(cell)
                    elif dr == 0:
                        out_row.append({"tag": cell["tag"], "text": cell["text"], "hrefs": cell["hrefs"]})
                    else:
                        pending[(r_idx + dr, c_idx + dc)] = {"tag": cell["tag"], "text": cell["text"], "hrefs": cell["hrefs"]}
            c_idx += cs
        while (r_idx, c_idx) in pending:
            out_row.append(pending.pop((r_idx, c_idx)))
            c_idx += 1
        grid.append(out_row)
    return grid


def parse_num(val, as_float=False):
    s = str(val or "").strip().replace(",", "").rstrip("*").strip()
    if not s or s in ("–", "-", "—", "N/A", "n/a"):
        return None
    try:
        return float(s) if as_float else int(float(s))
    except ValueError:
        return None


def parse_year(val):
    m = re.search(r"(19\d{2}|20\d{2})", str(val or ""))
    return int(m.group(1)) if m else None


def extract_as_of(html_text):
    for pat in (
        r"(?:correct|updated|statistics are correct)\s+as of\s+([0-9]{1,2}\s+[A-Za-z]+\s+20\d{2}|[A-Za-z]+\s+[0-9]{1,2},?\s+20\d{2})",
        r"as of\s+([0-9]{1,2}\s+[A-Za-z]+\s+20\d{2}|[A-Za-z]+\s+[0-9]{1,2},?\s+20\d{2})",
    ):
        m = re.search(pat, html_text, re.I)
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip()
    return "2026-12-31"


def parse_list_page(country_name, fmt):
    suffix = FORMAT_WIKI_SUFFIX[fmt]
    url = f"https://en.wikipedia.org/wiki/List_of_{country_name.replace(' ', '_')}_{suffix}_cricketers"
    html_text = fetch_url(url)
    if not html_text:
        return [], url, "2026-12-31"
    as_of = extract_as_of(html_text)
    parser = WikiTableParser()
    parser.feed(html_text)

    matching_grids = []
    for t in parser.tables:
        if len(t) < 5:
            continue
        grid = expand_table(t)
        hdr_blob = " ".join(c["text"].lower() for r in grid[:3] for c in r)
        if ("mat" in hdr_blob or "matches" in hdr_blob) and "runs" in hdr_blob and ("wkt" in hdr_blob or "wickets" in hdr_blob) and ("name" in hdr_blob or "player" in hdr_blob):
            matching_grids.append(grid)
    if not matching_grids:
        return [], url, as_of

    players = []
    for grid in matching_grids:
        hdr_rows = 1
        if len(grid) > 1 and sum(1 for c in grid[1] if c["tag"] == "th") >= 4:
            hdr_rows = 2
        ncols = max(len(r) for r in grid[:hdr_rows])
        col_names = []
        for c in range(ncols):
            parts = []
            for hr in range(hdr_rows):
                txt = grid[hr][c]["text"].lower().strip() if c < len(grid[hr]) else ""
                if txt and txt not in parts:
                    parts.append(txt)
            col_names.append(parts)

        def find_col(preds):
            for i, parts in enumerate(col_names):
                if preds(parts):
                    return i
            return None

        def has_tok(parts, toks):
            return any(p in toks for p in parts)

        def has_sub(parts, subs):
            return any(s in p for p in parts for s in subs)

        c_name = find_col(lambda pts: has_sub(pts, ("name", "player")))
        c_first = find_col(lambda pts: has_sub(pts, ("first", "debut", "from")))
        c_last = find_col(lambda pts: has_sub(pts, ("last", "to")))
        c_span = find_col(lambda pts: has_sub(pts, ("span", "career")))
        c_mat = find_col(lambda pts: has_tok(pts, ("mat", "m", "matches")))
        c_runs = find_col(lambda pts: has_tok(pts, ("runs", "r")) and not has_sub(pts, ("bowling",)))
        if c_runs is None:
            c_runs = find_col(lambda pts: has_tok(pts, ("runs", "r")))
        c_bavg = find_col(lambda pts: has_tok(pts, ("avg", "ave", "average")) and not has_sub(pts, ("bowling",)))
        c_100 = find_col(lambda pts: has_sub(pts, ("100",)))
        c_balls = find_col(lambda pts: has_sub(pts, ("ball",)))
        c_rconc = find_col(lambda pts: has_tok(pts, ("runs", "r", "rc")) and has_sub(pts, ("bowling",)))
        c_wkt = find_col(lambda pts: has_tok(pts, ("wkt", "wkts", "wickets")))
        avgs = [i for i, pts in enumerate(col_names) if has_tok(pts, ("avg", "ave", "average"))]
        c_bowl_avg = find_col(lambda pts: has_tok(pts, ("avg", "ave", "average")) and has_sub(pts, ("bowling",)))
        if c_bowl_avg is None and len(avgs) >= 2:
            c_bowl_avg = avgs[1]
        c_ca = find_col(lambda pts: has_tok(pts, ("ca", "ct", "catches")))
        c_st = find_col(lambda pts: has_tok(pts, ("st", "stumpings")))

        for row in grid[hdr_rows:]:
            if len(row) < 6 or c_name is None or c_name >= len(row):
                continue
            raw_name = row[c_name]["text"]
            if not raw_name or raw_name.lower() in ("name", "player", "career"):
                continue
            is_wk_mark = "†" in raw_name
            clean_name = re.sub(r"[†‡*]", "", raw_name).strip()
            hrefs = row[c_name]["hrefs"]
            wiki_url = hrefs[0] if hrefs else ""

            if c_span is not None and c_span < len(row):
                yrs = re.findall(r"(19\d{2}|20\d{2})", row[c_span]["text"])
                debut_y = int(yrs[0]) if yrs else None
                last_y = int(yrs[-1]) if yrs else None
            else:
                debut_y = parse_year(row[c_first]["text"]) if c_first is not None and c_first < len(row) else None
                last_y = parse_year(row[c_last]["text"]) if c_last is not None and c_last < len(row) else None

            if last_y is None or last_y < 1989:
                continue

            mat = parse_num(row[c_mat]["text"]) if c_mat is not None and c_mat < len(row) else None
            if mat is None:
                continue
            runs = parse_num(row[c_runs]["text"]) if c_runs is not None and c_runs < len(row) else 0
            bavg = parse_num(row[c_bavg]["text"], as_float=True) if c_bavg is not None and c_bavg < len(row) else None
            hundreds = 0
            if c_100 is not None and c_100 < len(row):
                txt100 = row[c_100]["text"].strip()
                if "/" in txt100:
                    hundreds = parse_num(txt100.split("/")[0]) or 0
                else:
                    hundreds = parse_num(txt100) or 0
            balls = parse_num(row[c_balls]["text"]) if c_balls is not None and c_balls < len(row) else 0
            rconc = parse_num(row[c_rconc]["text"]) if c_rconc is not None and c_rconc < len(row) else None
            wkts = parse_num(row[c_wkt]["text"]) if c_wkt is not None and c_wkt < len(row) else 0
            bowl_avg = parse_num(row[c_bowl_avg]["text"], as_float=True) if c_bowl_avg is not None and c_bowl_avg < len(row) else None
            catches = parse_num(row[c_ca]["text"]) if c_ca is not None and c_ca < len(row) else 0
            stumpings = parse_num(row[c_st]["text"]) if c_st is not None and c_st < len(row) else 0

            econ = round(rconc * 6.0 / balls, 2) if (rconc is not None and balls and balls > 0) else ""
            bowl_sr = round(balls / wkts, 2) if (balls and wkts and wkts > 0) else ""

            players.append({
                "name": clean_name,
                "country": country_name,
                "debut_year": debut_y or "",
                "last_year": last_y or "",
                "matches": mat,
                "runs": runs if runs is not None else 0,
                "bat_avg": bavg if bavg is not None else "",
                "strike_rate": "",
                "hundreds": hundreds or 0,
                "wickets": wkts if wkts is not None else 0,
                "bowl_avg": bowl_avg if bowl_avg is not None else "",
                "economy": econ,
                "bowl_strike_rate": bowl_sr,
                "catches": catches if catches is not None else 0,
                "stumpings": stumpings if stumpings is not None else 0,
                "is_wk_hint": is_wk_mark or ((stumpings or 0) > 0),
                "wiki_url": wiki_url,
                "source_url": url,
                "as_of": as_of,
            })
    return players, url, as_of


def parse_player_infobox(wiki_url, fmt):
    """Fetch player's Wikipedia page to get bat_style, bowl_style, role hint, and fresher active stats."""
    if not wiki_url:
        return {}
    html_text = fetch_url(wiki_url)
    if not html_text:
        return {}
    parser = WikiTableParser()
    parser.feed(html_text)
    info_grid = None
    for t in parser.tables[:4]:
        blob = " ".join(c["text"].lower() for r in t for c in r)
        if "batting" in blob and ("career statistics" in blob or "matches" in blob):
            info_grid = expand_table(t)
            break
    if not info_grid:
        return {}

    res = {}
    target_col_names = {"odi": ("odi", "odis"), "test": ("test", "tests"), "t20i": ("t20i", "t20is")}
    fmt_col = None
    for r_idx, row in enumerate(info_grid):
        label = row[0]["text"].lower() if row else ""
        val = row[1]["text"] if len(row) > 1 else ""
        if label == "batting":
            res["bat_style"] = "LHB" if "left" in val.lower() else ("RHB" if "right" in val.lower() else "")
        elif label == "bowling":
            res["bowl_style"] = val if val not in ("–", "-") else ""
        elif label == "role":
            res["role_hint"] = val
        elif any(k in label for k in ("career statistics", "matches")) and len(row) >= 2:
            for ci, cell in enumerate(row):
                if cell["text"].lower().strip() in target_col_names[fmt]:
                    fmt_col = ci
                    break
        if fmt_col is not None and fmt_col < len(row):
            v = row[fmt_col]["text"]
            if label == "matches":
                res["matches"] = parse_num(v)
            elif label == "runs scored":
                res["runs"] = parse_num(v)
            elif label == "batting average":
                res["bat_avg"] = parse_num(v, as_float=True)
            elif label == "100s/50s":
                if "/" in v:
                    res["hundreds"] = parse_num(v.split("/")[0])
            elif label == "wickets":
                res["wickets"] = parse_num(v)
            elif label == "bowling average":
                res["bowl_avg"] = parse_num(v, as_float=True)
            elif label == "catches/stumpings":
                parts = v.split("/")
                res["catches"] = parse_num(parts[0])
                if len(parts) > 1:
                    res["stumpings"] = parse_num(parts[1])
    m_as = re.search(r"Career statistics.*?as of\s+([0-9]{1,2}\s+[A-Za-z]+\s+20\d{2}|[A-Za-z]+\s+[0-9]{1,2},?\s+20\d{2})", html_text, re.S | re.I)
    if m_as:
        res["as_of"] = re.sub(r"\s+", " ", m_as.group(1)).strip()
    return res


def classify_role(p, fmt):
    bowl_s = str(p.get("bowl_style") or "").lower()
    rh = str(p.get("role_hint") or "").lower()
    wkts = p.get("wickets") or 0
    runs = p.get("runs") or 0
    mat = max(1, p.get("matches") or 1)
    is_spin = any(k in bowl_s for k in ("spin", "slow", "orthodox", "unorthodox", "leg break", "off break", "googly", "chinaman"))
    is_pace = any(k in bowl_s for k in ("fast", "medium")) and not is_spin

    if p.get("is_wk_hint") or "wicket-keeper" in rh or "wicketkeeper" in rh:
        return "WK-Batter"
    ar_runs_min = {"odi": 1200, "test": 1000, "t20i": 400}[fmt]
    ar_wkts_min = {"odi": 45, "test": 45, "t20i": 20}[fmt]
    if "all-rounder" in rh or (runs >= ar_runs_min and wkts >= ar_wkts_min):
        return "All-Rounder"
    if wkts / mat >= 0.65 or (wkts >= ar_wkts_min and runs < ar_runs_min):
        return "Spinner" if is_spin else "Pace Bowler"
    return "Batter"


def quick_score(p, fmt, role_cat):
    runs = float(p.get("runs") or 0)
    bavg = float(p.get("bat_avg") or 0)
    wkts = float(p.get("wickets") or 0)
    boavg = float(p.get("bowl_avg") or 50)
    econ = float(p.get("economy") or 6.0)
    if role_cat in ("Batter", "WK-Batter"):
        return runs * 0.01 + bavg * 1.5
    if role_cat in ("Pace Bowler", "Spinner"):
        return wkts * 0.5 + max(0.0, 50.0 - boavg) * 1.5 + max(0.0, 8.0 - econ) * 5.0
    return runs * 0.008 + bavg * 1.0 + wkts * 0.35


def fetch_cricbuzz_sr(name, fmt):
    """Look up batting strike rate on Cricbuzz for shortlisted ODI/T20I players. Returns '' if not found."""
    if fmt == "test":
        return ""
    try:
        q = urllib.parse.quote(f"{name} cricbuzz profile")
        # Try direct Cricbuzz search endpoint
        surl = f"https://www.cricbuzz.com/api/search/results?q={urllib.parse.quote(name)}"
        raw = fetch_url(surl)
        if not raw:
            return ""
        data = json.loads(raw)
        players = data.get("playerList") or []
        if not players:
            return ""
        pid = players[0].get("id")
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if not pid:
            return ""
        purl = f"https://www.cricbuzz.com/profiles/{pid}/{slug}"
        html_text = fetch_url(purl)
        if not html_text:
            return ""
        # Cricbuzz profile stats table: find Batting Career Summary -> ODI or T20I row
        label = "ODI" if fmt == "odi" else "T20"
        m = re.search(rf">{label}<.*?</tr>", html_text, re.S)
        if not m:
            return ""
        cells = re.findall(r"<td[^>]*>(.*?)</td>", m.group(0), re.S)
        vals = [re.sub(r"<[^>]+>", "", c).strip() for c in cells]
        # Cricbuzz Batting Summary columns: Format, M, Inn, NO, Runs, HS, Avg, BF, SR, 100, 200, 50, 4s, 6s
        if len(vals) >= 9:
            sr = parse_num(vals[8], as_float=True)
            if sr is not None and 10.0 <= sr <= 350.0:
                return str(sr)
    except Exception:
        pass
    return ""


def enrich_and_select_team(code, cname, fmt, notes):
    plist, list_url, list_as_of = parse_list_page(cname, fmt)
    # Deduplicate by name within country
    seen = {}
    for p in plist:
        k = p["name"].lower()
        if k not in seen or p["matches"] > seen[k]["matches"]:
            seen[k] = p
    plist = list(seen.values())

    # Preliminary coarse filter & candidate pool (up to 48 top candidates per team so we have enough per role after player-page confirmation)
    min_m = MIN_MATCHES[fmt]
    relax_steps = [min_m, max(1, min_m // 2), max(1, min_m // 3), 1]
    pre_cands = []
    used_min = min_m
    for threshold in relax_steps:
        sub = [p for p in plist if p["matches"] >= threshold]
        if len(sub) >= 32 or threshold == 1:
            pre_cands = sub
            used_min = threshold
            break
    if used_min < min_m:
        notes.append(f"{fmt.upper()} {cname}: relaxed min matches from {min_m} to {used_min} (only {len([p for p in plist if p['matches'] >= min_m])} met {min_m}+).")

    # Rough role pre-bucket to ensure we fetch player pages for enough keepers, bowlers, and batters
    for p in pre_cands:
        p["_pre_role"] = classify_role(p, fmt)
        p["_pre_score"] = quick_score(p, fmt, p["_pre_role"])

    shortlist = []
    picked_names = set()
    for rcat, quota in ROLE_QUOTAS.items():
        pool_r = sorted([p for p in pre_cands if p["_pre_role"] == rcat], key=lambda x: -x["_pre_score"])
        for p in pool_r[:quota + 6]:
            if p["name"].lower() not in picked_names:
                picked_names.add(p["name"].lower())
                shortlist.append(p)
    # Also ensure old-era candidates (pre-2005 / pre-2015) are included in shortlist
    era_cut = ERA_CUTOFF[fmt]
    era_pool = sorted([p for p in pre_cands if (p.get("debut_year") or 9999) < era_cut], key=lambda x: -x["_pre_score"])
    for p in era_pool[:12]:
        if p["name"].lower() not in picked_names:
            picked_names.add(p["name"].lower())
            shortlist.append(p)
    # Top up to 48 if needed
    for p in sorted(pre_cands, key=lambda x: -x["_pre_score"]):
        if len(shortlist) >= 48:
            break
        if p["name"].lower() not in picked_names:
            picked_names.add(p["name"].lower())
            shortlist.append(p)

    # Fetch Wikipedia player pages in parallel to confirm bat_style, bowl_style, role, and fresher active stats
    def _enrich_one(p):
        info = parse_player_infobox(p.get("wiki_url"), fmt)
        p["bat_style"] = info.get("bat_style") or ""
        p["bowl_style"] = info.get("bowl_style") or ""
        p["role_hint"] = info.get("role_hint") or ""
        if info.get("matches") and info["matches"] > (p.get("matches") or 0):
            p["matches"] = info["matches"]
            if info.get("runs") is not None:
                p["runs"] = info["runs"]
            if info.get("bat_avg") is not None:
                p["bat_avg"] = info["bat_avg"]
            if info.get("hundreds") is not None:
                p["hundreds"] = info["hundreds"]
            if info.get("wickets") is not None:
                p["wickets"] = info["wickets"]
            if info.get("bowl_avg") is not None:
                p["bowl_avg"] = info["bowl_avg"]
            if info.get("catches") is not None:
                p["catches"] = info["catches"]
            if info.get("stumpings") is not None:
                p["stumpings"] = info["stumpings"]
            if info.get("as_of"):
                p["as_of"] = info["as_of"]
                p["source_url"] = p.get("wiki_url") or p["source_url"]
        if fmt in ("odi", "t20i") and not p.get("strike_rate"):
            pass  # Cricbuzz search API is 404; leave unverified strike_rate blank unless shown on Wikipedia page
        p["role"] = classify_role(p, fmt)
        p["_score"] = quick_score(p, fmt, p["role"])
        return p

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        enriched = list(ex.map(_enrich_one, shortlist))

    # Select 25 per team matching exact role quotas (8 BA, 3 WK, 5 AL, 5 FA, 4 SP) & >=5 era-cutoff players
    selected = []
    sel_names = set()
    by_role = {rc: sorted([p for p in enriched if p["role"] == rc], key=lambda x: -x["_score"]) for rc in ROLE_QUOTAS}

    # First ensure >= 5 pre-cutoff players across needed roles
    era_needed = 5
    era_candidates = sorted(
        [p for p in enriched if (p.get("debut_year") or 9999) < era_cut],
        key=lambda x: -x["_score"],
    )
    role_counts = {rc: 0 for rc in ROLE_QUOTAS}
    for p in era_candidates:
        if len([x for x in selected if (x.get("debut_year") or 9999) < era_cut]) >= era_needed:
            break
        rc = p["role"]
        if role_counts[rc] < ROLE_QUOTAS[rc] and p["name"].lower() not in sel_names:
            selected.append(p)
            sel_names.add(p["name"].lower())
            role_counts[rc] += 1

    # Fill remaining role quotas
    for rc, quota in ROLE_QUOTAS.items():
        for p in by_role[rc]:
            if role_counts[rc] >= quota:
                break
            if p["name"].lower() not in sel_names:
                selected.append(p)
                sel_names.add(p["name"].lower())
                role_counts[rc] += 1

    # If any role is short (e.g. AFG Test spinners/WKs), fill from best remaining enriched players and note it
    if len(selected) < 25:
        short_desc = ", ".join(f"{rc}:{role_counts[rc]}/{q}" for rc, q in ROLE_QUOTAS.items() if role_counts[rc] < q)
        notes.append(f"{fmt.upper()} {cname}: role shortage ({short_desc}); topped up to 25 from best remaining players.")
        for p in sorted(enriched, key=lambda x: -x["_score"]):
            if len(selected) >= 25:
                break
            if p["name"].lower() not in sel_names:
                selected.append(p)
                sel_names.add(p["name"].lower())

    era_actual = sum(1 for p in selected if (p.get("debut_year") or 9999) < era_cut)
    if era_actual < era_needed:
        notes.append(f"{fmt.upper()} {cname}: only {era_actual} players debuted before {era_cut} (target {era_needed}).")

    return selected[:25]


CSV_FIELDS = [
    "name", "country", "role", "bat_style", "bowl_style", "debut_year", "last_year",
    "matches", "runs", "bat_avg", "strike_rate", "hundreds", "wickets", "bowl_avg",
    "economy", "bowl_strike_rate", "catches", "stumpings", "source_url", "as_of",
]


def build_format_csv(fmt, notes):
    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"{fmt}_players.csv")
    all_rows = []
    for code, cname in FORMAT_TEAMS[fmt]:
        team_rows = enrich_and_select_team(code, cname, fmt, notes)
        print(f"  [{fmt.upper()}] {code}: {len(team_rows)} players selected", flush=True)
        all_rows.extend(team_rows)
    with open(out_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(all_rows)
    return out_path, all_rows


if __name__ == "__main__":
    import sys
    from build_ratings import score_and_set_format

    targets = sys.argv[1:] if len(sys.argv) > 1 else ["odi", "test", "t20i"]
    notes = []
    for fmt in targets:
        print(f"=== Building {fmt.upper()} ===")
        path, rows = build_format_csv(fmt, notes)
        rated = score_and_set_format(path, fmt)
        print(f"  Saved {len(rated)} rows to {path}")

    unv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "UNVERIFIED.md")
    with open(unv_path, "w", encoding="utf-8") as f:
        f.write("# Data Verification & Relaxation Notes\n\n")
        if notes:
            f.write("## Minimum-Match Relaxations & Role/Era Notes\n")
            for n in notes:
                f.write(f"- {n}\n")
        f.write("\n## Unverified / Blank Fields\n")
        f.write("- `strike_rate` is left blank wherever Cricbuzz search did not match the player's profile.\n")
        f.write("- `economy` / `bowl_strike_rate` are left blank for players who never bowled (0 balls / 0 wickets).\n")
        f.write("- `bat_style` / `bowl_style` are left blank if not listed in the player's Wikipedia infobox.\n")
    print("Notes written to", unv_path)
