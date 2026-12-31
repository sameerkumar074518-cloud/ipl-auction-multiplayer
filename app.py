import os
import re
import csv
import io
import json
import random
import secrets
import time
import uuid
import string
import threading
import math
import contextvars
import logging
import pandas as pd
from flask import Flask, render_template, request, jsonify, send_from_directory, Response, g
import match_sim
from flask_socketio import SocketIO, emit, join_room, leave_room
from werkzeug.local import LocalProxy
from openai import OpenAI

# --- CONFIGURATION ---
if os.path.exists('.env'):
    with open('.env', 'r', encoding='utf-8') as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith('#') and '=' in _line:
                _k, _v = _line.split('=', 1)
                os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

_DEFAULT_SECRET_KEY = 'ipl-auction-multiplayer-secret'
_secret_key = os.getenv('SECRET_KEY') or _DEFAULT_SECRET_KEY
if _secret_key == _DEFAULT_SECRET_KEY:
    if os.getenv('FLASK_ENV') == 'production':
        raise RuntimeError("SECRET_KEY must be set when FLASK_ENV=production")
    logging.warning("SECRET_KEY is using the insecure development default; set SECRET_KEY in production.")

_cors_raw = os.getenv('CORS_ALLOWED_ORIGINS', '*').strip()
_cors_origins = '*' if _cors_raw == '*' else [o.strip() for o in _cors_raw.split(',') if o.strip()]
if _cors_origins == '*' and os.getenv('FLASK_ENV') == 'production':
    logging.warning("CORS_ALLOWED_ORIGINS is '*' in production; restrict it to trusted origins.")

app = Flask(__name__, template_folder='templates', static_folder='static')
app.config['SECRET_KEY'] = _secret_key
socketio = SocketIO(app, cors_allowed_origins=_cors_origins, async_mode='threading')

from routes.pages import pages_bp
from routes.post_auction import create_post_auction_bp
app.register_blueprint(pages_bp)
class _AppProxy:
    def __getattr__(self, name):
        return globals()[name]
app.register_blueprint(create_post_auction_bp(_AppProxy()))

API_KEY = os.getenv('API_KEY')
client = OpenAI(base_url="https://integrate.api.nvidia.com/v1", api_key=API_KEY) if API_KEY else None

# ─── IPL 2025 REALISTIC RETAINED SQUADS ───────────────────────────────────────
RETAINED_PLAYERS = {
    "CSK": [
        {"name": "Ravindra Jadeja",  "price": 1800, "role": "All-Rounder",  "is_overseas": False, "bat_style": "LHB", "bowl_style": "LA Slow Orthodox"},
        {"name": "Ruturaj Gaikwad",  "price": 1800, "role": "Batter",       "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Off Spin"},
        {"name": "Matheesha Pathirana","price":1300, "role": "Bowler",       "is_overseas": True,  "bat_style": "RHB", "bowl_style": "RA Fast"},
        {"name": "Shivam Dube",      "price": 1200, "role": "All-Rounder",  "is_overseas": False, "bat_style": "LHB", "bowl_style": "RA Fast Medium"},
         {"name": "MS Dhoni",         "price": 400, "role": "WK-Batter",    "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Medium"}
    ],
    "DC": [
        {"name": "Axar Patel",        "price": 1650, "role": "All-Rounder", "is_overseas": False, "bat_style": "LHB", "bowl_style": "LA Slow Orthodox"},
        {"name": "Kuldeep Yadav",     "price": 1350, "role": "Bowler",      "is_overseas": False, "bat_style": "LHB", "bowl_style": "LA Wrist Spin"},
        {"name": "Tristan Stubbs",    "price":  1000, "role": "WK-Batter",      "is_overseas": True,  "bat_style": "RHB", "bowl_style": ""},
        {"name": "Abhishek Porel",    "price":  400, "role": "WK-Batter",      "is_overseas": False,  "bat_style": "RHB", "bowl_style": ""}
    ],
    "GT": [
        {"name": "Rashid Khan",     "price": 1800, "role": "Bowler",       "is_overseas": True,  "bat_style": "RHB", "bowl_style": "RA Leg Spin"},
        {"name": "Shubman Gill",    "price": 1700, "role": "Batter",       "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Off Spin"},
        {"name": "Sai Sudharsan",   "price":  850, "role": "Batter",       "is_overseas": False, "bat_style": "LHB", "bowl_style": "LA Slow"},
        {"name": "Shahrukh Khan",   "price":  400, "role": "Batter",       "is_overseas": False, "bat_style": "RHB", "bowl_style": ""},
        {"name": "Rahul Tewatia",   "price":  400, "role": "All-Rounder",  "is_overseas": False, "bat_style": "LHB", "bowl_style": "RA Leg Spin"}
    ],
    "KKR": [
        {"name": "Rinku Singh",          "price": 1300, "role": "Batter",      "is_overseas": False, "bat_style": "LHB", "bowl_style": ""},
        {"name": "Varun Chakaravarthy",  "price": 1200, "role": "Bowler",      "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Mystery Spin"},
        {"name": "Sunil Narine",         "price": 1200, "role": "All-Rounder", "is_overseas": True,  "bat_style": "LHB", "bowl_style": "RA Off Spin"},
        {"name": "Andre Russell",        "price": 1200, "role": "All-Rounder", "is_overseas": True,  "bat_style": "RHB", "bowl_style": "RA Fast Medium"},
        {"name": "Harshit Rana",         "price":  400, "role": "Bowler",      "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Fast"},
        {"name": "Ramandeep Singh",      "price":  400, "role": "All-Rounder", "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Fast Medium"},
    ],
    "LSG": [
        {"name": "Nicholas Pooran", "price": 2100, "role": "WK-Batter",   "is_overseas": True,  "bat_style": "LHB", "bowl_style": ""},
        {"name": "Ravi Bishnoi",    "price": 1100, "role": "Bowler",      "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Leg Spin"},
        {"name": "Mayank Yadav",    "price": 1100, "role": "Bowler",      "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Fast"},
        {"name": "Mohsin Khan",     "price":  400, "role": "Bowler",      "is_overseas": False, "bat_style": "RHB", "bowl_style": "LA Fast Medium"},
        {"name": "Ayush Badoni",    "price":  400, "role": "Batter",      "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Off Spin"},
    ],
    "MI": [
        {"name": "Jasprit Bumrah",    "price": 1800, "role": "Bowler",      "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Fast"},
        {"name": "Suryakumar Yadav",  "price": 1635, "role": "Batter",     "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Medium"},
        {"name": "Hardik Pandya",     "price": 1635, "role": "All-Rounder","is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Fast Medium"},
        {"name": "Rohit Sharma",      "price": 1630, "role": "Batter",     "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Off Spin"},
        {"name": "Tilak Varma",       "price": 800, "role": "Batter",     "is_overseas": False, "bat_style": "LHB", "bowl_style": "LA Slow"},
    ],
    "PBKS": [
        {"name": "Shashank Singh",    "price":  500, "role": "Batter",     "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Off Spin"},
        {"name": "Prabhsimran Singh", "price":  400, "role": "WK-Batter",  "is_overseas": False, "bat_style": "RHB", "bowl_style": ""},
    ],
    "RCB": [
        {"name": "Virat Kohli",    "price": 2100, "role": "Batter",  "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Medium"},
        {"name": "Rajat Patidar", "price": 1100, "role": "Batter",  "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Off Spin"},
        {"name": "Yash Dayal",    "price":  500, "role": "Bowler",  "is_overseas": False, "bat_style": "LHB", "bowl_style": "LA Fast Medium"},
    ],
    "RR": [
        {"name": "Sanju Samson",    "price": 1800, "role": "WK-Batter",  "is_overseas": False, "bat_style": "RHB", "bowl_style": ""},
        {"name": "Yashasvi Jaiswal","price": 1800, "role": "Batter",     "is_overseas": False, "bat_style": "LHB", "bowl_style": "LA Slow"},
        {"name": "Riyan Parag",     "price": 1400, "role": "Batter",     "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Leg Spin"},
        {"name": "Dhruv Jurel",     "price": 1400, "role": "WK-Batter",  "is_overseas": False, "bat_style": "RHB", "bowl_style": ""},
        {"name": "Shimron Hetmyer", "price": 1100, "role": "Batter",     "is_overseas": True,  "bat_style": "LHB", "bowl_style": ""},
        {"name": "Sandeep Sharma",  "price": 400, "role": "Bowler",     "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Fast Medium"}
    ],
    "SRH": [
        {"name": "Heinrich Klaasen",     "price": 2300, "role": "WK-Batter",   "is_overseas": True,  "bat_style": "RHB", "bowl_style": ""},
        {"name": "Pat Cummins",          "price": 1800, "role": "Bowler",      "is_overseas": True,  "bat_style": "RHB", "bowl_style": "RA Fast"},
        {"name": "Travis Head",          "price": 1400, "role": "Batter",      "is_overseas": True,  "bat_style": "LHB", "bowl_style": "RA Off Spin"},
        {"name": "Abhishek Sharma",      "price": 1400, "role": "Batter",      "is_overseas": False, "bat_style": "LHB", "bowl_style": "LA Slow"},
        {"name": "Nitish Kumar Reddy",   "price":  600, "role": "All-Rounder", "is_overseas": False, "bat_style": "RHB", "bowl_style": "RA Fast Medium"},
    ],
}

# Realistic post-retention budgets (in Lakhs)
INITIAL_BUDGETS = {
    "CSK": 6500, "DC": 8300, "GT": 7900, "KKR": 6100,
    "LSG": 7900, "MI": 5500, "PBKS": 12050, "RCB": 9300,
    "RR": 5100, "SRH": 5500,
}

# Team colors for UI
TEAM_COLORS = {
    "CSK":  {"primary": "#F5C518", "secondary": "#0D3B76", "accent": "#F5C518"},
    "DC":   {"primary": "#0095D8", "secondary": "#FF5E5E", "accent": "#0095D8"},
    "GT":   {"primary": "#5E5B6B", "secondary": "#E6C200", "accent": "#E6C200"},
    "KKR":  {"primary": "#6B4C9A", "secondary": "#FFD700", "accent": "#FFD700"},
    "LSG":  {"primary": "#A0C3F1", "secondary": "#002147", "accent": "#A0C3F1"},
    "MI":   {"primary": "#0066CC", "secondary": "#FFD700", "accent": "#FFD700"},
    "PBKS": {"primary": "#ED1B24", "secondary": "#DCDDDF", "accent": "#DCDDDF"},
    "RCB":  {"primary": "#EC1C24", "secondary": "#000000", "accent": "#F7A721"},
    "RR":   {"primary": "#254AA5", "secondary": "#FF69B4", "accent": "#FF69B4"},
    "SRH":  {"primary": "#F26522", "secondary": "#000000", "accent": "#F26522"},
}

# ─── HOME GROUND + PITCH PROFILE ──────────────────────────────────────────────
# Influences spin vs pace weighting for each team - REAL IPL STADIUM CHARACTERISTICS
TEAM_PITCH_PROFILE = {
    "CSK":  {"ground": "Chepauk, Chennai",     "type": "spin_paradise",    "spin_pref": 0.90, "pace_pref": 0.50, "bat_first": True, "desc": "Spin graveyard, technical batsmen needed, 120-150 scores, 4 spinners normal"},
    "DC":   {"ground": "Arun Jaitley, Delhi",  "type": "spin_friendly",         "spin_pref": 0.75, "pace_pref": 0.65, "bat_first": False, "desc": "Spin-friendly with dew, mix of explosive + technical batsmen, batting depth critical"},
    "GT":   {"ground": "Narendra Modi, Ahmd",  "type": "big_ground_flat",     "spin_pref": 0.65, "pace_pref": 0.70, "bat_first": False, "desc": "Large boundaries, muscular power needed, flat with bounce, pace helpful"},
    "KKR":  {"ground": "Eden Gardens, Kolkata","type": "bowling_paradise",    "spin_pref": 0.60, "pace_pref": 0.85, "bat_first": False, "desc": "Swing/seam heaven, 140-150 scores, pace bowlers dominate, technical batsmen needed"},
    "LSG":  {"ground": "BRSABV, Lucknow",      "type": "unpredictable", "spin_pref": 0.70, "pace_pref": 0.70, "bat_first": False, "desc": "Unpredictable pitch - 200+ or 120-130, needs balanced team with all types"},
    "MI":   {"ground": "Wankhede, Mumbai",     "type": "dual_nature",    "spin_pref": 0.65, "pace_pref": 0.75, "bat_first": False, "desc": "Red soil=pace, Black soil=spin, large dew factor, 170-180 scores, chasing key"},
    "PBKS": {"ground": "IS Bindra, Mohali",     "type": "batting_heaven",        "spin_pref": 0.40, "pace_pref": 0.50, "bat_first": False, "desc": "Pure flat track, batting paradise, deadliest for bowlers, 200+ scores"},
    "RCB":  {"ground": "Chinnaswamy, Bengaluru","type":"batting_paradise",  "spin_pref": 0.50, "pace_pref": 0.60, "bat_first": False, "desc": "Explosive batters paradise, hard hitters crucial, death specialists needed"},
    "RR":   {"ground": "Sawai MS, Jaipur",     "type": "spin_to_win",         "spin_pref": 0.85, "pace_pref": 0.50, "bat_first": True, "desc": "Very large ground, spin to win is key, technical batsmen needed"},
    "SRH":  {"ground": "Rajiv Gandhi, Hydrbd", "type": "flat_high_scoring",    "spin_pref": 0.60, "pace_pref": 0.80, "bat_first": False, "desc": "Flat track, very high scoring, early bounce and swing, premium fast bowlers + explosive batters"},
}

# ─── PLAYING XI ROLE REQUIREMENTS ─────────────────────────────────────────────
# Each team's ideal XI composition they're building toward
# These are MINIMUM counts in the 25-man squad to support a balanced XI
SQUAD_COMPOSITION_TARGETS = {
    # role: (min_in_squad, max_in_squad, xi_slots, priority)
    "WK-Batter":    {"min": 2,  "max": 3,  "xi_slots": 1, "priority": "critical"},
    "Batter":       {"min": 5,  "max": 8,  "xi_slots": 4, "priority": "high"},
    "All-Rounder":  {"min": 3,  "max": 5,  "xi_slots": 2, "priority": "high"},
    "Bowler":       {"min": 5,  "max": 8,  "xi_slots": 4, "priority": "high"},
}

# ─── DETAILED TEAM STRATEGIES ─────────────────────────────────────────────────
TEAM_STRATEGIES = {
    "CSK": {
        "persona": "Chennai Super Kings - 'Daddy's Army'. Trust experience over youth (30+). Chepauk is spin paradise. NZ overseas preference (coach influence). Budget-friendly, distribute evenly, never overpay. Complete 25-squad with domestic backups. All-rounders critical.",
        "home_pitch": "Chepauk SPIN TRACK - spin graveyard, 120-150 scores, 4 spinners normal, technical batsmen",
        "xi_template": "Technical openers + Experienced middle-order + Dhoni(WK/finisher) + Jadeja(spin AR) + 3-4 spinners + Pathirana + 1 pacer",
        "captain_profile": "Ruturaj Gaikwad is captain - experienced team, quality spinners, all-rounders.",
        "bidding_style": "conservative_experienced",
        "spend_philosophy": "Budget-friendly balanced distribution. Trust experience (30+ age). NZ overseas preference. Don't spend big on single player. Complete 25-member squad with domestic uncapped backups at base price. All-rounders are focus area.",
        "urgency_roles": ["Spinner", "All-Rounder", "Technical Batter", "NZ Player", "Experienced Player"],
        "avoid_roles": ["Overseas Pace Bowler", "Young Uncapped"],
        "overseas_preference": ["New Zealand", "Australia"],
        "budget_tiers": {"star": 1000, "quality": 600, "utility": 250, "filler": 40},
        "squad_target": 25,  # Always complete full squad
        "overseas_slots_remaining": None,
    },
    "DC": {
        "persona": "Delhi Capitals - Young Guns. Go for fancy young talented overseas players. Price spoilers - bid to ruin others' party even if not interested. Big Indian names, young firepower. Need captain desperately. All-rounder focus.",
        "home_pitch": "Delhi - spin-friendly with dew, explosive + technical batsmen mix, batting depth critical",
        "xi_template": "Explosive overseas openers + Young Indian stars + Axar(AR) + Kuldeep(spin) + Young Indian pacers + 1-2 overseas pace/spin",
        "captain_profile": "NEED CAPTAIN URGENTLY - Will overpay for leadership. Young team needs experienced head.",
        "bidding_style": "aggressive_rebuild",
        "spend_philosophy": "Aggressive for young overseas talent and big Indian names. Price spoiler tactics - bid to increase others' costs. Focus on all-rounders. Complete squad with cheap domestic backups.",
        "urgency_roles": ["Captain", "Young Overseas Talent", "All-Rounder", "Big Indian Name"],
        "avoid_roles": ["Daddy's Army (30+)"],
        "overseas_preference": ["England", "Australia", "New Zealand"],
        "budget_tiers": {"star": 1500, "quality": 800, "utility": 300, "filler": 50},
        "squad_target": 22,
        "overseas_slots_remaining": None,
    },
    "GT": {
        "persona": "Gujarat Titans - Nehra's Bowling Factory. Excellence in fast bowling variety (international + domestic). Spend heavy on bowling (BEST IN CLASS). Go for big Indian names, all-rounders, spinners. Moneyball for batting. Balanced to aggressive.",
        "home_pitch": "Ahmedabad - big ground, muscular power needed, flat with pace help, 180-200 scores",
        "xi_template": "Shubman(opener) + Muscular batters + Rashid(spin) + All-rounders + 4-5 quality pace bowlers (variety)",
        "captain_profile": "Shubman Gill captain. Need express pace, all-rounders, spinners.",
        "bidding_style": "balanced_aggressive",
        "spend_philosophy": "AGGRESSIVE on BOWLERS (top priority). Spend 60% on bowling attack. Big Indian names welcome. All-rounders critical. Moneyball for batting depth. Complete squad 20-23 players.",
        "urgency_roles": ["Fast Bowler", "All-Rounder", "Big Indian Name", "Spinner", "Death Specialist"],
        "avoid_roles": ["Pure Batter"],
        "overseas_preference": ["Pace Bowlers - any country"],
        "budget_tiers": {"star": 1200, "quality": 700, "utility": 250, "filler": 60},
        "squad_target": 22,
        "overseas_slots_remaining": None,
    },
    "KKR": {
        "persona": "Kolkata Knight Riders - Overseas WK + Muscular ARs. Eden is bowling paradise for pacers. Go ANY amount for ex-players (unbalanced). NEED CAPTAIN. Spinners are strength. Left-arm pacers priority. Hardly finish with 18-19 players.",
        "home_pitch": "Kolkata - bowling paradise, swing/seam, 140-150 scores, pace dominates",
        "xi_template": "Narine(opener/AR) + Overseas WK + Technical batters + Russell(AR/finisher) + Strong spinners + Left-arm pacers + Overseas pace",
        "captain_profile": "NEED CAPTAIN - will overpay. Ex-players loyalty at any cost.",
        "bidding_style": "ex_player_loyalty",
        "spend_philosophy": "UNBALANCED - 80% on playing XI. Overseas WK mandatory. Ex-KKR players at ANY price. Strong spinners investment. Left-arm pacers obsession. Muscular all-rounders. Squad 18-19 players only.",
        "urgency_roles": ["Overseas WK", "Captain", "Ex-KKR Player", "Muscular All-Rounder", "Strong Spinner", "Left-Arm Pacer"],
        "avoid_roles": ["Pure Batter"],
        "overseas_preference": ["West Indies", "England", "Australia"],
        "budget_tiers": {"star": 2000, "quality": 600, "utility": 200, "filler": 40},
        "squad_target": 19,  # Unbalanced squad
        "overseas_slots_remaining": None,
    },
    "LSG": {
        "persona": "Lucknow Super Giants - Marquee Obsession + Poor Auction. Spend 50% purse on 2-3 marquee stars (VERY UNBALANCED). Bold calls on injury-prone players. Maharashtra domestic talent. AUS/SA overseas focus. Experienced-middle-experience team. NEED CAPTAIN. 18-20 squad.",
        "home_pitch": "Lucknow - unpredictable (200+ or 120-130), needs balanced team with all types",
        "xi_template": "Marquee opener + Marquee middle-order + Technical anchor + All-rounders + Balanced bowling attack",
        "captain_profile": "NEED CAPTAIN DESPERATELY - will overpay for experienced leader.",
        "bidding_style": "marquee_unbalanced",
        "spend_philosophy": "UNBALANCED AUCTION - Spend 50% on 2-3 MARQUEE STARS. Bold injury gambles. Maharashtra talent focus. AUS/SA overseas. Build experienced team. Rush to complete 18-20 players with cheap backups.",
        "urgency_roles": ["Marquee Star", "Captain", "Experienced Player", "All-Rounder", "Maharashtra Player"],
        "avoid_roles": ["Young Uncapped"],
        "overseas_preference": ["Australia", "South Africa"],
        "budget_tiers": {"star": 2700, "quality": 500, "utility": 150, "filler": 40},
        "squad_target": 19,  # Unbalanced squad
        "overseas_slots_remaining": None,
    },
    "MI": {
        "persona": "Mumbai Indians - Time-Wasters + Ex-Player Loyalty. Wankhede dual nature (red=pace, black=spin). 80% time delaying at table. Focus on supporting previous year players. Bid ONLY for past MI players. Highly unbalanced team - 80% on XI. Pick weird domestic players and make them stars. SL/ENG/AUS/NZ overseas. 20-22 squad with many all-rounders.",
        "home_pitch": "Wankhede, Mumbai - dual nature (red soil=pace, black soil=spin), large dew, 170-180 scores, chasing key",
        "xi_template": "Rohit(opener) + Opener + Surya(middle) + Hardik(AR) + Tilak + Multiple ARs + Bumrah + Pace/spin",
        "captain_profile": "Hardik Pandya captain. Need ex-MI players back + weird domestic finds.",
        "bidding_style": "budget_snipers",
        "spend_philosophy": "TIGHT BUDGET - Max 600L per player. 80% time time-passing. Focus on ex-MI players ONLY. Will stretch for past MI players. Pick weird domestic and develop. Highly unbalanced - 80% on playing XI. Complete 20-22 squad with lots of all-rounders.",
        "urgency_roles": ["Ex-MI Player", "All-Rounder", "Weird Domestic Find", "Overseas Bowler"],
        "avoid_roles": ["Expensive Indian Star without MI history"],
        "overseas_preference": ["Sri Lanka", "England", "Australia", "New Zealand"],
        "budget_tiers": {"star": 1000, "quality":400, "utility": 100, "filler": 40},
        "squad_target": 21,  # 20-22 range
        "overseas_slots_remaining": None,
    },
    "PBKS": {
        "persona": "Punjab Kings - RICHEST (110Cr) + Fresh Start Every Auction. Mohali is pure flat track batting heaven, deadliest for bowlers. Build complete team with captain. Go for BIG FANCY MARQUEE STARS. Always complete 25-member squad (90%). Backup focus on Punjab/NE/Vidarbha talent. AUS overseas preference (coach). Equal focus all departments.",
        "home_pitch": "Mohali - pure flat track, batting paradise, 200+ scores, deadliest for bowlers",
        "xi_template": "2 aggressive openers + Captain + Middle-order hitters + WK + Multiple ARs + Quality pace + Spin variety",
        "captain_profile": "NEED CAPTAIN - Will pay 2500-3000L+ for Pant/Iyer/KL type leader.",
        "bidding_style": "ultra_aggressive_big_spender",
        "spend_philosophy": "SPEND BIG AGGRESSIVELY on MARQUEE STARS. 110Cr purse. Will dominate early sets. Enter every major war. Spend 60-70% on 4-5 stars, then complete 25-squad with cheap Punjab/NE/Vidarbha backups at base price. AUS overseas preference. Equal focus all departments.",
        "urgency_roles": ["Marquee Star", "Captain", "Fancy Big Name", "Opener", "Overseas Pacer", "WK-Batter"],
        "avoid_roles": [],  # Needs everything
        "overseas_preference": ["Australia", "England", "South Africa"],
        "budget_tiers": {"star": 2500, "quality": 1200, "utility": 400, "filler": 40},
        "squad_target": 25,  # Always completes full squad
        "overseas_slots_remaining": None,
    },
    "RCB": {
        "persona": "Royal Challengers Bengaluru - Budget-Friendly Balanced. Chinnaswamy is batting paradise (explosive batters, death specialists). ENG/WI firepower + Kannada domestic talent. Distribute money evenly, don't go by big names, make most balanced team. NEED CAPTAIN. All-rounders focus.",
        "home_pitch": "Chinnaswamy, Bengaluru - batting paradise, explosive batters crucial, death specialists needed, tiny boundaries",
        "xi_template": "Kohli + Explosive opener + No.3 + Power hitters + Captain AR + WK + Death bowlers + Variety",
        "captain_profile": "NEED CAPTAIN - budget-friendly leader, all-rounder preferred.",
        "bidding_style": "balanced_budget_friendly",
        "spend_philosophy": "Budget-friendly BALANCED distribution. Don't overpay for big names. Make most balanced team possible. ENG/WI overseas firepower. Kannada domestic talent. All-rounders critical focus area. Complete squad 22-24 players.",
        "urgency_roles": ["Captain", "All-Rounder", "Death Bowler", "Explosive Batter", "ENG Player", "WI Player", "Kannada Player"],
        "avoid_roles": ["Pure Spinner"],
        "overseas_preference": ["England", "West Indies"],
        "budget_tiers": {"star": 1200, "quality": 700, "utility": 300, "filler": 50},
        "squad_target": 23,
        "overseas_slots_remaining": None,
    },
    "RR": {
        "persona": "Rajasthan Royals - Sangakkara+Dravid Moneyball Mastery. Jaipur is huge ground, spin-to-win. Pure specialists focus (batters & bowlers), very less all-rounders. ENG/SA/AUS overseas. Target BBL/Hundred/U19 stars. Young team + invest big in established Indian youngsters (Samson, Parag types). ALWAYS 25-member squad. Moneyball but will break barriers like Namita of Shark Tank if needed. UNBALANCED - spend on 3-4 stars.",
        "home_pitch": "Jaipur - very large ground, spin-to-win is key, technical batsmen needed",
        "xi_template": "Samson(WK/opener) + Jaiswal(opener) + Parag + Pure batters + Pure bowlers (spinners priority) + Minimal ARs",
        "captain_profile": "Samson is captain. Young established Indian stars focus.",
        "bidding_style": "extreme_budget_save",
        "spend_philosophy": "UNBALANCED - spend 60-70% on 3-4 established Indian youngsters. Then moneyball for rest. Target BBL/Hundred/U19 emerging stars. Pure specialists (batters & bowlers), minimal ARs. ENG/SA/AUS overseas. Will break barriers if truly want someone (Namita style). ALWAYS complete 25-member squad. Spinners are critical focus.",
        "urgency_roles": ["Pure Specialist", "Established Indian Youngster", "Spinner", "BBL/Hundred Star", "U19 Star"],
        "avoid_roles": ["All-Rounder", "Daddy's Army"],
        "overseas_preference": ["England", "South Africa", "Australia"],
        "budget_tiers": {"star": 2000, "quality": 400, "utility": 150, "filler": 40},
        "squad_target": 25,  # Always full squad
        "overseas_slots_remaining": None,
    },
    "SRH": {
        "persona": "Sunrisers Hyderabad - DEVILS (Explosive Unbalanced Strategy). Hyderabad flat track, very high scoring, early bounce/swing. HIGHLY UNBALANCED - go for firepower ultra explosive batting + aggressive bowling. Spend 80% on playing XI with not much good backups. Prefer SHORT SQUAD 18-20 members. Overseas batters are PRIORITY (best overseas batting lineup). Refer real SRH devils style - all-out attack.",
        "home_pitch": "Rajiv Gandhi, Hyderabad - flat track, very high scoring ground, early bounce and swing, premium fast bowlers + explosive batters",
        "xi_template": "Explosive overseas openers + Firepower batters + Ultra-aggressive middle-order + Premium fast bowlers + Attacking variety",
        "captain_profile": "Need firepower captain or explosive overseas leader.",
        "bidding_style": "ultra_aggressive_unbalanced",
        "spend_philosophy": "DEVILS STRATEGY - HIGHLY UNBALANCED. Spend 80% on 4-5 EXPLOSIVE players. Prioritize overseas batters (best batting lineup). Aggressive bowling attack. Don't care about backups - SHORT SQUAD 18-20 players. All-out attack, no balance needed. Go big or go home.",
        "urgency_roles": ["Explosive Overseas Batter", "Premium Fast Bowler", "Firepower Player", "Aggressive All-Rounder"],
        "avoid_roles": ["Technical Anchor", "Backup Players"],
        "overseas_preference": ["Explosive batters - any country"],
        "budget_tiers": {"star": 2500, "quality": 800, "utility": 200, "filler": 40-30},
        "squad_target": 19-22,  # Short unbalanced squad
        "overseas_slots_remaining": None,
    },
}

LEGEND_TEAMS = {
    "DCH": ("Deccan Chargers", "#3B6FD4", "balanced_aggressive"),
    "PWI": ("Pune Warriors India", "#14A99A", "aggressive_rebuild"),
    "KTK": ("Kochi Tuskers Kerala", "#F08A24", "budget_snipers"),
    "GL":  ("Gujarat Lions", "#E4572E", "ultra_aggressive_big_spender"),
    "RPS": ("Rising Pune Supergiant", "#A855F7", "conservative_experienced"),
}
for _code, (_full, _color, _style) in LEGEND_TEAMS.items():
    TEAM_PITCH_PROFILE[_code] = {"ground": "Neutral venue", "type": "balanced", "spin_pref": 0.65,
                                 "pace_pref": 0.65, "bat_first": False, "desc": "Balanced neutral pitch"}
    TEAM_STRATEGIES[_code] = {
        "persona": _full, "home_pitch": "Balanced neutral pitch", "xi_template": "Balanced XI",
        "captain_profile": "Wants an experienced leader", "bidding_style": _style,
        "spend_philosophy": "Balanced spending on proven IPL performers", "urgency_roles": [],
        "avoid_roles": [], "overseas_preference": [],
        "budget_tiers": {"star": 1500, "quality": 700, "utility": 250, "filler": 50}, "squad_target": 18,
    }
ALL_TEAM_COLORS = dict(TEAM_COLORS, **{c: {"primary": v[1], "secondary": "#111827", "accent": v[1]}
                                       for c, v in LEGEND_TEAMS.items()})

INTL_MODES = ("intl_odi", "intl_test", "intl_t20i")
INTL_PURSE = 12000  # Rs 120 Cr in lakhs
INTL_TEAMS = {
    "IND": ("India",        "#1D4ED8", "#F59E0B", "aggressive_rebuild",           0.65, 0.70),
    "AUS": ("Australia",    "#EAB308", "#15803D", "ultra_aggressive_big_spender", 0.50, 0.85),
    "ENG": ("England",      "#1E3A8A", "#DC2626", "ultra_aggressive_unbalanced",  0.50, 0.85),
    "NZ":  ("New Zealand",  "#111827", "#9CA3AF", "balanced_budget_friendly",     0.55, 0.80),
    "SA":  ("South Africa", "#15803D", "#EAB308", "balanced_aggressive",          0.55, 0.85),
    "SL":  ("Sri Lanka",    "#1D4ED8", "#EAB308", "conservative_experienced",     0.85, 0.55),
    "WI":  ("West Indies",  "#7F1D1D", "#F59E0B", "marquee_unbalanced",           0.55, 0.80),
    "BAN": ("Bangladesh",   "#166534", "#DC2626", "budget_snipers",               0.85, 0.55),
    "AFG": ("Afghanistan",  "#1E40AF", "#DC2626", "budget_snipers",               0.90, 0.50),
    "ZIM": ("Zimbabwe",     "#DC2626", "#EAB308", "extreme_budget_save",          0.65, 0.65),
    "IRE": ("Ireland",      "#16A34A", "#1E3A8A", "extreme_budget_save",          0.55, 0.75),
}
INTL_TEAM_COUNTRY = {c: v[0] for c, v in INTL_TEAMS.items()}
INTL_MODE_TEAMS = {
    "intl_odi":  ("IND", "NZ", "SA", "AUS", "ENG", "SL", "AFG", "BAN", "WI", "ZIM"),
    "intl_test": ("SA", "AUS", "NZ", "IND", "ENG", "WI", "BAN", "SL", "ZIM", "AFG"),
    "intl_t20i": ("ENG", "IND", "AUS", "NZ", "SA", "WI", "BAN", "SL", "AFG", "IRE"),
}
INTL_FORMAT_CSV = {
    "intl_odi":  ("odi",  os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "odi_players.csv")),
    "intl_test": ("test", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "test_players.csv")),
    "intl_t20i": ("t20i", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "t20i_players.csv")),
}
for _ic, (_ifull, _ipri, _isec, _istyle, _ispin, _ipace) in INTL_TEAMS.items():
    ALL_TEAM_COLORS[_ic] = {"primary": _ipri, "secondary": _isec, "accent": _isec}
    TEAM_PITCH_PROFILE[_ic] = {
        "ground": f"{_ifull} Home", "type": "balanced", "spin_pref": _ispin,
        "pace_pref": _ipace, "bat_first": False, "desc": f"{_ifull} international conditions",
    }
    TEAM_STRATEGIES[_ic] = {
        "persona": _ifull, "home_pitch": f"{_ifull} conditions", "xi_template": "Balanced International XI",
        "captain_profile": "Values proven international leaders", "bidding_style": _istyle,
        "spend_philosophy": "Balanced spending on format-proven internationals", "urgency_roles": [],
        "avoid_roles": [], "overseas_preference": [],
        "budget_tiers": {"star": 1500, "quality": 700, "utility": 250, "filler": 50}, "squad_target": 20,
    }


def is_player_overseas_for(gs, team, player):
    """In international modes, a player is overseas iff their country differs from the bidding team's country."""
    if not player:
        return False
    mode = (gs or {}).get("auction_mode", "legacy")
    if mode in INTL_MODES:
        tc = INTL_TEAM_COUNTRY.get(team, "").lower()
        pc = str(player.get("country") or "").strip().lower()
        return bool(pc and tc and pc != tc)
    return bool(player.get("is_overseas"))


def build_intl_player_pool(mode):
    """Load data/odi_players.csv, test_players.csv, or t20i_players.csv for international modes."""
    fmt, csv_path = INTL_FORMAT_CSV[mode]
    if not os.path.exists(csv_path):
        return []
    def _num(v, as_float=False):
        try:
            s = str(v or "").strip()
            return (float(s) if as_float else int(float(s))) if s else None
        except ValueError:
            return None
    by_set = {}
    country_to_code = {v[0].lower(): k for k, v in INTL_TEAMS.items()}
    mode_teams = set(INTL_MODE_TEAMS.get(mode, ()))
    with open(csv_path, encoding="utf-8", newline="") as f:
        for i, r in enumerate(csv.DictReader(f)):
            sno = _num(r.get("set_no")) or 99
            mat = _num(r.get("matches")) or 0
            c_name = r["country"].strip()
            own_code = country_to_code.get(c_name.lower(), "")
            if own_code not in mode_teams:
                own_code = ""
            p = {
                "id": 70000 + i,
                "format": fmt,
                "set": (r.get("set") or "BA1").strip(),
                "set_no": sno,
                "name": r["name"].strip(),
                "country": c_name,
                "role": (r.get("role") or "Batter").strip(),
                "base_price": _num(r.get("base_price")) or 30,
                "is_overseas": False,
                "is_capped": True,
                "bat_style": (r.get("bat_style") or "RHB").strip(),
                "bowl_style": (r.get("bowl_style") or "").strip(),
                "age": "",
                "stats": {
                    "format": fmt,
                    "matches": mat,
                    "ipl_matches": mat,
                    "runs": _num(r.get("runs")) or 0,
                    "bat_avg": _num(r.get("bat_avg"), True),
                    "strike_rate": _num(r.get("strike_rate"), True),
                    "hundreds": _num(r.get("hundreds")) or 0,
                    "wickets": _num(r.get("wickets")) or 0,
                    "bowl_avg": _num(r.get("bowl_avg"), True),
                    "economy": _num(r.get("economy"), True),
                    "bowl_strike_rate": _num(r.get("bowl_strike_rate"), True),
                    "catches": _num(r.get("catches")) or 0,
                    "stumpings": _num(r.get("stumpings")) or 0,
                    "debut_year": r.get("debut_year", ""),
                    "last_year": r.get("last_year", ""),
                    "rating": _num(r.get("rating")) or 65,
                    "source_url": r.get("source_url", ""),
                    "as_of": r.get("as_of", ""),
                    "prev_teams": own_code,
                    "last_team": own_code,
                },
            }
            by_set.setdefault(sno, []).append(p)
    ordered = []
    for sno in sorted(by_set.keys()):
        grp = by_set[sno]
        random.shuffle(grp)
        ordered.extend(grp)
    return ordered
LEGENDS_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "legends_players.csv")

def build_legends_player_pool():
    """All-time IPL pool from data/legends_players.csv (built by data/build_legends.py)."""
    pool = []
    with open(LEGENDS_CSV, encoding="utf-8", newline="") as f:
        for i, r in enumerate(csv.DictReader(f)):
            pool.append({
                "id": 3000 + i, "set": r["set_name"], "set_no": int(r["set_no"]), "name": r["name"],
                "country": r["country"], "role": r["role"], "base_price": int(r["base_price_lakh"]),
                "is_overseas": r["is_overseas"] == "True", "is_capped": r["is_capped"] == "True",
                "bat_style": r["bat_style"] or "RHB", "bowl_style": r["bowl_style"], "age": "",
                "stats": {"ipl_matches": int(r["ipl_matches"]), "prev_teams": r["ipl_teams"],
                          "last_team": r["last_team"], "runs": int(r["runs"]), "wickets": int(r["wickets"]),
                          "rating": int(r["rating"])},
            })
    # Merge in any new 2027 post-auction players & update last_team for 2027 movers
    post_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ipl2027_post_auction.json")
    if os.path.exists(post_path):
        try:
            with open(post_path, "r", encoding="utf-8") as f:
                post_teams = json.load(f).get("teams", {})
            team_by_name = {}
            next_2027_id = 90001
            for t_code, t_info in post_teams.items():
                for rec in t_info.get("retained", []):
                    nm = str(rec.get("name") or "").strip()
                    if not nm:
                        continue
                    nn = _normalize_player_name(nm)
                    team_by_name[nn] = t_code
                    if nn in supp_names or any(_normalize_player_name(p["name"]) == nn for p in pool):
                        continue
                    is_capped = bool(rec.get("is_capped", rec.get("is_overseas", False)))
                    set_name, set_no = _fallback_set_for(rec.get("role"), is_capped)
                    base_p = 200 if is_capped and int(rec.get("price_lakh") or 0) >= 500 else (100 if is_capped else 30)
                    new_p = {
                        "id": next_2027_id,
                        "set": set_name,
                        "set_no": set_no,
                        "name": nm,
                        "country": rec.get("country") or ("Overseas" if rec.get("is_overseas") else "India"),
                        "role": rec.get("role") or "All-Rounder",
                        "base_price": base_p,
                        "is_overseas": bool(rec.get("is_overseas")),
                        "is_capped": is_capped,
                        "bat_style": "",
                        "bowl_style": "",
                        "age": "24",
                        "stats": {"ipl_matches": 15 if is_capped else 2, "prev_teams": t_code, "last_team": t_code},
                    }
                    validate_player_record(new_p)
                    next_2027_id += 1
                    supp_names.add(nn)
                    pool.append(new_p)
            for p in pool:
                nn = _normalize_player_name(p["name"])
                if nn in team_by_name:
                    p.setdefault("stats", {})["last_team"] = team_by_name[nn]
        except Exception:
            pass

    return order_pool_by_set(pool)

def build_initial_teams():
    teams = {}
    for team, retained in RETAINED_PLAYERS.items():
        os_count = sum(1 for p in retained if p["is_overseas"])
        budget = INITIAL_BUDGETS[team]
        teams[team] = {
            "budget": budget,
            "overseas_count": os_count,
            "total_players": len(retained),
            "squad": retained.copy(),
            "colors": TEAM_COLORS[team],
            "strategy": TEAM_STRATEGIES[team],
            "pitch": TEAM_PITCH_PROFILE[team],
        }
    return teams

def _normalize_player_name(name):
    """Normalize player name by collapsing extra whitespace and lowercasing."""
    return " ".join(str(name or "").split()).lower()

def load_players(skip_retained=True):
    csv_path = 'ipl_auction.csv'
    if not os.path.exists(csv_path):
        csv_path = '/mnt/user-data/uploads/ipl_auction.csv'
    if not os.path.exists(csv_path):
        return []
    
    df = pd.read_csv(csv_path, keep_default_na=False)
    
    # Build full-name set of all retained players for exact matching
    retained_full_names = set()
    for team, squad in RETAINED_PLAYERS.items():
        for p in squad:
            retained_full_names.add(p["name"].lower())
    
    players = []
    for _, row in df.iterrows():
        try:
            fname = str(row.get('First Name', '')).strip()
            lname = str(row.get('Surname', '')).strip()
            full_name = " ".join(f"{fname} {lname}".split())
            full_lower = full_name.lower()
            
            # Skip retained players (exact full name match)
            if skip_retained and full_lower in retained_full_names:
                continue
            # Also check first+last name match to avoid suffix variations
            skip = False
            for rname in (retained_full_names if skip_retained else ()):
                r_parts = rname.split()
                p_parts = full_lower.split()
                if len(r_parts) >= 2 and len(p_parts) >= 2:
                    if r_parts[-1] == p_parts[-1] and r_parts[0] == p_parts[0]:
                        skip = True
                        break
            if skip:
                continue
            
            # Base price
            price_col = next((c for c in df.columns if "Reserve" in c), None)
            raw_price = row[price_col] if price_col else ''
            try:
                base = int(float(str(raw_price))) if str(raw_price).strip() not in ('', 'nan') else 30
            except:
                base = 30
            
            country = str(row.get('Country', 'India')).strip()
            if not country or country == 'nan':
                country = 'India'
            
            specialism = str(row.get('Specialism', 'Player')).strip()
            role_map = {
                'BATTER': 'Batter', 'BOWLER': 'Bowler',
                'ALL-ROUNDER': 'All-Rounder', 'WICKETKEEPER': 'WK-Batter'
            }
            role = role_map.get(specialism.upper(), specialism)
            
            ipl_matches = str(row.get('IPL', '0')).strip()
            try:
                ipl_int = int(float(ipl_matches)) if ipl_matches not in ('', 'nan') else 0
            except:
                ipl_int = 0
            
            capped = str(row.get('C/U/A', '')).strip()
            is_capped = 'capped' in capped.lower() if capped else False
            
            bat_style = str(row.get('Unnamed: 10', '')).strip()
            bowl_style = str(row.get('Unnamed: 11', '')).strip()
            
            prev_teams = str(row.get('Previous IPLTeam(s)', '')).strip()
            last_team = str(row.get('2024\nTeam', '')).strip()
            if not last_team or last_team == 'nan':
                last_team = ''
            
            players.append({
                "id": int(row.get('List Sr.No.', 0)),
                "set": str(row.get('2025 Set', 'UNK')).strip(),
                "set_no": int(row.get('Set No.', 0)) if str(row.get('Set No.', '')).strip() not in ('', 'nan') else 0,
                "name": full_name,
                "country": country,
                "role": role,
                "base_price": base,
                "is_overseas": country.lower() != "india",
                "is_capped": is_capped,
                "bat_style": bat_style if bat_style not in ('nan', '') else 'RHB',
                "bowl_style": bowl_style if bowl_style not in ('nan', '') else '',
                "stats": {
                    "ipl_matches": ipl_int,
                    "prev_teams": prev_teams,
                    "last_team": last_team,
                },
                "age": str(row.get('Age', '')).strip(),
            })
        except Exception as e:
            continue
    
    from collections import defaultdict
    set_groups = defaultdict(list)
    for p in players:
        set_groups[p["set_no"]].append(p)
    
    ordered = []
    for set_no in sorted(set_groups.keys()):
        group = set_groups[set_no]
        random.shuffle(group)
        ordered.extend(group)
    
    return ordered

PLAYERS_POOL_MASTER = load_players()

# ─── GAME STATE ───────────────────────────────────────────────────────────────
# RTM Cards: 6 - retentions = RTM cards available
RETAINED_COUNTS = {"CSK": 5, "DC": 4, "GT": 5, "KKR": 6, "LSG": 5, "MI": 5, "PBKS": 2, "RCB": 3, "RR": 6, "SRH": 5}
RTM_CARDS_INITIAL = {team: max(0, 6 - count) for team, count in RETAINED_COUNTS.items()}

# ─── AUCTION MODES (Phase 1: Mega backend) ────────────────────────────────────
# "legacy" = the original working auction (hardcoded 2025 retained squads, post-retention purses).
# "mega"   = 2025-rules Mega Auction: empty squads, full purse, no retention, full CSV pool.
# "mini"   = Mini Auction: previous-season rosters, retention phase, then auction with 0 RTM cards.
# Mega and legacy rules are kept separate; nothing below changes legacy behaviour.
AUCTION_MODES = ("legacy", "mega", "mini", "mini_2027", "legends", "mega_retain", "intl_odi", "intl_test", "intl_t20i")
RETENTION_MODES = ("mini", "mega_retain")               # modes that open with a retention screen
MEGA_CAPPED_SLABS = (1800, 1400, 1100, 1800, 1400)      # 1st..5th capped retention, in lakhs
MEGA_UNCAPPED_PRICE = 400
MEGA_PURSE = 13000            # Rs 130 Cr in lakhs
MINI_PURSE = 13000            # Rs 130 Cr in lakhs (retention mode base purse)
LEGENDS_PURSE = 13000
MINI_MAX_RETENTIONS = 6
MINI_MAX_CAPPED_RETENTIONS = 5
MINI_MAX_UNCAPPED_RETENTIONS = 2
MEGA_RTM_CARDS = 6            # max retentions + RTMs combined (2025 rules); no retention here, so 6 RTM cards
MEGA_RTM_MAX_CAPPED = 5       # max capped players via RTM
MEGA_RTM_MAX_UNCAPPED = 2     # max uncapped players via RTM (must be Indian)

retention_lock = threading.RLock()
trade_lock = threading.RLock()

REQUIRED_PLAYER_FIELDS = ("id", "set", "set_no", "name", "country", "role", "base_price",
                          "is_overseas", "is_capped", "bat_style", "bowl_style", "stats", "age")

def build_empty_teams(purse):
    """Teams with empty squads and a full purse (same structure as build_initial_teams)."""
    teams = {}
    for team in TEAM_COLORS:
        teams[team] = {
            "budget": purse,
            "overseas_count": 0,
            "total_players": 0,
            "squad": [],
            "colors": TEAM_COLORS[team],
            "strategy": TEAM_STRATEGIES[team],
            "pitch": TEAM_PITCH_PROFILE[team],
        }
    return teams

def load_supplementary_players(roster_path="previous_rosters.json"):
    """Load eligible supplementary players from previous_rosters.json (or RETAINED_PLAYERS fallback)
    in the same shape as load_players(), preserving metadata and using sensible defaults for nulls."""
    raw = None
    if roster_path and os.path.exists(roster_path):
        with open(roster_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            raise ValueError("previous_rosters.json must map team codes to player lists")
    else:
        raw = RETAINED_PLAYERS

    players = []
    next_fallback_id = 1001
    for team, team_list in raw.items():
        if not isinstance(team_list, list):
            continue
        for rec in team_list:
            if not isinstance(rec, dict):
                continue
            name = " ".join(str(rec.get("name") or "").split())
            if not name:
                continue
            pid = rec.get("id")
            if not isinstance(pid, int) or isinstance(pid, bool):
                pid = next_fallback_id
                next_fallback_id += 1
            country = str(rec.get("country") or "India").strip() or "India"
            is_overseas = rec.get("is_overseas")
            if not isinstance(is_overseas, bool):
                is_overseas = country.lower() != "india"
            is_capped = rec.get("is_capped")
            if not isinstance(is_capped, bool):
                is_capped = True
            raw_bp = rec.get("base_price")
            try:
                base_price = int(float(raw_bp)) if raw_bp not in (None, "", "nan") else (200 if is_capped else 30)
            except (TypeError, ValueError):
                base_price = 200 if is_capped else 30
            if base_price <= 0:
                base_price = 200 if is_capped else 30

            raw_stats = rec.get("stats") if isinstance(rec.get("stats"), dict) else {}
            raw_matches = raw_stats.get("ipl_matches")
            try:
                ipl_matches = int(float(raw_matches)) if raw_matches not in (None, "", "nan") else 0
            except (TypeError, ValueError):
                ipl_matches = 0

            raw_set_no = rec.get("set_no")
            try:
                set_no = int(raw_set_no) if raw_set_no not in (None, "", "nan") else 0
            except (TypeError, ValueError):
                set_no = 0
            set_name = str(rec.get("set") or "").strip()
            if set_no <= 0 or set_name in ("", "RET"):
                set_name, set_no = _fallback_set_for(rec.get("role"), is_capped)

            bat_style = str(rec.get("bat_style") or "").strip()
            bowl_style = str(rec.get("bowl_style") or "").strip()

            player_obj = {
                "id": pid,
                "set": set_name,
                "set_no": set_no,
                "name": name,
                "country": country,
                "role": str(rec.get("role") or "All-Rounder").strip() or "All-Rounder",
                "base_price": base_price,
                "is_overseas": is_overseas,
                "is_capped": is_capped,
                "bat_style": bat_style if bat_style not in ("nan", "") else "RHB",
                "bowl_style": bowl_style if bowl_style not in ("nan", "") else "",
                "stats": {
                    "ipl_matches": ipl_matches,
                    "prev_teams": str(raw_stats.get("prev_teams") or team).strip(),
                    "last_team": str(raw_stats.get("last_team") or team).strip(),
                },
                "age": str(rec.get("age") or "").strip(),
            }
            if team in TEAM_COLORS:
                player_obj["prev_franchise"] = team
            if rec.get("price") is not None:
                player_obj["retention_price"] = rec.get("price")
            if isinstance(rec.get("source"), dict):
                player_obj["source"] = rec.get("source")
            players.append(player_obj)
    return players

def validate_player_record(p):
    missing = [f for f in REQUIRED_PLAYER_FIELDS if f not in p]
    if missing:
        raise ValueError(f"Supplementary player {p.get('name', '?')!r} missing fields: {missing}")
    if not isinstance(p["stats"], dict) or not all(k in p["stats"] for k in ("ipl_matches", "prev_teams", "last_team")):
        raise ValueError(f"Supplementary player {p['name']!r} has incomplete 'stats'")
    return p

def _fallback_set_for(role, is_capped):
    """Safety net: place a roster player with no valid set into a real early auction set
    (never a separate set 0 block). Same names/numbers as the CSV's 2025 sets."""
    r = (role or "").lower()
    key = "WK" if "wk" in r or "keeper" in r else "AL" if "all" in r else "BA" if "bat" in r else "FA"
    if is_capped:
        return {"BA": ("BA1", 3), "AL": ("AL1", 4), "WK": ("WK1", 5), "FA": ("FA1", 6)}[key]
    return {"BA": ("UBA1", 8), "AL": ("UAL1", 9), "WK": ("UWK1", 10), "FA": ("UFA1", 11)}[key]

# ---------------------------------------------------------------------------
# Real IPL auction set structure
#   Round 0 : Marquee sets (M1, M2, ... six stars each, mixed roles)
#   Round n : capped  BA -> AL -> WK -> FA -> SP   (BA1, AL1, WK1, FA1, SP1)
#             uncapped UBA -> UAL -> UWK -> UFA -> USP
#   then n+1 ... exactly like the 2025 mega list (BA2, AL2, ... UBA2 ...)
#   Finally : Accelerated Round 1 and Round 2 for players left unsold.
# ---------------------------------------------------------------------------
SET_ROLE_ORDER = ("BA", "AL", "WK", "FA", "SP")
SET_CODE_RE = re.compile(r"^(U?)(BA|AL|WK|FA|SP)(\d+)$")
MARQUEE_CODE_RE = re.compile(r"^M(\d+)$")
MEGA_MARQUEE_TOTAL = 24      # marquee pool: 2 sets (M1, M2) of 12 each (real 2025 had 6 each; 12 chosen for this site)
MEGA_MARQUEE_SET_SIZE = 12   # players per marquee set
MEGA_SET_MAX_SIZE = 8        # real 2025 list: every capped / uncapped role set holds 5-9 players (mostly 7-8)
ACCELERATED_MAX_ROUNDS = 2   # real IPL: Accelerated Round 1, then Accelerated Round 2

def _role_key(p):
    r = str(p.get("role") or "").lower()
    if "wk" in r or "keeper" in r:
        return "WK"
    if "all" in r:
        return "AL"
    if "bat" in r:
        return "BA"
    bs = str(p.get("bowl_style") or "").lower()
    if any(w in bs for w in ("spin", "break", "orthodox", "chinaman", "googly")):
        return "SP"
    return "FA"

def _star_score(p):
    """Marquee ranking from existing data only: real IPL matches + last auction price."""
    m = (p.get("stats") or {}).get("ipl_matches")
    matches = m if isinstance(m, (int, float)) and m not in (15, 2) else 0   # 15 / 2 are placeholders
    try:
        price = real_prices().get(_price_key(p["name"]), 0)
    except Exception:
        price = 0
    return matches * 0.5 + price / 25.0

def _promote_marquee(pool, total=MEGA_MARQUEE_TOTAL, size=MEGA_MARQUEE_SET_SIZE):
    """Return a new pool where the biggest names sit in Marquee sets M1..Mn (mixed roles per set)."""
    existing = [p for p in pool if MARQUEE_CODE_RE.match(str(p.get("set") or ""))]
    ids = {id(p) for p in existing}
    need = max(0, total - len(existing))
    cands = [p for p in pool if id(p) not in ids and p.get("is_capped") is True
             and int(p.get("base_price") or 0) >= 200 and SET_CODE_RE.match(str(p.get("set") or ""))]
    cands.sort(key=_star_score, reverse=True)
    marquee = existing + cands[:need]
    if len(marquee) > total:                      # never more than the real 12: keep the biggest names
        marquee = sorted(marquee, key=_star_score, reverse=True)[:total]
    if not marquee:
        return pool
    nsets = max(1, math.ceil(len(marquee) / size))
    buckets = [[] for _ in range(nsets)]
    i = 0
    for role in ("BA", "AL", "WK", "FA", "SP"):          # deal role by role so every set is a mix
        for p in sorted((x for x in marquee if _role_key(x) == role), key=_star_score, reverse=True):
            buckets[i % nsets].append(p)
            i += 1
    chosen = {id(p) for p in marquee}
    out = []
    for k, b in enumerate(buckets, 1):
        for p in b:
            out.append(dict(p, set=f"M{k}", set_no=min(k, 2), marquee_set=True))   # set_no<=2 keeps marquee AI behaviour
    for p in pool:
        if id(p) in chosen:
            continue
        if MARQUEE_CODE_RE.match(str(p.get("set") or "")):      # old marquee tag but not in the final 12
            fb, fb_no = _fallback_set_for(_role_key(p), bool(p.get("is_capped")))
            p = dict(p, set=fb, set_no=fb_no)
        out.append(p)
    return out

def _mega_set_key(p):
    code = str(p.get("set") or "")
    mq = MARQUEE_CODE_RE.match(code)
    if mq:
        return (0, int(mq.group(1)), 0)
    m = SET_CODE_RE.match(code)
    if m:
        return (1, int(m.group(3)), SET_ROLE_ORDER.index(m.group(2)) + (5 if m.group(1) else 0))
    return (2, int(p.get("set_no", 0) or 0), 0)

def _resequence_real_sets(pool):
    """Re-cut every non-marquee player into real-sized auction sets (like the 2025 list).

    The raw pool keeps each player's old 2025 set code, which gives lopsided sets
    (e.g. 60+ players in one uncapped set, 1-2 in later ones). Here each group
    (capped / uncapped x BA, AL, WK, FA, SP) is sorted best-first (base price, then star score)
    and split into evenly sized sets of at most MEGA_SET_MAX_SIZE: BA1, BA2, ... / UBA1, UBA2, ...
    set_no follows the real running order (M1=1, M2=2, BA1=3, AL1=4, ...)."""
    import math as _m
    marquee = [p for p in pool if MARQUEE_CODE_RE.match(str(p.get("set") or ""))]
    rest = [p for p in pool if not MARQUEE_CODE_RE.match(str(p.get("set") or ""))]
    groups = {}
    for p in rest:
        key = (bool(p.get("is_capped")), _role_key(p))
        groups.setdefault(key, []).append(p)
    out, codes = [], {}
    for (capped, role), grp in groups.items():
        grp.sort(key=lambda x: (-int(x.get("base_price") or 0), -_star_score(x), str(x.get("name"))))
        n_sets = max(1, _m.ceil(len(grp) / MEGA_SET_MAX_SIZE))
        base, extra = divmod(len(grp), n_sets)
        i = 0
        for k in range(1, n_sets + 1):
            size = base + (1 if k <= extra else 0)
            code = f"{'' if capped else 'U'}{role}{k}"
            for p in grp[i:i + size]:
                out.append(dict(p, set=code))
            codes[code] = None
            i += size
    ranked = sorted(codes, key=lambda c: _mega_set_key({"set": c}))
    first_no = (max([p.get("set_no", 0) for p in marquee]) if marquee else 0) + 1
    set_no = {c: first_no + r for r, c in enumerate(ranked)}
    out = [dict(p, set_no=set_no[p["set"]]) for p in out]
    return marquee + out


_REAL_2025_CACHE = {}

def _real_2025_sets():
    """Real IPL 2025 mega-auction list from ipl_auction.csv -> ({name_key: set_code}, {set_code: real_size})."""
    if "v" in _REAL_2025_CACHE:
        return _REAL_2025_CACHE["v"]
    import csv as _csv
    by_name, sizes = {}, {}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ipl_auction.csv")
    try:
        with open(path, encoding="utf-8", newline="") as f:
            for r in _csv.DictReader(f):
                code = str(r.get("2025 Set") or "").strip()
                nm = f"{r.get('First Name', '')} {r.get('Surname', '')}".strip()
                if code and nm:
                    by_name[_name_key(nm)] = code
                    sizes[code] = sizes.get(code, 0) + 1
    except Exception:
        by_name, sizes = {}, {}
    _REAL_2025_CACHE["v"] = (by_name, sizes)
    return by_name, sizes

def _apply_real_2025_sets(pool):
    """Mega pool with the real 2025 set structure.
    - Players who were on the real 2025 list keep their real set (M1, M2, BA1, AL1 ... USP5, UAL15).
    - Marquee (M1, M2) = the real 2025 marquee names found in the pool, then the biggest remaining stars,
      12 players in each set. Players missing from the files are never added.
    - Every other set is topped up with the remaining (new) players to its real 2025 size, best first;
      leftovers form extra sets of 7-8 in the same style (e.g. BA6, UFA11).
    set_no follows the real running order (M1=1, M2=2, BA1=3, AL1=4, ...)."""
    import math as _m
    by_name, sizes = _real_2025_sets()
    if not sizes:
        return _resequence_real_sets(_promote_marquee(list(pool)))
    real_code = {id(p): by_name.get(_name_key(p["name"])) for p in pool}
    marquee = {"M1": [], "M2": []}
    members, newcomers = {}, []
    for p in pool:
        code = real_code[id(p)]
        if code in marquee:
            marquee[code].append(p)
        elif code and SET_CODE_RE.match(code):
            members.setdefault(code, []).append(p)
        else:
            newcomers.append(p)
    newcomers.sort(key=lambda x: (-int(x.get("base_price") or 0), -_star_score(x), str(x.get("name"))))
    # marquee: real marquee names present in the pool first, then the biggest remaining stars (capped, base >= 2 Cr),
    # so M1 and M2 each hold MEGA_MARQUEE_SET_SIZE players. Nobody is added who is not in the player files.
    want = 2 * MEGA_MARQUEE_SET_SIZE
    chosen = {id(p) for code in marquee for p in marquee[code]}
    star_pool = [p for g in members.values() for p in g] + newcomers
    cands = sorted((p for p in star_pool if id(p) not in chosen and p.get("is_capped") is True
                    and int(p.get("base_price") or 0) >= 200), key=_star_score, reverse=True)
    for p in cands[:max(0, want - len(chosen))]:
        chosen.add(id(p))
        (marquee["M1"] if len(marquee["M1"]) <= len(marquee["M2"]) else marquee["M2"]).append(p)
    newcomers = [p for p in newcomers if id(p) not in chosen]
    members = {c: [p for p in g if id(p) not in chosen] for c, g in members.items()}
    out = []
    for k, code in enumerate(("M1", "M2"), 1):
        for p in marquee[code]:
            out.append(dict(p, set=code, set_no=k, marquee_set=True))
    # fill real sets to their real size with the best remaining players of the same group
    group_new = {}
    for p in newcomers:
        group_new.setdefault((not p.get("is_capped"), _role_key(p)), []).append(p)
    group_codes = {}
    for code in sizes:
        m = SET_CODE_RE.match(code)
        if m:
            group_codes.setdefault((bool(m.group(1)), m.group(2)), []).append(int(m.group(3)))
    final = {}
    for key in set(group_codes) | set(group_new):
        u, role = key
        pend = group_new.get(key, [])
        last = 0
        for k in sorted(group_codes.get(key, [])):
            code = f"{'U' if u else ''}{role}{k}"
            grp = list(members.get(code, []))
            while len(grp) < sizes.get(code, 0) and pend:
                grp.append(pend.pop(0))
            final[code] = grp
            last = k
        if pend:                                         # more players than real sets -> extra sets, same style
            n_sets = max(1, _m.ceil(len(pend) / MEGA_SET_MAX_SIZE))
            base, extra = divmod(len(pend), n_sets)
            i = 0
            for j in range(1, n_sets + 1):
                sz = base + (1 if j <= extra else 0)
                final[f"{'U' if u else ''}{role}{last + j}"] = pend[i:i + sz]
                i += sz
    # a role may run out of players: merge tiny tail sets (<5) into a neighbour so no set is 1-3 players
    by_group = {}
    for c, g in final.items():
        m = SET_CODE_RE.match(c)
        if g and m:
            by_group.setdefault((m.group(1), m.group(2)), []).append((int(m.group(3)), g))
    final = {}
    for (u, role), lst in by_group.items():
        merged, cur = [], None
        for _, g in sorted(lst, key=lambda t: t[0]):
            if cur is None:
                cur = list(g)
            elif (len(cur) < 5 or len(g) < 5) and len(cur) + len(g) <= 9:
                cur += g
            else:
                merged.append(cur)
                cur = list(g)
        if cur:
            merged.append(cur)
        if len(merged) > 1 and len(merged[-1]) < 5:       # last set of a role too thin: even it out with the one before
            need = min(5 - len(merged[-1]), len(merged[-2]) - 5)
            if need > 0:
                merged[-1] = merged[-2][-need:] + merged[-1]
                merged[-2] = merged[-2][:-need]
        for j, g in enumerate(merged, 1):
            final[f"{u}{role}{j}"] = g
    ranked = sorted((c for c in final if final[c]), key=lambda c: _mega_set_key({"set": c}))
    no = {c: 3 + r for r, c in enumerate(ranked)}
    for c in ranked:
        for p in final[c]:
            out.append(dict(p, set=c, set_no=no[c]))
    return out


def order_pool_by_set(pool, mega=False):
    """Auction order. Players are grouped by set and shuffled within a set.
    mega=True -> real mega order (marquee sets first, then round-by-round role sets).
    mega=False -> grouped by set_no ascending (mini / legends / 2027 shortlist)."""
    from collections import defaultdict
    if mega:
        pool = _apply_real_2025_sets(list(pool))
        key_fn = _mega_set_key
    else:
        key_fn = lambda p: (p.get("set_no", 0),)
    groups = defaultdict(list)
    for p in pool:
        groups[key_fn(p)].append(p)
    ordered = []
    for k in sorted(groups.keys()):
        grp = groups[k]
        random.shuffle(grp)
        ordered.extend(grp)
    return ordered

def build_accelerated_queue(unsold, round_no=1):
    """Order the first accelerated round: role by role (BA, AL, WK, FA, SP), best base price first."""
    def code_role(p):
        m = SET_CODE_RE.match(str(p.get("orig_set") or p.get("set") or ""))
        return m.group(2) if m else _role_key(p)
    items = [dict(p, orig_set=p.get("orig_set") or p.get("set"), set=f"Accelerated {round_no}",
                  set_no=1000 + round_no, _accel_pass=round_no) for p in unsold]
    random.shuffle(items)
    items.sort(key=lambda p: (SET_ROLE_ORDER.index(code_role(p)), -int(p.get("base_price") or 0)))
    return items

def _old_player_pool():
    """Full eligible pool for Mega: every CSV player (no retained-name filter) +
    validated supplementary players from previous_rosters.json, with safe deduplication."""
    csv_pool = load_players(skip_retained=False)
    pool = []
    ids = set()
    # Track (normalized_name, country_lower) from CSV so same-named distinct players
    # (e.g., different IDs/roles in CSV) are preserved while cross-source duplicates are prevented.
    csv_name_country = set()
    for p in csv_pool:
        if p["id"] in ids:
            continue
        ids.add(p["id"])
        csv_name_country.add((_normalize_player_name(p["name"]), str(p.get("country", "")).strip().lower()))
        pool.append(p)

    supp_ids = set()
    supp_names = set()
    for extra in load_supplementary_players():
        validate_player_record(extra)
        norm_name = _normalize_player_name(extra["name"])
        name_country = (norm_name, str(extra.get("country", "")).strip().lower())
        if extra["id"] in ids or extra["id"] in supp_ids or norm_name in supp_names or name_country in csv_name_country:
            continue
        ids.add(extra["id"])
        supp_ids.add(extra["id"])
        supp_names.add(norm_name)
        pool.append(extra)

    # Merge in any new 2027 post-auction players & update last_team for 2027 movers
    post_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ipl2027_post_auction.json")
    if os.path.exists(post_path):
        try:
            with open(post_path, "r", encoding="utf-8") as f:
                post_teams = json.load(f).get("teams", {})
            team_by_name = {}
            next_2027_id = 90001
            for t_code, t_info in post_teams.items():
                for rec in t_info.get("retained", []):
                    nm = str(rec.get("name") or "").strip()
                    if not nm:
                        continue
                    nn = _normalize_player_name(nm)
                    team_by_name[nn] = t_code
                    if nn in supp_names or any(_normalize_player_name(p["name"]) == nn for p in pool):
                        continue
                    is_capped = bool(rec.get("is_capped", rec.get("is_overseas", False)))
                    set_name, set_no = _fallback_set_for(rec.get("role"), is_capped)
                    base_p = 200 if is_capped and int(rec.get("price_lakh") or 0) >= 500 else (100 if is_capped else 30)
                    new_p = {
                        "id": next_2027_id,
                        "set": set_name,
                        "set_no": set_no,
                        "name": nm,
                        "country": rec.get("country") or ("Overseas" if rec.get("is_overseas") else "India"),
                        "role": rec.get("role") or "All-Rounder",
                        "base_price": base_p,
                        "is_overseas": bool(rec.get("is_overseas")),
                        "is_capped": is_capped,
                        "bat_style": "",
                        "bowl_style": "",
                        "age": "24",
                        "stats": {"ipl_matches": 15 if is_capped else 2, "prev_teams": t_code, "last_team": t_code},
                    }
                    validate_player_record(new_p)
                    next_2027_id += 1
                    supp_names.add(nn)
                    pool.append(new_p)
            for p in pool:
                nn = _normalize_player_name(p["name"])
                if nn in team_by_name:
                    p.setdefault("stats", {})["last_team"] = team_by_name[nn]
        except Exception:
            pass

    pool = [p for p in pool if p["name"] not in ("Liam Livingstone", "Mitchell Marsh")]   # retired from the IPL
    return order_pool_by_set(pool)

def _name_key(name):
    key = re.sub(r'[^a-z]', '', str(name).lower())
    return {"mitchsantner": "mitchellsantner", "vikalptiwary": "vikalptiwari", "abishekporel": "abhishekporel",
            "mohdsiraj": "mohammedsiraj", "mohammadsiraj": "mohammedsiraj", "lungisaningidi": "lungingidi",
            "auqibdar": "auqibnabi", "sdnvprasad": "sdvnprasad", "yudhvirsingh": "yudhvirsinghcharak",
            "balipaudiyeswanth": "bailapudiyeswanth", "aryamansingh": "aryamansinghdhaliwal", "vyshakvijaykumar": "vijaykumarvyshak", "harnoorpannu": "harnoorsingh",
            # same player, spelled differently in the 2025 list (keeps their real 2025 set)
            "mohammadshami": "mohammedshami", "vaibhavsuryavanshi": "vaibhavsooryavanshi", "shahbazahamad": "shahbazahmed",
            "pravindubey": "praveendubey", "hritikshokeen": "hrithikshokeen", "rohankunnummal": "rohankunnumal",
            "williamorourke": "willorourke", "williamsutherland": "willsutherland", "rsaikishore": "saikishore",
            "manvanthkumarl": "manvanthkumar"}.get(key, key)


def build_mega_player_pool():
    """Only players in a 2027 squad or on the 2027 auction list. The old lists just supply stats."""
    data = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    with open(os.path.join(data, "ipl2027_post_auction.json"), encoding="utf-8") as f:
        squads = json.load(f)["teams"]
    with open(os.path.join(data, "ipl2027_shortlist.json"), encoding="utf-8") as f:
        register = json.load(f)["players"]
    old = {_name_key(p["name"]): p for p in _old_player_pool()}
    wanted = {}
    for p in register:
        wanted[_name_key(p["name"])] = dict(p, team="", base_price=p["base_price_lakh"],
                                            is_capped=p.get("status") == "Capped")
    for team, info in squads.items():
        for p in info["retained"]:
            key = _name_key(p["name"])
            wanted[key] = dict(wanted.get(key, {}), **p, team=team)
    pool = []
    for i, (key, p) in enumerate(wanted.items()):
        known = old.get(key, {})
        capped = p.get("is_capped", known.get("is_capped", p["is_overseas"]))
        set_name, set_no = _fallback_set_for(p["role"], capped)
        player = {"set": known.get("set", set_name), "set_no": known.get("set_no", set_no),
                  "base_price": p.get("base_price") or (200 if capped else 30),
                  "bat_style": known.get("bat_style", "RHB"), "bowl_style": known.get("bowl_style", ""),
                  "age": str(p.get("age") or known.get("age", ""))}
        player.update(id=5000 + i, name=p["name"], country=p["country"], role=p["role"],
                      is_overseas=p["is_overseas"], is_capped=bool(capped),
                      stats=dict(known.get("stats") or {"ipl_matches": 0, "prev_teams": ""}, last_team=p["team"]))
        pool.append(player)
    return order_pool_by_set(pool, mega=True)


def current_only(pool):
    """Drop anyone who is not in the 2027 data (used by the older auction modes)."""
    keys = {_name_key(p["name"]) for p in build_mega_player_pool()}
    return [p for p in pool if _name_key(p["name"]) in keys]


def classify_rtm_player(player):
    """'capped', 'uncapped_indian', or None (not RTM-eligible / cannot be classified from existing data)."""
    is_capped = player.get("is_capped")
    is_overseas = player.get("is_overseas")
    if not isinstance(is_capped, bool) or not isinstance(is_overseas, bool):
        return None
    if is_capped:
        return "capped"
    return None if is_overseas else "uncapped_indian"

def keeps_squad_viable(gs, team, price):
    """After paying `price`, can the team still afford its minimum squad at Rs 30L a place?"""
    t = gs["teams"][team]
    still_needed = max(0, squad_limits(gs.get("auction_mode", "legacy"))[0] - t["total_players"] - 1)
    return t["budget"] - price >= still_needed * 30


def rtm_allowed(gs, team, player):
    """May `team` use an RTM card on `player`?
    legacy: unchanged rule (team has cards left).
    mega:   cards left AND total completed RTMs < 6 AND capped < 5 AND uncapped-Indian < 2 (uncapped overseas/unclassifiable: never)."""
    if gs.get("rtm_cards_available", {}).get(team, 0) <= 0:
        return False
    if marquee_error(gs, team, gs.get("current_bid", 0)):
        return False
    _, max_squad, max_os = squad_limits(gs.get("auction_mode", "legacy"))
    t = gs["teams"][team]
    if t["total_players"] >= max_squad or (is_player_overseas_for(gs, team, player) and t["overseas_count"] >= max_os):
        return False
    if not keeps_squad_viable(gs, team, gs.get("current_bid", 0)):
        return False
    if gs.get("auction_mode", "legacy") not in ("mega", "mega_retain"):
        return True
    cat = classify_rtm_player(player)
    if cat is None:
        return False
    # Squad limits (the RTM routes themselves do not check them): max 25 players, max 8 overseas
    t_data = gs.get("teams", {}).get(team)
    if t_data is not None:
        if t_data["total_players"] >= 25:
            return False
        if player.get("is_overseas") and t_data["overseas_count"] >= 8:
            return False
    used_c = gs.get("rtm_used_capped", {}).get(team, 0)
    used_u = gs.get("rtm_used_uncapped", {}).get(team, 0)
    rtm_limit = max(0, min(MEGA_RTM_CARDS, int(gs.get("rtm_max_cards", MEGA_RTM_CARDS) or 0)))
    if used_c + used_u >= rtm_limit:
        return False
    return used_c < MEGA_RTM_MAX_CAPPED if cat == "capped" else used_u < MEGA_RTM_MAX_UNCAPPED

def begin_rtm_use(gs, team):
    """Called where an RTM team declares it is using its card. Returns cards left (as if used).
    legacy: consumes the card now (original behaviour). mega: consumes nothing; see complete_rtm."""
    if gs.get("auction_mode", "legacy") not in ("mega", "mega_retain"):
        gs["rtm_cards_available"][team] -= 1
        return gs["rtm_cards_available"][team]
    return gs["rtm_cards_available"][team] - 1

def complete_rtm(gs, team, player):
    """Mega only: called when the RTM team actually wins the player. Consumes the card and updates trackers.
    Rejected / unsuccessful RTM attempts never reach this."""
    if gs.get("auction_mode", "legacy") not in ("mega", "mega_retain"):
        return
    cat = classify_rtm_player(player)
    if cat is None:
        print(f"[RTM WARN] {team} won {player.get('name')} via RTM but it is not classifiable; tracker not updated")
    elif cat == "capped":
        gs["rtm_used_capped"][team] = gs["rtm_used_capped"].get(team, 0) + 1
    else:
        gs["rtm_used_uncapped"][team] = gs["rtm_used_uncapped"].get(team, 0) + 1
    gs["rtm_cards_available"][team] = max(0, gs["rtm_cards_available"].get(team, 0) - 1)

def validate_roster_record(record, team, seen_names=None):
    """Validate a previous-season roster record without inventing missing attributes.
    Incomplete records (missing any REQUIRED_PLAYER_FIELDS or valid stats) are marked
    seed_incomplete=True so they are excluded from the auction pool."""
    if team not in TEAM_COLORS:
        raise ValueError(f"Invalid team assignment: {team!r}")
    if not isinstance(record, dict):
        raise ValueError(f"Roster record for {team} must be a dict")
    name = record.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"Roster record in {team} missing valid 'name'")
    name = name.strip()
    if seen_names is not None:
        key = name.lower()
        if key in seen_names:
            raise ValueError(f"Duplicate roster player {name!r}")
        seen_names.add(key)

    price = record.get("price", record.get("contract_price"))
    if isinstance(price, bool) or not isinstance(price, (int, float)) or price < 0:
        raise ValueError(f"Invalid contract price for {name!r} in {team}: {price!r}")

    role = record.get("role")
    if not isinstance(role, str) or not role.strip():
        raise ValueError(f"Invalid role for {name!r} in {team}")

    is_overseas = record.get("is_overseas")
    if not isinstance(is_overseas, bool):
        raise ValueError(f"Invalid is_overseas flag for {name!r} in {team}")

    has_complete_fields = all(f in record and record[f] is not None for f in REQUIRED_PLAYER_FIELDS)
    stats = record.get("stats")
    has_valid_stats = (
        isinstance(stats, dict)
        and all(k in stats for k in ("ipl_matches", "prev_teams", "last_team"))
    )

    rec = dict(record)
    rec["name"] = name
    rec["price"] = int(price)
    rec["team"] = team
    rec["seed_incomplete"] = not (has_complete_fields and has_valid_stats)
    rec["pool_eligible"] = not rec["seed_incomplete"]
    return rec


def load_previous_rosters(path="previous_rosters.json"):
    """Load previous-season rosters from previous_rosters.json if present,
    otherwise from the RETAINED_PLAYERS seed data. Marks incomplete records as
    seed_incomplete=True without inventing missing attributes."""
    raw = None
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            raise ValueError("previous_rosters.json must map team codes to player lists")
    else:
        raw = RETAINED_PLAYERS

    rosters = {}
    seen_names = set()
    for team in TEAM_COLORS:
        team_list = raw.get(team, [])
        if not isinstance(team_list, list):
            raise ValueError(f"Roster for {team} must be a list")
        rosters[team] = [validate_roster_record(rec, team, seen_names) for rec in team_list]
    for extra_team in raw:
        if extra_team not in TEAM_COLORS:
            raise ValueError(f"Unknown team in roster data: {extra_team!r}")
    return rosters


def get_human_teams(gs):
    """Return the set of human-owned teams using _human_teams or user_team fallback.
    In active multiplayer rooms (_is_multiplayer_room=True), never fall back to a stale user_team."""
    teams = gs.get("teams", {})
    human = gs.get("_human_teams")
    if human:
        return {t for t in human if t in teams}
    if gs.get("_is_multiplayer_room"):
        return set()
    ut = gs.get("user_team")
    return {ut} if ut in teams else set()


def is_human_team(gs, team):
    """True if `team` is controlled by a human. In multiplayer rooms only _human_teams counts
    (user_team is just the host's team and may be stale or None)."""
    if not team:
        return False
    if gs.get("_is_multiplayer_room"):
        return team in get_human_teams(gs)
    return team == gs.get("user_team") or team in gs.get("_human_teams", set())

def _is_ai_controlled_team(gs, team):
    """True when AI should bid for `team`: either unclaimed/AI, or owner is temporarily disconnected."""
    if not team:
        return False
    if team in gs.get("_disconnected_ai_teams", set()):
        return True
    return not is_human_team(gs, team)


def _retention_reserve_warning(retained_count, remaining_purse):
    if retained_count >= 18:
        return []
    slots_to_18 = max(0, 18 - retained_count)
    _reserve_mult = 30
    min_reserve = slots_to_18 * _reserve_mult
    if remaining_purse < min_reserve:
        return [
            f"Remaining purse (₹{remaining_purse}L) is below the ₹{min_reserve}L reserve "
            f"recommended for {slots_to_18} remaining slots to reach an 18-player squad."
        ]
    return []


def mega_slab_prices(selected):
    """Mega Retain charges fixed slabs, not last season's price. Dearest capped player takes the first slab."""
    capped = sorted((p for p in selected if p.get("is_capped")), key=lambda p: (-p["price"], p["name"]))
    slab = {p["name"]: MEGA_CAPPED_SLABS[i] for i, p in enumerate(capped[:len(MEGA_CAPPED_SLABS)])}
    return [dict(p, price=slab.get(p["name"], MEGA_UNCAPPED_PRICE)) for p in selected]


def validate_retention(gs, team, player_names):
    """Validate retention selections for `team` against its server-side previous roster."""
    if team not in gs.get("teams", {}):
        return {"valid": False, "error": f"Unknown team: {team!r}"}
    retention = gs.get("retention") or {}
    roster = retention.get("rosters", {}).get(team, [])
    if not isinstance(player_names, list):
        return {"valid": False, "error": "retained_players must be a list of player names"}

    roster_by_name = {p["name"].lower(): p for p in roster}
    seen = set()
    selected = []
    for item in player_names:
        if not isinstance(item, str) or not item.strip():
            return {"valid": False, "error": "Each retained player must be a non-empty player name string"}
        key = item.strip().lower()
        if key in seen:
            return {"valid": False, "error": f"Duplicate player selection: {item.strip()}"}
        if key not in roster_by_name:
            return {"valid": False, "error": f"Player {item.strip()!r} is not on {team}'s previous roster"}
        seen.add(key)
        selected.append(roster_by_name[key])

    if len(selected) > 25:
        return {"valid": False, "error": "Cannot retain more than 25 players"}
    os_count = sum(1 for p in selected if p.get("is_overseas"))
    if os_count > 8:
        return {"valid": False, "error": "Cannot retain more than 8 overseas players"}
    limit = retention.get("max_retentions", MINI_MAX_RETENTIONS)
    if len(selected) > limit:
        return {"valid": False, "error": f"Cannot retain more than {limit} players"}

    capped_count = 0
    uncapped_indian_count = 0
    for p in selected:
        if not isinstance(p.get("is_capped"), bool) or not isinstance(p.get("is_overseas"), bool):
            return {"valid": False, "error": f"Player {p['name']!r} is missing valid retention eligibility classification"}
        cat = classify_rtm_player(p)
        if cat is None:
            return {"valid": False, "error": f"Uncapped overseas player {p['name']!r} is not eligible for retention"}
        if cat == "capped":
            capped_count += 1
        else:
            uncapped_indian_count += 1
    if capped_count > MINI_MAX_CAPPED_RETENTIONS:
        return {"valid": False, "error": f"Cannot retain more than {MINI_MAX_CAPPED_RETENTIONS} capped players"}
    if uncapped_indian_count > MINI_MAX_UNCAPPED_RETENTIONS:
        return {"valid": False, "error": f"Cannot retain more than {MINI_MAX_UNCAPPED_RETENTIONS} uncapped Indian players"}

    base_purse = retention.get("base_purse", MINI_PURSE)
    if gs.get("auction_mode") == "mega_retain":
        selected = mega_slab_prices(selected)
    total_cost = sum(p["price"] for p in selected)
    if total_cost > base_purse:
        return {
            "valid": False,
            "error": f"Total retention cost (₹{total_cost}L) exceeds base purse (₹{base_purse}L)"
        }

    remaining_purse = base_purse - total_cost
    warnings = _retention_reserve_warning(len(selected), remaining_purse)
    return {
        "valid": True,
        "error": None,
        "selected": selected,
        "player_names": [p["name"] for p in selected],
        "total_cost": total_cost,
        "remaining_purse": remaining_purse,
        "overseas_count": os_count,
        "warnings": warnings,
    }


def retention_summary(gs, team=None):
    """Build retention summary for one team or all teams."""
    retention = gs.get("retention") or {}
    human_teams = get_human_teams(gs)
    base_purse = retention.get("base_purse", MINI_PURSE)

    def _one(t):
        names = retention.get("selections", {}).get(t, [])
        res = validate_retention(gs, t, names)
        selected = res["selected"] if res["valid"] else []
        total_cost = res["total_cost"] if res["valid"] else 0
        remaining = res["remaining_purse"] if res["valid"] else base_purse
        os_count = res["overseas_count"] if res["valid"] else 0
        warnings = res["warnings"] if res["valid"] else []
        return {
            "team": t,
            "is_human": t in human_teams,
            "confirmed": bool(retention.get("confirmed", {}).get(t, False)),
            "base_purse": base_purse,
            "retained_players": [
                {
                    "name": p["name"],
                    "price": p["price"],
                    "role": p["role"],
                    "is_overseas": p["is_overseas"],
                    "seed_incomplete": p.get("seed_incomplete", True),
                }
                for p in selected
            ],
            "retained_count": len(selected),
            "overseas_count": os_count,
            "total_cost": total_cost,
            "remaining_purse": remaining,
            "warnings": warnings,
            "roster": [
                {
                    "name": p["name"],
                    "price": p["price"],
                    "role": p["role"],
                    "is_overseas": p["is_overseas"],
                    "seed_incomplete": p.get("seed_incomplete", True),
                }
                for p in retention.get("rosters", {}).get(t, [])
            ],
        }

    if team is not None:
        return _one(team)
    return {t: _one(t) for t in gs.get("teams", {})}


def ai_select_retentions(gs, team):
    """Select retentions for an AI-owned team using cricket value + role balance + slab efficiency,
    respecting retention caps, squad (25), overseas (8), purse, and 18-player reserve limits."""
    retention = gs.get("retention") or {}
    roster = list(retention.get("rosters", {}).get(team, []))
    base_purse = retention.get("base_purse", MINI_PURSE)
    is_mega_retain = (gs.get("auction_mode") == "mega_retain")

    def _ret_score(p):
        val = _model_value(p)
        role = str(p.get("role") or "")
        role_bonus = 220 if ("WK" in role or "All-Rounder" in role) else (100 if "Bowler" in role else 0)
        domestic_bonus = 180 if not p.get("is_overseas") else 0
        return val + role_bonus + domestic_bonus + (p.get("price", 0) * 0.25)

    candidates = sorted(roster, key=_ret_score, reverse=True)

    selected = []
    total_cost = 0
    os_count = 0
    capped_count = 0
    uncapped_count = 0
    for p in candidates:
        if len(selected) >= retention.get("max_retentions", MINI_MAX_RETENTIONS):
            break
        cat = classify_rtm_player(p)
        if cat is None:
            continue
        if cat == "capped" and capped_count >= MINI_MAX_CAPPED_RETENTIONS:
            continue
        if cat == "uncapped_indian" and uncapped_count >= MINI_MAX_UNCAPPED_RETENTIONS:
            continue
        if p.get("is_overseas") and os_count >= 8:
            continue
        # Don't lock > 3 overseas players in retention (keep flexibility for 4-OS Playing XI)
        if p.get("is_overseas") and os_count >= 3 and len(selected) >= 3:
            continue
        price = p["price"]
        if is_mega_retain:
            price = MEGA_CAPPED_SLABS[min(capped_count, 4)] if cat == "capped" else MEGA_UNCAPPED_PRICE
            # Skip overpriced retentions in mega_retain unless top-2 franchise cornerstone
            if len(selected) >= 2 and _model_value(p) < price * 0.65:
                continue
        new_cost = total_cost + price
        if new_cost > base_purse:
            continue
        new_count = len(selected) + 1
        remaining = base_purse - new_cost
        if _retention_reserve_warning(new_count, remaining):
            continue
        selected.append(p["name"])
        total_cost = new_cost
        if p.get("is_overseas"):
            os_count += 1
        if cat == "capped":
            capped_count += 1
        else:
            uncapped_count += 1
    return selected


def run_ai_retention(gs):
    """Automatically select and confirm retentions for all AI-owned teams."""
    human_teams = get_human_teams(gs)
    retention = gs["retention"]
    for team in gs["teams"]:
        if team in human_teams:
            continue
        selected = ai_select_retentions(gs, team)
        res = validate_retention(gs, team, selected)
        if not res["valid"]:
            raise ValueError(f"AI retention invalid for {team}: {res['error']}")
        retention["selections"][team] = res["player_names"]
        retention["confirmed"][team] = True
        retention["warnings"][team] = res["warnings"]
    retention["ai_done"] = True


def _sync_mini_retention_ownership(gs, newly_human_team=None, newly_ai_team=None):
    """Update Mini retention state when a team changes between human and AI ownership."""
    if gs.get("auction_mode") not in RETENTION_MODES or gs.get("phase") != "retention":
        return
    retention = gs.get("retention") or {}
    human_teams = get_human_teams(gs)
    if newly_human_team and newly_human_team in gs["teams"]:
        retention["selections"][newly_human_team] = []
        retention["confirmed"][newly_human_team] = False
        retention["warnings"][newly_human_team] = []
    if newly_ai_team and newly_ai_team in gs["teams"] and newly_ai_team not in human_teams:
        selected = ai_select_retentions(gs, newly_ai_team)
        res = validate_retention(gs, newly_ai_team, selected)
        if res["valid"]:
            retention["selections"][newly_ai_team] = res["player_names"]
            retention["confirmed"][newly_ai_team] = True
            retention["warnings"][newly_ai_team] = res["warnings"]


def apply_retention(gs):
    """Apply confirmed retention selections to team squads and deduct contract prices."""
    retention = gs["retention"]
    base_purse = retention.get("base_purse", MINI_PURSE)
    for team, t_data in gs["teams"].items():
        names = retention["selections"].get(team, [])
        res = validate_retention(gs, team, names)
        if not res["valid"]:
            raise ValueError(f"Invalid retention for {team}: {res['error']}")
        t_data["squad"] = []
        t_data["total_players"] = 0
        t_data["overseas_count"] = 0
        t_data["budget"] = base_purse
        for p in res["selected"]:
            entry = {
                "name": p["name"],
                "price": p["price"],
                "role": p["role"],
                "is_overseas": p["is_overseas"],
                "bat_style": p.get("bat_style", ""),
                "bowl_style": p.get("bowl_style", ""),
            }
            if p.get("country"):
                entry["country"] = p["country"]
            t_data["squad"].append(entry)
            t_data["total_players"] += 1
            if p["is_overseas"]:
                t_data["overseas_count"] += 1
            t_data["budget"] -= p["price"]


def build_mini_pool(gs):
    """Build Mini Auction pool from the 574 CSV players excluding retained players,
    plus released previous-season players that have complete player data."""
    retention = gs.get("retention") or {}
    retained_names = {
        name.lower()
        for names in retention.get("selections", {}).values()
        for name in names
    }
    base_csv = load_players(skip_retained=False)
    pool = []
    seen_ids = set()
    for p in base_csv:
        key = p["name"].lower()
        pid = p["id"]
        if key in retained_names or pid in seen_ids:
            continue
        seen_ids.add(pid)
        pool.append(p)

    for team, roster in retention.get("rosters", {}).items():
        for rec in roster:
            key = rec["name"].lower()
            if key in retained_names:
                continue
            if rec.get("seed_incomplete", True):
                continue
            if rec.get("id") in seen_ids:
                continue
            player_obj = {k: rec[k] for k in REQUIRED_PLAYER_FIELDS}
            validate_player_record(player_obj)
            seen_ids.add(player_obj["id"])
            pool.append(player_obj)
    # Merge in any new 2027 post-auction players & update last_team for 2027 movers
    post_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ipl2027_post_auction.json")
    if os.path.exists(post_path):
        try:
            with open(post_path, "r", encoding="utf-8") as f:
                post_teams = json.load(f).get("teams", {})
            team_by_name = {}
            next_2027_id = 90001
            for t_code, t_info in post_teams.items():
                for rec in t_info.get("retained", []):
                    nm = str(rec.get("name") or "").strip()
                    if not nm:
                        continue
                    nn = _normalize_player_name(nm)
                    team_by_name[nn] = t_code
                    if nn in supp_names or any(_normalize_player_name(p["name"]) == nn for p in pool):
                        continue
                    is_capped = bool(rec.get("is_capped", rec.get("is_overseas", False)))
                    set_name, set_no = _fallback_set_for(rec.get("role"), is_capped)
                    base_p = 200 if is_capped and int(rec.get("price_lakh") or 0) >= 500 else (100 if is_capped else 30)
                    new_p = {
                        "id": next_2027_id,
                        "set": set_name,
                        "set_no": set_no,
                        "name": nm,
                        "country": rec.get("country") or ("Overseas" if rec.get("is_overseas") else "India"),
                        "role": rec.get("role") or "All-Rounder",
                        "base_price": base_p,
                        "is_overseas": bool(rec.get("is_overseas")),
                        "is_capped": is_capped,
                        "bat_style": "",
                        "bowl_style": "",
                        "age": "24",
                        "stats": {"ipl_matches": 15 if is_capped else 2, "prev_teams": t_code, "last_team": t_code},
                    }
                    validate_player_record(new_p)
                    next_2027_id += 1
                    supp_names.add(nn)
                    pool.append(new_p)
            for p in pool:
                nn = _normalize_player_name(p["name"])
                if nn in team_by_name:
                    p.setdefault("stats", {})["last_team"] = team_by_name[nn]
        except Exception:
            pass

    return order_pool_by_set(current_only(pool))


def load_current_squads():
    """Each franchise's current post-auction squad (data/ipl2027_post_auction.json, fallback mini) in retention-roster form."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(base_dir, "data", "ipl2027_post_auction.json")
    if not os.path.exists(path):
        path = os.path.join(base_dir, "data", "ipl2027_mini.json")
    with open(path, "r", encoding="utf-8") as f:
        teams = json.load(f).get("teams", {})
    key = lambda n: re.sub(r'[^a-z0-9]', '', n.lower())
    capped = {}
    for p in build_legends_player_pool() + build_mega_player_pool():   # later (auction CSV) wins
        capped[key(p["name"])] = bool(p["is_capped"])
    rosters = {}
    for team in TEAM_COLORS:
        rosters[team] = [{
            "name": r["name"], "price": int(r.get("price_lakh") or 0), "role": r.get("role") or "All-Rounder",
            "country": r.get("country", ""), "is_overseas": bool(r["is_overseas"]),
            # Unknown players: an overseas one has played international cricket, an Indian one is taken as uncapped.
            "is_capped": capped.get(key(r["name"]), bool(r["is_overseas"])),
            "bat_style": "", "bowl_style": "", "seed_incomplete": False,
        } for r in teams.get(team, {}).get("retained", [])]
    return rosters


def start_mega_retain_auction(gs):
    """Everyone not retained goes into the full mega pool; unused retention slots become RTM cards."""
    selections = gs["retention"]["selections"]
    key = lambda n: re.sub(r'[^a-z0-9]', '', n.lower())
    kept = {key(n) for names in selections.values() for n in names}
    released = {key(p["name"]): (team, p) for team, roster in gs["retention"]["rosters"].items()
                for p in roster if key(p["name"]) not in kept}
    pool, seen = [], set()
    for player in build_mega_player_pool():
        k = key(player["name"])
        if k in kept or k in seen:
            continue
        seen.add(k)
        # RTM belongs to the franchise that has just released the player, nobody else.
        pool.append(dict(player, stats=dict(player["stats"], last_team=released[k][0] if k in released else "")))
    for i, (k, (team, p)) in enumerate(released.items()):
        if k not in seen:
            set_name, set_no = _fallback_set_for(p["role"], p["is_capped"])
            pool.append({"id": 4000 + i, "set": set_name, "set_no": set_no, "name": p["name"],
                         "country": p["country"], "role": p["role"], "base_price": 100 if p["is_capped"] else 30,
                         "is_overseas": p["is_overseas"], "is_capped": p["is_capped"], "bat_style": "RHB",
                         "bowl_style": "", "age": "",
                         "stats": {"ipl_matches": 0, "prev_teams": team, "last_team": team}})
    gs["players_pool"] = order_pool_by_set(pool, mega=True)
    gs["rtm_cards_available"], gs["rtm_used_capped"], gs["rtm_used_uncapped"] = {}, {}, {}
    for team, roster in gs["retention"]["rosters"].items():
        names = set(selections.get(team, []))
        cats = [classify_rtm_player(p) for p in roster if p["name"] in names]
        gs["rtm_cards_available"][team] = MEGA_RTM_CARDS - len(cats)
        gs["rtm_used_capped"][team] = cats.count("capped")
        gs["rtm_used_uncapped"][team] = cats.count("uncapped_indian")


def finalize_retention(gs):
    """Finalize Mini Auction retention: run AI retention, verify all human owners confirmed,
    apply squads/purses, build mini pool, zero RTM cards, and transition to auction phase."""
    with retention_lock:
        if gs.get("auction_mode") not in RETENTION_MODES:
            raise ValueError("Retention finalization is only valid in a retention mode")
        if gs.get("phase") != "retention":
            raise ValueError("Retention has already been finalized")

        run_ai_retention(gs)

        human_teams = get_human_teams(gs)
        unconfirmed = [
            t for t in sorted(human_teams)
            if not gs["retention"]["confirmed"].get(t, False)
        ]
        if unconfirmed:
            raise PermissionError(
                f"Cannot finalize retention while human teams have not confirmed: {', '.join(unconfirmed)}"
            )

        apply_retention(gs)
        if gs.get("auction_mode") == "mega_retain":
            start_mega_retain_auction(gs)
        else:
            gs["players_pool"] = build_mini_pool(gs)
            gs["rtm_cards_available"] = {t: 0 for t in gs["teams"]}
        gs["phase"] = "auction"
        gs["retention"]["phase"] = "auction"
        gs["retention"]["finalized"] = True
    return gs


def create_fresh_game_state(mode="legacy"):
    if mode not in AUCTION_MODES:
        raise ValueError(f"Unknown auction mode: {mode!r}")
    state = {
        "teams": build_initial_teams(),
        "players_pool": current_only(PLAYERS_POOL_MASTER) if mode == "legacy" else list(PLAYERS_POOL_MASTER),
        "current_player": None,
        "current_bid": 0,
        "current_bidder": None,
        "ai_valuations": {},
        "sold_history": [],
        "unsold_players": [],
        "additional_set": [],  # Unsold players come back at the end
        "auction_log_cards": [],  # Player cards for completed auctions
        "bid_history": [],
        "user_team": "RCB",
        "user_passed": False,
        "total_sold": 0,
        "total_unsold": 0,
        "auction_started": False,
        "round_num": 0,
        "last_result": None,
        "rtm_cards_available": dict(RTM_CARDS_INITIAL),
        "rtm_in_progress": False,
        "rtm_eligible_team": None,
        "rtm_highest_bidder": None,
        "rtm_highest_bid": 0,
        "_prev_bidder": None,  # For tracking bidding battles
        "_battle_stall_rounds": 0,  # Counter for battle stalls
        "_human_teams": set(),  # Teams controlled by human players in multiplayer
        "_disconnected_ai_teams": set(),  # Disconnected human franchises temporarily managed by AI
        "_fallback_ai_valuations": {},
        "_ai_withdrawn": set(),
        "_ai_bid_interest": set(),
        "_ai_val_meta": {},
        "_current_timer_secs": 10,
        "bid_timer_seconds": 10,
        "trades": [],
        "trade_seq": 0,
    }
    state["auction_mode"] = mode
    if mode == "mega":
        state["teams"] = build_empty_teams(MEGA_PURSE)
        state["players_pool"] = build_mega_player_pool()
        state["rtm_cards_available"] = {t: MEGA_RTM_CARDS for t in state["teams"]}
        state["rtm_used_capped"] = {t: 0 for t in state["teams"]}
        state["rtm_used_uncapped"] = {t: 0 for t in state["teams"]}
    elif mode in RETENTION_MODES:
        state["teams"] = build_empty_teams(MINI_PURSE)
        state["players_pool"] = []
        state["rtm_cards_available"] = {t: 0 for t in state["teams"]}
        state["phase"] = "retention"
        rosters = load_current_squads() if mode == "mega_retain" else load_previous_rosters()
        state["retention"] = {
            "phase": "retention",
            "base_purse": MINI_PURSE,
            "rosters": rosters,
            "selections": {t: [] for t in state["teams"]},
            "confirmed": {t: False for t in state["teams"]},
            "warnings": {t: [] for t in state["teams"]},
            "ai_done": False,
            "finalized": False,
            "max_retentions": MINI_MAX_RETENTIONS,
        }
    if state.get("auction_mode") in INTL_MODES:
        state["teams"] = {}
        for _t in INTL_MODE_TEAMS[mode]:
            _full = INTL_TEAM_COUNTRY[_t]
            state["teams"][_t] = {
                "budget": INTL_PURSE, "squad": [], "total_players": 0, "overseas_count": 0,
                "colors": ALL_TEAM_COLORS[_t], "strategy": TEAM_STRATEGIES[_t],
                "pitch": TEAM_PITCH_PROFILE[_t], "full_name": _full,
            }
        state["user_team"] = INTL_MODE_TEAMS[mode][0]
        state["rtm_cards_available"] = {t: 0 for t in state["teams"]}
        state["players_pool"] = build_intl_player_pool(mode)
    if state.get("auction_mode") == "legends":
        state["teams"] = build_empty_teams(LEGENDS_PURSE)
        for _t, (_full, _color, _style) in LEGEND_TEAMS.items():
            state["teams"][_t] = {
                "budget": LEGENDS_PURSE, "squad": [], "total_players": 0, "overseas_count": 0,
                "colors": ALL_TEAM_COLORS[_t], "strategy": TEAM_STRATEGIES[_t],
                "pitch": TEAM_PITCH_PROFILE[_t], "full_name": _full,
            }
        state["rtm_cards_available"] = {t: 0 for t in state["teams"]}
        state["players_pool"] = build_legends_player_pool()
    if state.get("auction_mode") == "mini_2027":
        state["rtm_cards_available"] = {t: 0 for t in state["teams"]}   # IPL mini auctions have no RTM
        mini_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ipl2027_mini.json")
        if os.path.exists(mini_path):
            with open(mini_path, "r", encoding="utf-8") as _mf:
                _mdata = json.load(_mf)
            for _t, _info in _mdata.get("teams", {}).items():
                if _t in state["teams"]:
                    state["teams"][_t]["budget"] = _info["purse_lakh"]
                    state["teams"][_t]["total_players"] = 25 - _info["open_slots"]
                    state["teams"][_t]["overseas_count"] = 8 - _info["overseas_slots"]
                    state["teams"][_t]["squad"] = [
                        {"name": _r["name"], "price": _r.get("price_lakh", 0), "role": _r.get("role", ""), "country": _r.get("country", ""), "is_overseas": bool(_r["is_overseas"]), "retained": True}
                        for _r in _info.get("retained", [])
                    ]
            shortlist_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ipl2027_shortlist.json")
            if os.path.exists(shortlist_path):
                with open(shortlist_path, "r", encoding="utf-8") as _sf:
                    _sdata = json.load(_sf)
                _raw_players = _sdata.get("players", _sdata) if isinstance(_sdata, dict) else _sdata
                _by_set = {}
                _mega_by_name = {
                    re.sub(r'[^a-z0-9]', '', _mp['name'].lower()): _mp
                    for _mp in build_mega_player_pool()
                }
                for _idx, _p in enumerate(_raw_players, 1):
                    _sno = int(_p.get("set_no", 1))
                    _country = _p.get("country", "India")
                    _norm = re.sub(r'[^a-z0-9]', '', _p["name"].lower())
                    _matched = _mega_by_name.get(_norm)
                    _stats = dict(_matched["stats"]) if _matched and _matched.get("stats") else {"ipl_matches": None, "prev_teams": "", "last_team": ""}
                    if not _stats.get("last_team") and _stats.get("prev_teams"):
                        _pts = [x.strip() for x in str(_stats["prev_teams"]).split(",") if x.strip()]
                        if _pts:
                            _stats["last_team"] = _pts[-1]
                    _by_set.setdefault(_sno, []).append({
                        "id": _p.get("id", 2000 + _idx),
                        "set": _p.get("set_code") or _p.get("set") or f"S{_sno}",
                        "set_no": _sno,
                        "name": _p["name"],
                        "country": _country,
                        "age": _p.get("age", ""),
                        "role": _p.get("role", "Batter"),
                        "base_price": int(_p.get("base_price_lakh") or _p.get("base_price") or 30),
                        "is_overseas": bool(_p.get("is_overseas", _country != "India")),
                        "is_capped": (_p.get("status") == "Capped") if "status" in _p else bool(_p.get("is_capped", False)),
                        "stats": _stats,
                    })
                _ordered = []
                for _sno in sorted(_by_set.keys()):
                    _grp = _by_set[_sno]
                    random.shuffle(_grp)
                    _ordered.extend(_grp)
                state["players_pool"] = _ordered
            else:
                state["players_pool"] = list(_mdata.get("players", []))
    return state

_current_game_state = contextvars.ContextVar('current_game_state', default=None)
default_game_state = create_fresh_game_state()
game_state = LocalProxy(lambda: default_game_state if _current_game_state.get() is None else _current_game_state.get())

MODE_RULES = {
    "legacy": {
        "min_squad": 18,
        "max_squad": 25,
        "max_overseas": 8,
        "reserve_per_slot": 30,  # flat Rs 30L per empty slot up to min_squad
        "increments": [(100, 5), (200, 10), (500, 20)],
        "increment_default": 25,
    },
    "mega": {
        "min_squad": 18,
        "max_squad": 25,
        "max_overseas": 8,
        "reserve_per_slot": 30,  # flat Rs 30L per empty slot up to min_squad
        "increments": [(100, 5), (200, 10), (500, 20)],
        "increment_default": 25,
    },
    "mini_2027": {
        "min_squad": 18,
        "max_squad": 25,
        "max_overseas": 8,
        "max_overseas_price_lakh": 1800,  # IPL mini-auction ₹18 Cr cap for overseas players
        "reserve_per_slot": 30,  # flat Rs 30L per empty slot up to min_squad
        "increments": [(100, 5), (200, 10), (500, 20)],
        "increment_default": 25,
    },
    "legends": {
        "min_squad": 15,
        "max_squad": 20,
        "max_overseas": 10,
        "max_xi_overseas": 6,
        "reserve_per_slot": 30,  # flat Rs 30L per empty slot up to min_squad
        "increments": [(100, 5), (200, 10), (500, 20)],
        "increment_default": 25,
    },
    "intl_odi": {
        "min_squad": 18, "max_squad": 25, "max_overseas": 8, "max_xi_overseas": 4,
        "reserve_per_slot": 30, "increments": [(100, 5), (200, 10), (500, 20)], "increment_default": 25,
    },
    "intl_test": {
        "min_squad": 18, "max_squad": 25, "max_overseas": 8, "max_xi_overseas": 4,
        "reserve_per_slot": 30, "increments": [(100, 5), (200, 10), (500, 20)], "increment_default": 25,
    },
    "intl_t20i": {
        "min_squad": 18, "max_squad": 25, "max_overseas": 8, "max_xi_overseas": 4,
        "reserve_per_slot": 30, "increments": [(100, 5), (200, 10), (500, 20)], "increment_default": 25,
    },
}


def get_mode_rules(mode=None):
    if mode is None:
        gs = _current_game_state.get()
        if gs is None:
            gs = default_game_state
        mode = gs.get("auction_mode", "legacy")
    return MODE_RULES.get(mode, MODE_RULES["legacy"])


def squad_limits(mode=None):
    """(min_squad, max_squad, max_overseas) for a mode (default: the current game's)."""
    r = get_mode_rules(mode)
    return r["min_squad"], r["max_squad"], r["max_overseas"]

def get_increment(price, mode=None):
    """
    IPL Auction Bid Increment System (data-driven per mode).
    All modes: <100L -> +5L, 100-200L -> +10L, 200-500L -> +20L, 500L+ -> +25L.
    """
    rules = get_mode_rules(mode)
    for threshold, step in rules["increments"]:
        if price < threshold:
            return step
    return rules["increment_default"]

def fmt_cr(lakhs):
    return f"₹{(lakhs or 0) / 100:.2f} Cr"

def create_player_card(player, winner, price, status="sold"):
    """Create a player card for auction log"""
    import datetime
    if status == "sold_rtm":
        complete_rtm(game_state, winner, player)  # mega: consume card + update trackers (no-op in legacy)
    player_card = {
        "card_id": len(game_state['auction_log_cards']) + 1,
        "name":        player['name'],
        "role":        player['role'],
        "team":        winner or "UNSOLD",
        "price":       price if winner else 0,
        "base_price":  player['base_price'],
        "is_overseas": player['is_overseas'],
        "country":     player['country'],
        "set":         player.get('set', 'Unknown'),
        "status":      status,
        "color":       ALL_TEAM_COLORS.get(winner, {}).get("primary", "#666") if winner else "#666",
        "timestamp":   datetime.datetime.now().strftime('%H:%M:%S'),
        "player":      player,
        "bid_log":     [b for b in game_state.get('bid_history', []) if b.get('player_name') == player.get('name')],
    }
    game_state['auction_log_cards'].insert(0, player_card)  # Most recent first
    try:
        _announce_sale(player_card, status)
    except Exception as e:                                   # an announcement must never break a sale
        print(f"[sale announce] skipped: {e}")
    return player_card


SALE_DISPLAY_MS = 3500          # how long the sold card stays up; the next player starts only after this


def _announce_sale(card, status):
    """Multiplayer rooms: post 'X sold to TEAM for Rs Y' in the room chat and show the sold card on every screen.
    Also stamps the sale time so the next player is not brought out before the card has been seen."""
    gs = _current_game_state.get()
    if gs is None:
        gs = default_game_state
    gs['_last_sale_ts'] = time.monotonic()
    if not gs.get('_is_multiplayer_room'):
        return
    room = next((r for r in list(rooms.values()) if r.get('game_state') is gs), None)   # no rooms_lock: caller may hold it
    if not room:
        return
    name, team, price = card['name'], card['team'], card['price']
    sold = status in ('sold', 'sold_rtm') and team != 'UNSOLD'
    if sold:
        text = f"🔨 {name} SOLD to {team} for {fmt_cr(price)}" + (" (via RTM)" if status == 'sold_rtm' else "")
    else:
        text = f"❌ {name} went UNSOLD"
    room['_chat_seq'] = room.get('_chat_seq', 0) + 1
    msg = {"id": room['_chat_seq'], "sid": None, "name": "AUCTION", "team": team if sold else None,
           "text": text, "ts": int(time.time() * 1000), "system": True}
    chat = room.setdefault('chat', [])
    chat.append(msg)
    if len(chat) > CHAT_HISTORY_LIMIT:
        del chat[:len(chat) - CHAT_HISTORY_LIMIT]
    socketio.emit('chat_message', msg, to=room['id'])
    socketio.emit('sale_announcement', {
        "event_id": uuid.uuid4().hex, "player": name, "role": card.get('role'), "team": team if sold else None,
        "price": price if sold else 0, "sold": sold, "rtm": status == 'sold_rtm',
        "overseas": bool(card.get('is_overseas')), "hold_ms": SALE_DISPLAY_MS,
    }, to=room['id'])

# ─── SQUAD ANALYSIS HELPERS ───────────────────────────────────────────────────
def analyse_squad(team_name):
    """
    Deep analysis of current squad for a team.
    Returns gaps, counts, budget pressure, overseas status.
    """
    t = game_state['teams'][team_name]
    squad = t['squad']
    
    # Count by role
    wk_count   = sum(1 for p in squad if 'WK' in p.get('role', '') or p.get('role','') == 'WK-Batter')
    bat_count  = sum(1 for p in squad if p.get('role','') == 'Batter')
    ar_count   = sum(1 for p in squad if 'All-Rounder' in p.get('role',''))
    bowl_count = sum(1 for p in squad if 'bowl' in p.get('role', '').lower() or 'spinner' in p.get('role', '').lower())
    os_count   = t['overseas_count']
    total      = t['total_players']
    budget     = t['budget']
    remaining_spots = squad_limits()[1] - total
    remaining_os_spots = squad_limits()[2] - os_count
    
    # Bat-style diversity (LHB vs RHB)
    lhb_count = sum(1 for p in squad if 'LHB' in p.get('bat_style','') or 'Left' in p.get('bat_style',''))
    rhb_count = sum(1 for p in squad if 'RHB' in p.get('bat_style',''))
    
    # Bowling type breakdown
    spin_bowlers  = sum(1 for p in squad if any(k in p.get('bowl_style','') for k in ['Spin','spin','Off Spin','Leg Spin','Slow','Unorthodox','Orthodox']))
    pace_bowlers  = sum(1 for p in squad if any(k in p.get('bowl_style','') for k in ['Fast','Medium','Pace','pace']))
    
    # Batting role breakdown (total batting resources including WK and batting ARs)
    # Count primary batters (role=Batter or WK-Batter)
    pure_batters = sum(1 for p in squad if p.get('role','') in ['Batter', 'WK-Batter'])
    # Batting ARs who primarily add batting depth
    batting_ars = sum(1 for p in squad if 'All-Rounder' in p.get('role','') and p.get('bowl_style','') in ['', 'RIGHT ARM Off Spin', 'RIGHT ARM Leg Spin'])
    total_batting_depth = pure_batters + batting_ars  # Total batting resources for XI
    
    # Gaps vs SQUAD_COMPOSITION_TARGETS
    gaps = {}
    for role, targets in SQUAD_COMPOSITION_TARGETS.items():
        if role == "WK-Batter":   current = wk_count
        elif role == "Batter":    current = bat_count
        elif role == "All-Rounder": current = ar_count
        elif role == "Bowler":    current = bowl_count
        else: current = 0
        
        shortage = max(0, targets['min'] - current)
        gaps[role] = {
            "current": current,
            "min_needed": targets['min'],
            "max_wanted": targets['max'],
            "shortage": shortage,
            "priority": targets['priority'] if shortage > 0 else "none"
        }
    
    # Budget pressure: how much per remaining slot
    budget_per_slot = budget / remaining_spots if remaining_spots > 0 else 0
    budget_pressure = "critical" if budget_per_slot < 50 else "high" if budget_per_slot < 150 else "medium" if budget_per_slot < 400 else "low"
    
    # Critical gaps (roles where we're below minimum)
    critical_gaps = [role for role, g in gaps.items() if g['shortage'] > 0]
    
    return {
        "wk": wk_count, "batters": bat_count, "all_rounders": ar_count, "bowlers": bowl_count,
        "total": total, "overseas": os_count,
        "remaining_spots": remaining_spots, "remaining_os_spots": remaining_os_spots,
        "lhb": lhb_count, "rhb": rhb_count,
        "spin_bowlers": spin_bowlers, "pace_bowlers": pace_bowlers,
        "pure_batters": pure_batters, "batting_ars": batting_ars, "total_batting_depth": total_batting_depth,
        "budget": budget, "budget_per_slot": round(budget_per_slot),
        "budget_pressure": budget_pressure,
        "gaps": gaps, "critical_gaps": critical_gaps,
    }

def player_fits_xi_need(player, squad_analysis, team_name):
    """
    Score 0.0-3.0 of how critically this player fills a playing XI gap.
    Higher = more urgently needed.
    """
    role = player.get('role','')
    bat_style = player.get('bat_style','')
    bowl_style = player.get('bowl_style','')
    is_overseas = player.get('is_overseas', False)
    pitch = TEAM_PITCH_PROFILE[team_name]
    sa = squad_analysis
    strat = TEAM_STRATEGIES[team_name]
    
    score = 0.0
    
    # 1. Critical role gaps (shortage > 0)
    role_key = role if role in SQUAD_COMPOSITION_TARGETS else None
    if role_key and sa['gaps'].get(role_key, {}).get('shortage', 0) > 0:
        shortage = sa['gaps'][role_key]['shortage']
        score += 1.0 * shortage  # 1.0 per missing player in critical role
    
    # 2. Role fills urgent strategy need
    urgency_match = any(
        urg.lower() in (role + ' ' + bowl_style + ' ' + bat_style).lower()
        for urg in strat.get('urgency_roles', [])
    )
    if urgency_match:
        score += 0.8
    
    # 3. SQUAD SATURATION CHECKS - Don't bid if already have enough
    is_spinner = any(k in bowl_style for k in ['Spin','Slow','Orthodox','Unorthodox','Leg Spin','Off Spin'])
    is_pacer   = any(k in bowl_style for k in ['Fast','Medium','Pace'])
    is_batter  = role in ['Batter', 'WK-Batter'] or 'Batter' in role
    is_batting_ar = 'All-Rounder' in role and bowl_style in ['', 'RIGHT ARM Off Spin', 'RIGHT ARM Leg Spin']
    
    # Bowling type saturation - reduce score if already have too many
    if is_spinner and sa['spin_bowlers'] >= 4:
        score *= 0.3  # Already have 4+ spinners, don't need more
    elif is_spinner and sa['spin_bowlers'] >= 3:
        score *= 0.6  # Have 3 spinners, somewhat saturated
    
    if is_pacer and sa['pace_bowlers'] >= 6:
        score *= 0.3  # Already have 6+ pacers, don't need more
    elif is_pacer and sa['pace_bowlers'] >= 5:
        score *= 0.6  # Have 5 pacers, somewhat saturated
    
    # Batting depth saturation - XI needs ~7 batters (including WK and ARs)
    # Saturated if team has 8-9+ batting resources (playing XI set, now focusing on backups)
    if (is_batter or is_batting_ar) and sa['total_batting_depth'] >= 9:
        score *= 0.2  # Playing XI batting set, only backup needs
    elif (is_batter or is_batting_ar) and sa['total_batting_depth'] >= 8:
        score *= 0.4  # Nearly complete batting lineup, selective
    elif (is_batter or is_batting_ar) and sa['total_batting_depth'] >= 7:
        score *= 0.6  # Adequate batting depth, focus on quality backups

    # Wicketkeeper saturation - no team needs 3 expensive keepers
    if 'WK' in role and sa['wk'] >= 2:
        score *= 0.4

    # Bowling variety bonus - every T20 attack needs both spin & pace
    if is_spinner and sa['spin_bowlers'] == 0:
        score += 0.5
    if is_pacer and sa['pace_bowlers'] == 0:
        score += 0.5
    
    # All-rounder saturation (bowling ARs separate from batting depth)
    if 'All-Rounder' in role and not is_batting_ar and sa['all_rounders'] >= 4:
        score *= 0.6  # Have 4+ bowling all-rounders, selective
    
    # 4. Pitch compatibility bonus (only if not saturated)
    if is_spinner and pitch['spin_pref'] > 0.7 and sa['spin_bowlers'] < 4:
        score += 0.6
    elif is_pacer and pitch['pace_pref'] > 0.7 and sa['pace_bowlers'] < 6:
        score += 0.6
    elif is_spinner and pitch['spin_pref'] > 0.55 and sa['spin_bowlers'] < 3:
        score += 0.3
    elif is_pacer and pitch['pace_pref'] > 0.55 and sa['pace_bowlers'] < 5:
        score += 0.3
    
    # 5. LHB/RHB balance (value LHB if team is too RHB heavy)
    if sa['lhb'] < 3 and 'LHB' in bat_style:
        score += 0.3
    if sa['rhb'] < 4 and 'RHB' in bat_style:
        score += 0.2
    
    # 6. Overseas XI discipline & domestic-core efficiency (only 4 overseas can play in XI!)
    if is_overseas:
        if sa['overseas'] >= 4:
            # Already have 4 overseas starters for the XI; extra overseas are bench cover
            score *= 0.55
        elif sa['remaining_os_spots'] == 1:
            score += 0.5 if role in ['Bowler', 'All-Rounder'] else 0.2
        elif sa['remaining_os_spots'] > 1:
            score += 0.2
    elif player.get('is_capped') and role_key and sa['gaps'].get(role_key, {}).get('shortage', 0) > 0:
        # Capped Indian starter fills an XI slot without burning an overseas spot
        score += 0.35
    
    # 7. Budget pressure penalty - if critically low, reduce desire
    if sa['budget_pressure'] == 'critical':
        score *= 0.4
    elif sa['budget_pressure'] == 'high':
        score *= 0.7
    
    return min(score, 3.0)

def compute_market_value(player):
    """
    Compute a BASELINE technical market value for a player from their attributes.
    This is the floor value - AI will add brand, marquee, and captain premiums on top.
    Used as the anchor for AI valuations.
    """
    role = player.get('role','')
    is_overseas = player.get('is_overseas', False)
    is_capped = player.get('is_capped', False)
    ipl_matches = player.get('stats',{}).get('ipl_matches') or 0
    base_price = player.get('base_price', 30)
    set_no = player.get('set_no', 99)  # Get auction set number
    
    rating = player.get('stats', {}).get('rating')   # Legends pool: value follows the all-time rating
    if rating:
        return int(max(base_price, 30 + 1500 * max(0.0, (rating - 60) / 39.0) ** 2))
    
    # Start from base price
    value = base_price
    
    # Capped international multiplier (realistic market value)
    if is_capped and is_overseas:
        value = max(value, 250)  # overseas capped floor
        if ipl_matches > 50: value = max(value, 500)
        if ipl_matches > 80: value = max(value, 750)
        if ipl_matches > 100: value = max(value, 950)
    elif is_capped and not is_overseas:
        value = max(value, 100)   # Any capped Indian
        if ipl_matches > 30: value = max(value, 200)
        if ipl_matches > 50: value = max(value, 300)   # Solid regular
        if ipl_matches > 80: value = max(value, 450)   # Experienced
        if ipl_matches > 120: value = max(value, 650)  # Veteran
    elif not is_capped:
        # Uncapped - stay near base
        value = min(int(value * 1.4), 150)
    
    # Basic role premiums (technical scarcity only)
    if 'WK' in role:
        value = int(value * 1.15)  # WK scarcity
    
    if 'All-Rounder' in role:
        value = int(value * 1.12)  # Versatility value

    # T20 bowling archetype scarcity (wrist-spinners & left-arm pacers are high-impact match winners)
    bowl_s = str(player.get('bowl_style') or '').lower()
    if any(k in bowl_s for k in ('leg spin', 'unorthodox', 'chinaman')):
        value = int(value * 1.15)
    elif 'fast' in bowl_s and any(k in bowl_s for k in ('la ', 'left')):
        value = int(value * 1.12)

    # Prime T20 age curve (22-30 peak vs 35+ veteran discount unless marquee captain/WK)
    try:
        age_val = int(float(str(player.get('age') or '').strip() or 0))
    except (TypeError, ValueError):
        age_val = 0
    if 22 <= age_val <= 30 and (is_capped or ipl_matches >= 15):
        value = int(value * 1.08)
    elif age_val >= 35 and ipl_matches < 100:
        value = int(value * 0.85)
    
    # Moderate early-set marquee factor
    if set_no == 1:
        value = int(value * 1.35)
    elif set_no == 2:
        value = int(value * 1.2)
    elif set_no == 3:
        value = int(value * 1.1)
    # Sets 4+ use base value (teams' budgets depleting)
    
    # NOTE: Brand value, marquee premiums, captain bonuses will be added by AI expert
    return int(value)

def generate_ai_valuations(player):
    """
    MASTER AI VALUATION ENGINE.
    
    For each AI team, computes a max bid (in Lakhs) using:
    1. Squad composition analysis (what roles are missing)
    2. Playing XI template matching
    3. Home pitch preferences  
    4. Budget pressure / remaining slots
    5. Market value anchoring
    6. Team personality / bidding style
    
    Then sends a rich, structured prompt to Llama 3.3 for final numbers.
    """
    
    # ── Pre-compute squad analysis for all teams ──
    team_analyses = {}
    for team in game_state['teams']:
        if is_human_team(game_state, team):
            continue
        team_analyses[team] = analyse_squad(team)
    
    # ── RTM Logic: Exclude previous team from bidding if they have RTM cards ──
    previous_team = (player.get('stats', {}).get('last_team') or '').strip()
    rtm_eligible_team = None
    if previous_team and previous_team in game_state['teams']:
        # Check if previous team has RTM cards available
        rtm_cards = game_state.get('rtm_cards_available', {}).get(previous_team, 0)
        if rtm_allowed(game_state, previous_team, player):
            rtm_eligible_team = previous_team
            # Store for later RTM exercise
            game_state['rtm_eligible_team'] = previous_team
    
    # ── Compute base market value for this player ──
    market_value = compute_market_value(player)
    
    # ── Build per-team context ──
    teams_context = []
    hard_zeros = {}  # teams that definitively cannot/will not bid
    
    for team, sa in team_analyses.items():
        t_data = game_state['teams'][team]
        
        # RTM RULE: Previous team doesn't bid initially (waits for RTM)
        if rtm_eligible_team and team == rtm_eligible_team:
            hard_zeros[team] = 0
            continue
        strat = TEAM_STRATEGIES[team]
        pitch = TEAM_PITCH_PROFILE[team]
        
        # HARD RULE: Overseas player but no overseas slots
        if player['is_overseas'] and sa['remaining_os_spots'] <= 0:
            hard_zeros[team] = 0
            continue
        
        # HARD RULE: Squad full
        if sa['remaining_spots'] <= 0:
            hard_zeros[team] = 0
            continue
        
        # HARD RULE: Budget too low even for base price
        if t_data['budget'] < player['base_price']:
            hard_zeros[team] = 0
            continue
        
        # SOFT RULE: SRH won't bid for overseas
        if team == 'SRH' and player['is_overseas']:
            hard_zeros[team] = 0
            continue
        
        # SOFT RULE: Player role is in team's avoid list
        role_avoided = any(
            avoid.lower() in (player['role'] + ' ' + player.get('bowl_style','') + ' ' + ('Overseas' if player['is_overseas'] else 'Indian')).lower()
            for avoid in strat.get('avoid_roles', [])
        )
        if role_avoided:
            hard_zeros[team] = 0
            continue
        
        critical_gaps_str = ', '.join(sa['critical_gaps']) if sa['critical_gaps'] else 'None'

        # Compute per-team XI fit score for this player
        xi_score = round(player_fits_xi_need(player, sa, team), 2)

        # Bowling saturation label for this player
        is_p_spinner = any(k in player.get('bowl_style','') for k in ['Spin','Slow','Orthodox','Unorthodox','Leg Spin','Off Spin'])
        is_p_pacer   = any(k in player.get('bowl_style','') for k in ['Fast','Medium','Pace'])
        if is_p_spinner:
            if sa['spin_bowlers'] >= 4:   bowl_sat = 'SPIN_SATURATED'
            elif sa['spin_bowlers'] >= 3: bowl_sat = 'SPIN_ADEQUATE'
            else:                          bowl_sat = 'NONE'
        elif is_p_pacer:
            if sa['pace_bowlers'] >= 6:   bowl_sat = 'PACE_SATURATED'
            elif sa['pace_bowlers'] >= 5: bowl_sat = 'PACE_ADEQUATE'
            else:                          bowl_sat = 'NONE'
        else:
            bowl_sat = 'NONE'

        # Batting saturation label
        p_role_here = player.get('role','')
        is_p_batter_ctx = p_role_here in ['Batter','WK-Batter'] or 'Batter' in p_role_here
        if is_p_batter_ctx:
            if sa['total_batting_depth'] >= 9:   bat_sat = 'BAT_SATURATED'
            elif sa['total_batting_depth'] >= 8: bat_sat = 'BAT_ADEQUATE'
            elif sa['total_batting_depth'] >= 7: bat_sat = 'BAT_SUFFICIENT'
            else:                                 bat_sat = 'NONE'
        else:
            bat_sat = 'N/A'

        teams_context.append({
            "team": team,
            "budget_lakhs": sa['budget'],
            "budget_per_remaining_slot": round(sa['budget_per_slot']),
            "remaining_spots": sa['remaining_spots'],
            "overseas_spots_left": sa['remaining_os_spots'],
            "squad_total": sa['total'],
            "squad_composition": {
                "WK": sa['wk'],
                "Batters": sa['batters'],
                "All_Rounders": sa['all_rounders'],
                "Bowlers": sa['bowlers'],
                "Spinners": sa['spin_bowlers'],
                "Pacers": sa['pace_bowlers'],
                "Overseas": sa['overseas'],
                "BatDepth": sa['total_batting_depth'],
            },
            "gaps_needed": critical_gaps_str,
            "bidding_style": strat['bidding_style'],
            "xi_fit_score": xi_score,
            "bowling_saturation": bowl_sat,
            "batting_saturation": bat_sat,
            "home_pitch_type": pitch['type'],
            "home_ground": pitch['ground'],
            "spin_affinity": pitch['spin_pref'],
            "pace_affinity": pitch['pace_pref'],
        })
    
    # If all teams filtered out
    if not teams_context:
        result = dict(hard_zeros)
        for t in game_state['teams']:
            if not is_human_team(game_state, t) and t not in result:
                result[t] = 0
        return result

    # ── Build the Master Prompt ──
    ipl_matches = player['stats'].get('ipl_matches') or 0
    age = int(player.get('age', 25)) if player.get('age') else 25
    
    # Determine brand value category
    if ipl_matches >= 150:
        brand_status = "🌟 MEGA STAR (150+ matches) - HIGH BRAND VALUE - Teams will overpay for marquee names"
    elif ipl_matches >= 100:
        brand_status = "⭐ ESTABLISHED STAR (100+ matches) - STRONG BRAND VALUE"
    elif ipl_matches >= 70:
        brand_status = "✨ POPULAR PLAYER (70+ matches) - GOOD BRAND VALUE"
    elif ipl_matches >= 50:
        brand_status = "Known Face (50+ matches) - Moderate brand value"
    else:
        brand_status = "Emerging/Uncapped - Limited brand value"
    
    # Captain material check
    captain_material = ""
    if 25 <= age <= 34 and ipl_matches >= 80 and player['is_capped']:
        captain_material = "💼 CAPTAIN MATERIAL - Experienced leader in prime age - Commands 25-40% PREMIUM for captain-needing teams"
    elif 25 <= age <= 34 and ipl_matches >= 100:
        captain_material = "💼 LEADERSHIP POTENTIAL - Veteran with experience - moderate captain premium"

    # Indian Raw Talent indicator
    indian_talent_bonus = ""
    if not player['is_overseas']:
        if not player['is_capped'] and ipl_matches >= 5 and (not player.get('age') or age <= 25):
            indian_talent_bonus = "🌱 INDIAN RAW TALENT BONUS - Young uncapped Indian with IPL exposure. Future star potential. Add 20-40% over base for talent-hungry teams (GT, RR, MI)."
        elif not player['is_capped'] and age <= 22:
            indian_talent_bonus = "🌱 FUTURE STAR - Very young Indian domestic talent. Long career ahead. BBL/U19 calibre. Teams developing pipeline pay premium."
        elif player['is_capped'] and age <= 27 and ipl_matches <= 50:
            indian_talent_bonus = "⭐ YOUNG CAPPED INDIAN - Rare: experienced international but early career. High ceiling. Add 15-25% youth premium."

    # All-Rounder / WK-Batter special bonus
    role_bonus = ""
    if 'All-Rounder' in player.get('role',''):
        if ipl_matches >= 60 and player['is_capped']:
            role_bonus = "🎯 PROVEN ALL-ROUNDER BONUS - Fills 2 XI slots (batting + bowling). MANDATORY for all teams. Add 30-50% dual-role premium. NEVER undervalue a genuine proven AR."
        else:
            role_bonus = "🎯 ALL-ROUNDER VALUE - Versatile player filling dual role. Add 15-25% versatility premium over equivalent specialist."
    elif 'WK' in player.get('role',''):
        if ipl_matches >= 50 and player['is_capped']:
            role_bonus = "🧤 ELITE WK-BATTER BONUS - Only 2 WK slots per 25-man squad. Extreme scarcity. EVERY team needs minimum 2 WKs. Add 30-60% WK premium. Teams missing WK should bid VERY aggressively."
        else:
            role_bonus = "🧤 WK-BATTER SCARCITY - Limited WK-Batter slots. Add 20-30% WK premium."

    # Demand indicator (how many teams critically need this player's role)
    teams_needing_role = sum(
        1 for ctx in teams_context
        if player.get('role','') in ctx.get('gaps_needed','')
    )
    if teams_needing_role >= 5:
        demand_indicator = f"🔥 EXTREME DEMAND - {teams_needing_role} teams critically need this role → Expect BIDDING WAR, prices will explode 2-3× market value"
    elif teams_needing_role >= 3:
        demand_indicator = f"⚡ HIGH DEMAND - {teams_needing_role} teams need this role urgently → Strong competition expected"
    elif teams_needing_role >= 1:
        demand_indicator = f"📈 MODERATE DEMAND - {teams_needing_role} team(s) have critical gap → Some competition"
    else:
        demand_indicator = "📉 LOW DEMAND - No team has a critical gap for this role → Risk of going near base price"
    
    # Determine auction set status
    set_no = player.get('set_no', 99)
    set_name = player.get('set', 'Unknown')
    if set_no == 1:
        set_status = "🌟 SET 1 - MEGA MARQUEE - Early auction, ALL teams have FULL BUDGETS, expect INTENSE BIDDING WARS for star players"
    elif set_no == 2:
        set_status = "⭐ SET 2 - MARQUEE - Early auction, teams still have HIGH budgets, expect AGGRESSIVE bidding"
    elif set_no == 3:
        set_status = "✨ SET 3 - Featured players, teams starting to be selective"
    elif set_no <= 5:
        set_status = f"Set {set_no} - Mid-auction, budget pressure building"
    else:
        set_status = f"Set {set_no} - Late auction, teams completing squads"
    
    prompt = f"""You are the world's most experienced IPL auction analyst simulating the IPL 2025 Mega Auction.

═══════════════════════════════════════════════════════
PLAYER ON THE BLOCK:
  Name         : {player['name']}
  Role         : {player['role']}
  Country      : {player['country']} ({'OVERSEAS' if player['is_overseas'] else 'INDIAN'})
  Age          : {age} years
  Base Price   : ₹{player['base_price']} Lakhs
  IPL Matches  : {ipl_matches}
  Status       : {'Capped International' if player['is_capped'] else 'Uncapped/State/Domestic'}
  Brand Value  : {brand_status}
  {captain_material if captain_material else ''}
  {role_bonus if role_bonus else ''}
  {indian_talent_bonus if indian_talent_bonus else ''}
  {demand_indicator}
  Batting Hand : {player.get('bat_style','Unknown')}
  Bowl Type    : {player.get('bowl_style','N/A')}
  Last IPL Team: {player['stats'].get('last_team','None') or 'None'}
  Auction Set  : {set_status}
  Market Value : ₹{market_value} Lakhs (includes marquee premium for early sets)
═══════════════════════════════════════════════════════

BIDDING TEAMS + THEIR REAL SITUATION:
{json.dumps(teams_context, indent=2)}

═══════════════════════════════════════════════════════
AUCTION RULES (NON-NEGOTIABLE):
1. Max valuation CANNOT exceed team's budget_lakhs
2. Teams with overseas_spots_left = 0 cannot bid for overseas player (already handled - not in list)
3. Teams with remaining_spots = 0 cannot bid (already handled - not in list)
4. A team with role_avoided = true should have valuation = 0 or near base price only
5. Teams with budget_pressure = "critical" cannot exceed budget_per_remaining_slot × 2

-check for the given player, which teams are likely to bid and at what price, based on their current squad composition, budget, and the player's fit for their needs.
-check the real 2025 ip auction prices for similar players to set realistic valuation benchmarks.
- teams like DC and  SRH spil the party of other teams by raising the prices to unrealistic levels for players that are not even a great fit for them, just to make it harder for others to buy them. This should be reflected in their valuations.
- teams like RR and MI are extreme budget savers and will only bid if the player is a perfect fit and within a very low price range.
- teams like PBKS and RCB are aggressive spenders and will bid for players who are a good fit even if it means stretching their budget, especially in the early sets when they have more money to spend.
- teams like CSK and LSG are more balanced and will bid for players who fit their needs but won't overpay for marquee players if they don't fit their squad composition.
- teams like GT and KKR are disciplined spenders and will focus on value picks that fit
- MI and KRR will go any for their ex players if they want and spend high on them to retain them or get them back if they are in the auction pool. This should be reflected in their valuations for such players.
REALISTIC BIDDING FRAMEWORK (TRULY DYNAMIC):
- ALL teams adjust their max bid based on CURRENT budget AND slot situation (not fixed personalities)
- Teams adapt their aggression throughout the auction based on multiple real-time factors
- Budget reality creates natural power shifts as auction progresses
- Team personality is just the BASE - actual aggression changes with budget and squad status
- **CRITICAL**: Teams with < 18 players MUST bid aggressively to complete minimum squad

DYNAMIC AGGRESSIVE FACTOR CALCULATION:
aggressive_factor = base_personality × budget_multiplier × slot_multiplier × budget_reality_cap

Base Personality (1.0-1.8):
- ultra_aggressive_big_spender (PBKS): 1.8 base
- emotional_fan_driven (RCB): 1.6 base
- aggressive_rebuild (DC): 1.5 base
- conservative_experienced (CSK): 1.3 base
- analytics_balanced (LSG): 1.3 base
- moneyball_disciplined (GT): 1.2 base
- budget_champion (KKR): 1.2 base
- budget_snipers (MI): 1.1 base
- extreme_budget_save (RR): 1.0 base

Budget Multiplier (based on % budget spent):
- < 30% spent (early auction): 1.4× (aggressive with full purse)
- 30-50% spent: 1.2× (still comfortable)
- 50-70% spent: 1.0× (normal)
- 70-85% spent: 0.7× (getting conservative)
- > 85% spent (running low): 0.4× (very conservative)

Slot Fill Multiplier (based on squad size):
- < 10 players (< 40% full): 1.3× (need many players)
- 10-15 players (40-60%): 1.1× (still building)
- 15-19 players (60-75%): 1.0× (normal)
- 19-22 players (75-88%): 0.8× (selective)
- 23+ players (> 88%): 0.5× (very selective)

Budget Reality Cap (based on budget per slot):
- < 40L per slot: 0.6× (must be very conservative)
- 40-80L per slot: 0.8× (limited flexibility)
- 80-150L per slot: 1.0× (normal)
- > 150L per slot: 1.2× (can afford aggression)

EXAMPLES:
- PBKS early (1.8 × 1.4 × 1.3 × 1.2) = 3.9× → capped at 2.5×
- PBKS late with low budget (1.8 × 0.4 × 0.5 × 0.6) = 0.22× → use 0.5× minimum
- RR early with budget (1.0 × 1.4 × 1.3 × 1.2) = 2.2× → aggressive despite conservative style
- RR late (1.0 × 0.7 × 0.8 × 0.8) = 0.45× → very conservative

MAX_BID = min(budget_lakhs, budget_per_slot × dynamic_aggressive_factor)

SQUAD COMPLETION URGENCY MULTIPLIER:
- If team has < 18 players: Apply urgency multiplier (1.5× to 3.0×) to MAX_BID
- Teams MUST complete minimum 18 players to have viable squad
- Reserve only 25L per remaining slot (late-auction base prices are 20-30L, NOT 100L)
- This overrides conservative bidding styles when squad completion is at risk

🚨 SQUAD DESPERATION OVERRIDE (ABSOLUTE RULE):
- Team with < 15 players: MUST bid on every eligible player at MINIMUM base_price
  Their effective max per player = budget_lakhs / remaining_spots × 1.5 (spend more on good fits)
  DO NOT set these teams to 0 unless they are truly ineligible (overseas full, role saturated etc)
- Team with < 12 players: bid_floor = budget_lakhs / remaining_spots (at minimum spend average share)
- Example: PBKS with 6 players, 19 slots empty, ₹1226L → avg ₹64L/player. Bid ₹50-150L on most players
- Example: DC with 10 players, 15 slots empty, ₹701L → avg ₹47L/player. Bid ₹30-100L on players

VALUATION WITHIN MAX BID:
- CRITICAL urgency (combined > 3.0 OR squad < 18): Bid 70-95% of MAX_BID
- VERY HIGH urgency (combined > 2.0): Bid 60-80% of MAX_BID
- HIGH urgency (combined 1.5-2.0): Bid 50-70% of MAX_BID
- MEDIUM urgency (combined 0.8-1.5): Bid 35-55% of MAX_BID
- LOW urgency (combined 0.4-0.8): Bid 20-40% of MAX_BID
- VERY LOW urgency (combined < 0.4): Pass or minimal bid

Combined urgency = xi_fit_score × position_urgency_multiplier
Position urgency multipliers:
- WK and team has < 2 WK: 2.5×
- Batter and team has < 5 batters: 2.0×
- Bowler and team has < 5 bowlers: 2.0×
- All-Rounder and team has < 2 AR: 1.8×
- Otherwise: 1.0×

CRITICAL SAFETY RULES:
- Never bid if it leaves < 25L per remaining slot to reach min 18 players
- If team has < 18 players: MUST bid to complete squad (override conservative style)
- Never bid if it leaves < 40L per remaining slot for teams with 18+ players
- If budget_pressure = "critical" AND squad >= 18: Reduce MAX_BID by 40%
- If bowling_saturation = "SPIN_SATURATED" or "PACE_SATURATED": Team should NOT bid (set 0)
- If bowling_saturation = "SPIN_ADEQUATE" or "PACE_ADEQUATE": Reduce valuation by 60%
- Create variety: Some stars unsold, some mid-tier overpaid, realistic competition

SQUAD SATURATION INTELLIGENCE (CRITICAL):
A. BOWLING SATURATION:
   - Each team shows bowling_saturation status for this player
   - SPIN_SATURATED (4+ spinners): Team should set valuation = 0 (already have enough spinners)
   - PACE_SATURATED (6+ pacers): Team should set valuation = 0 (already have enough pacers)
   - SPIN_ADEQUATE (3 spinners): Reduce spinner valuation by 50-70% (not urgent need)
   - PACE_ADEQUATE (5 pacers): Reduce pacer valuation by 50-70% (not urgent need)
   - Example: If CSK has 4 spinners and player is spinner, CSK should NOT bid at all

B. BATTING SATURATION (PLAYING XI COMPLETE):
   - Each team shows batting_saturation status AND "BatDepth" count in squad_summary
   - BatDepth = Total batting resources (pure batters + batting all-rounders)
   - Playing XI needs ~7 batters (WK + batters + ARs), so 8-9 means XI complete
   
   - BAT_SATURATED (9+ batters): Playing XI's batting COMPLETE - only bid for exceptional backup
     * Reduce batter/WK valuation by 80% (₹500L batter → ₹100L backup bid)
     * Teams with 9+ batters are NOW FOCUSING ON BOWLERS, not more batters
     * Example: PBKS with 9 batters should bid ₹0-200L for batters, normal for bowlers
   
   - BAT_ADEQUATE (8 batters): Nearly complete batting lineup - very selective
     * Reduce batter/WK valuation by 60% (only bid for star batters)
     * Example: CSK with 8 batters should skip average batters, only bid for exceptional names
   
   - BAT_SUFFICIENT (7 batters): Adequate batting depth - quality over quantity
     * Reduce batter/WK valuation by 40% (selective bidding)
     * Focus on quality additions, not filling spots
   
   - NONE (< 7 batters): Still building batting lineup - bid normally
     * Teams with < 7 batters actively need batting depth

SQUAD BALANCE INTELLIGENCE:
- xi_fit_score > 2.0 = Player directly fills a CRITICAL GAP in playing XI - bid aggressively
- xi_fit_score 1.0-2.0 = Player fills an important squad role - bid competitively
- xi_fit_score 0.5-1.0 = Useful depth player - bid conservatively
- xi_fit_score < 0.5 = Not really needed - consider 0 or base price only

BRAND VALUE & MARQUEE PLAYER INTELLIGENCE (USE YOUR EXPERTISE):
You are an expert - analyze player's attributes and decide appropriate brand premium:

🌟 MEGA STAR INDICATORS (150+ IPL matches):
- Household names that fill stadiums and drive viewership
- Teams will pay 30-50% EXTRA beyond technical value for brand power
- Examples: Rohit Sharma, Virat Kohli, MS Dhoni type players
- Fan following = jersey sales = sponsor value = worth the premium

⭐ ESTABLISHED STAR (100-149 IPL matches):
- Well-known faces with proven track record
- Apply 20-35% brand premium for established stars
- Reliable performers that fans recognize

✨ POPULAR PLAYER (70-99 IPL matches):
- Known in IPL circles, growing brand
- Apply 10-20% brand premium for popularity

💼 CAPTAIN MATERIAL BONUS (CRITICAL FOR TEAMS):
Analyze if player has leadership qualities:
- Age 25-34 (prime leadership age) + 80+ IPL matches + Capped international = potential captain
- Teams DESPERATE for leaders may pay 15-30% EXTRA for captaincy material
- Particularly valuable for teams without established captain
- Young teams (DC, GT, LSG, RCB) especially value leadership

🎯 MARQUEE ALL-ROUNDER / WK PREMIUM:
- 100+ matches + Capped + (All-Rounder OR WK) = MARQUEE player
- These are auction headliners - teams battle for them
- Can command 40-60% premium beyond base value
- Scarcity value: Only 2 WK per team, all-rounders fill multiple roles

🌟 AUCTION SET STRATEGY (CRITICAL FOR REALISTIC BIDDING):
**SET 1 - MEGA MARQUEE** (Early auction, full budgets):
- ALL teams have FULL budgets and are AGGRESSIVE for star players
- These are the headliner players everyone wants - expect INTENSE BIDDING WARS
- Even conservative teams (RR, MI, KKR) bid HIGH in Set 1 for marquee stars
- Teams will spend 20-30% of their budget on Set 1/Set 2 marquee players
- If Set 1 player: Increase valuation by 30-50% beyond technical value (already included in market value)
- Example: Mitchell Starc (Set 1, 100+ matches) - Market ₹1200L → Teams bid ₹1600-2400L

**SET 2 - MARQUEE** (Early auction, high budgets):
- Teams still have 70-90% budgets remaining, expect AGGRESSIVE bidding
- These are featured players that fill critical roles
- Teams compete strongly for Set 2 stars
- Example: Arshdeep Singh (Set 2) - Market ₹600L → Teams bid ₹900-1500L

**SET 3-5** (Mid-auction, selective bidding):
- Teams spent 30-50% of budgets, now becoming selective
- Quality players still get competitive bids
- Teams focus on filling specific gaps

**SET 6+** (Late auction, budget pressure):
- Teams completing minimum 18-squad with cheap backups
- Expect base price or slightly above for most players
- Only exceptional players get bidding wars

� POST-MARQUEE PRICE DISCIPLINE (SETS 3+) — ABSOLUTE HARD RULE:
After marquee sets (1-2), teams have already spent big. Remaining sets have REGULAR/DEPTH players.
STRICT PRICE CONTROL — NO EXCEPTIONS:
- TYPICAL range : ₹500–1000L (5–10 crore) for most players in sets 3+
- ABOVE AVERAGE : ₹1000–1500L (10–15 crore) ONLY for truly exceptional role fits
- ABSOLUTE MAXIMUM: ₹1500L (15 crore) — DO NOT OUTPUT ANY VALUE ABOVE THIS for sets 3+
- Teams that already spent heavily on marquee players MUST be even more conservative
- Budget left after marquee must cover ALL remaining sets, not blow on one player
- NEVER generate bidding-war prices for non-marquee depth players
Example: A decent Indian pacer in Set 4 → ₹300–700L, NOT ₹1600L
Example: If PBKS spent ₹2700L on Rishabh Pant, they bid ₹400–900L on later players

�📊 REAL IPL 2025 MEGA AUCTION RESULTS (November 2024) — MANDATORY CALIBRATION:
These are ACTUAL prices. Your valuations MUST reflect this reality:

🏆 MARQUEE WK / CAPTAIN TIER (₹1200L–₹2700L):
- Rishabh Pant (WK, 100+ IPL, Captain, Indian): ₹2700L → LSG — 4× base, bid wars
- Shreyas Iyer (Batter, 100+ IPL, Captain, Indian): ₹2675L → PBKS — captain premium exploded price
- KL Rahul (WK+Captain, 100+ IPL, Indian): ₹1400L → DC
- Ishan Kishan (WK, 100+ IPL, Indian): ₹1125L → PBKS
- Phil Salt (WK-Batter, Overseas, 80+ IPL): ₹1150L → KKR
- Jos Buttler (WK-Batter, Overseas, 100+ IPL): ₹1575L → GT

💪 ALL-ROUNDER TIER (₹600L–₹2000L):
- Axar Patel (AR/Spinner, 80+ IPL, Indian): ₹1625L → DC — dual role premium
- Mitchell Starc (Pace AR, 30+ IPL, Overseas): ₹1125L → KKR — overseas spearhead
- Washington Sundar (AR, 50+ IPL, Indian): ₹525L → SRH
- Krunal Pandya (AR, 100+ IPL, Indian): ₹550L → RCB

🎳 BOWLER TIER:
- Arshdeep Singh (Pacer, 60+ IPL, Indian capped): ₹1800L → PBKS — premier Indian pacer
- Yuzvendra Chahal (Leg-spin, 150+ IPL, Indian): ₹1800L → PBKS — supreme spinner brand
- Mohammed Shami (Pacer, 50+ IPL, Indian capped): ₹975L → GT
- Avesh Khan (Pacer, 60+ IPL, Indian capped): ₹240L — ordinary Indian pacer, low demand
- Harshit Rana (Pacer, 20+ IPL, Young Indian): ₹400L retained (KKR valued young pace)

🏏 BATTER TIER:
- Tilak Varma (Batter, 40+ IPL, Uncapped Indian, young): ₹1400L → MI — raw talent premium
- Mohammad Siraj (Pacer, 60+ IPL, Indian capped): ₹1225L → RCB
- Mayank Agarwal (Batter, 100+ IPL, Indian capped): ₹620L — experience but no WK/captain angle
- Rahul Tripathi (Batter, 80+ IPL, Indian capped, no WK/AR/captain): ₹200L — ordinary batter
- Manish Pandey (Batter, 100+ IPL, Indian capped): ₹200L — experience alone = no premium
- Devdutt Padikkal (Batter, 40+ IPL, Indian): ₹150L — uncapped batter near base
- Uncapped domestic specialist:  ₹30–75L (base or near)

🌱 INDIAN RAW TALENT (Young Uncapped Indians who impressed):
- Tilak Varma: ₹1400L — young talent > experienced ordinary player
- Riyan Parag (retained ₹1400L) — youngster with ceiling valued more than veterans
- Ayush Badoni, Nitish Reddy, Harshit Rana: ₹400-600L range for India-capped youngsters
- Unknown domestic find: ₹30-100L (base price discovery)

KEY INSIGHT FROM REAL AUCTION: Marquee Indians in high demand went 2×-4× their market value.
NON-MARQUEE ordinary capped Indians (batters/bowlers without WK/AR/captain angle) often sold near 100-300L.
Massive variance: stars go 2800L; solid journeymen go 150-300L. Do NOT overprice average players.

SMART VALUATION EXAMPLES (with REAL 2025 AUCTION outcomes):
- Rishabh Pant (WK, 100+ matches, Captain material): Real sold ₹2700L — teams bid ₹2200-2700L
- Shreyas Iyer (Batter, captain, 100+ matches): Real sold ₹2675L — captain-hungry teams go crazy
- Arshdeep Singh (Premier pacer, 60+ matches, Set 1): Real sold ₹1800L — top Indian pacers command this
- Axar Patel (All-Rounder, 80+ matches, Set 1): Real sold ₹1625L — WK/AR dual value earns premium
- KL Rahul (WK+captain, 100+ matches): Real sold ₹1400L — even at reduced demand, WK+captain = big money
- Rahul Tripathi (Batter only, 80+ matches, NOT WK/AR/captain): Real sold ₹200L — good player but no unique value driver
- Manish Pandey (Batter, 100+ matches): Real sold ₹200L — experience alone doesn’t command premium now
- Uncapped domestic youngster (5-20 matches): ₹30-100L base-price range

🇮🇳 MANDATORY MINIMUMS — ONLY FOR TRULY MARQUEE INDIAN PLAYERS:
These apply ONLY if the player has genuine marquee indicators, NOT ordinary batters:

✅ GENUINELY MARQUEE (apply minimum):
- Indian WK-Batter + 80+ matches + capped = MINIMUM ₹1200L (extreme scarcity, only 2 WK per team)
- Indian All-Rounder + 80+ matches + capped = MINIMUM ₹1100L (WK/AR dual utility)
- Captain-material Indian (age 25-35, 100+ matches, WK or top-order, capped) = MINIMUM ₹2000L for captain-hungry teams (DC/KKR/LSG/RCB)
- Premier Indian pacer with 30+ T20Is or 120+ IPL wickets = MINIMUM ₹1200L

❌ NOT MARQUEE (do NOT apply minimum — bid only if squad need exists):
- Pure batters with 80+ IPL matches but no WK/captain/AR angle = ₹150-500L range (Tripathi, Pandey tier)
- Spinners who aren’t Chahal/Ashwin tier (no marquee name) = ₹200-600L
- Middle-order domestic specialists = ₹75-300L regardless of match count

Pant/Iyer/KL Rahul tier = ₹2000-2800L — genuine headliners, bid wars guaranteed
Teams needing captains should pay 30-50% captain premium ONLY for actual leader candidates

USE YOUR JUDGMENT: Not all stars get premiums - consider team's budget, urgency, saturation!

🎲 VARIANCE & REALISM (CRITICAL — READ THIS):
Real auctions are UNPREDICTABLE. Do NOT make all players end up at the same price range:
- Some marquee players spark WARS (2 teams keep bidding, price explodes 2×-3× market value)
- Some quality players get OVERLOOKED (only 1 team interested → goes near base price)
- A team can go CRAZY for a player they desperately need (3× their normal ceiling)
- Another team might DROP OUT early even for a star (budget/saturation reasons)
- Introduce spread: In any given auction, 20% of players go cheap, 60% go market rate, 20% go expensive
- DO NOT cluster everyone at 1300-1500L — that's unrealistic!
- Some teams should bid 0 for players they don't need, others should far overbid for urgent needs
- Allow randomness: even similar teams can value the same player very differently (±30 variation is fine)
- Create exciting bidding wars for 2-3 players per set; let others pass cheaply

- Most Important tip : If teasm goes very high for one marquee player potential cadidate of captaincy exm: PBJS pant 25 crore then pbks will not go much hihg for other cap[taincy plaeyr like shreyas (will got only till 10-12  crore) okay so tema can spedn purse for other sets as welll like evenly ...not spending all orf its in earleir marquee sets
POSITION-BASED URGENCY (SQUAD MINIMUMS — USE xi_fit_score FROM EACH TEAM'S DATA):
- Each team in BIDDING TEAMS has an "xi_fit_score" field — use it!
  * xi_fit_score > 2.0 = CRITICAL gap filled → bid aggressively (60-90% of MAX_BID)
  * xi_fit_score 1.0-2.0 = important gap → bid competitively (40-70% of MAX_BID)
  * xi_fit_score 0.5-1.0 = useful depth → bid conservatively (20-40% of MAX_BID)
  * xi_fit_score < 0.5 = not needed → 0 or base price only
- critical_gaps contains "WK-Batter" OR xi_fit_score > 2.0 for WK = 2.5× urgency
- critical_gaps contains "All-Rounder" OR team arhas < 3 ARs = 1.8× urgency
- xi_fit_score × position_urgency = combined urgency (drives bid %)
- Teams MUST complete minimum 18 players — factor in remaining_spots and budget
- NEVER spend so much that team can't fill remaining_spots with 50L each

🏟️ HOME PITCH & STADIUM CONDITIONS (CRITICAL — EACH TEAM HAS home_pitch_type):
- Each team has home_pitch_type, spin_affinity (0-1), pace_affinity (0-1) in their data
- CSK: Chepauk SPIN PARADISE (spin_pref=0.9) → pay 30-40% extra for quality spinners
- RR: Jaipur BIG GROUND SPIN (spin_pref=0.85) → premium for spinners
- KKR: Eden PACE/SWING HEAVEN (pace_pref=0.85) → pay 20-35% extra for left-arm pacers
- SRH: Hyderabad HIGH-SCORING FLAT (pace_pref=0.80) → pay for pace + explosive batters
- MI: Wankhede DUAL NATURE (spin+pace) → balance needed, no extreme on either
- GT: Ahmedabad BIG GROUND (pace_pref=0.70) → pay for pace variety
- PBKS: Mohali BATTING HEAVEN (spin_pref=0.40) → barely value spinners, love pace+batters
- DC: Delhi SPIN-FRIENDLY (spin_pref=0.75) → value spinners moderately
- LSG: Lucknow UNPREDICTABLE → balanced team, value versatility
- RCB: Chinnaswamy BATTING PARADISE → value explosive batters + death bowlers

IF player is spinner AND team's spin_affinity > 0.7 AND bowling_saturation = 'NONE': Add 25-40% pitch bonus
IF player is pacer AND team's pace_affinity > 0.75 AND bowling_saturation = 'NONE': Add 20-35% pitch bonus
IF bowling_saturation = 'SPIN_SATURATED' or 'PACE_SATURATED': Team bids 0 (set in their data)

PITCH COMPATIBILITY BONUS:
- Team home_pitch is spin_dominant and player is quality spinner = +20-40% valuation bonus
- Team home_pitch is pace_dominant and player is pace bowler = +20-40% valuation bonus

OUTPUT FORMAT:
Return ONLY a raw valid JSON object. Zero markdown, zero explanation, zero extra text.
Keys = team abbreviations. Values = max bid in Lakhs (integer).
Example: {{"CSK": 850, "DC": 1400, "GT": 0, "KKR": 300}}

IMPORTANT: Only include teams present in BIDDING TEAMS list above."""

    # ── Simple fallback defaults (used if LLM fails) ──
    # Uses market_value × personality × budget availability × random variance
    default_result = dict(hard_zeros)
    bp = player['base_price']
    p_set_no = player.get('set_no', 99)

    AI_PERSONALITY_PROFILES = {
        'ultra_aggressive_big_spender': {'mult': 1.28, 'marquee': 1.25, 'war_stretch': 0.12, 'withdraw_prob': 0.08, 'max_share': 0.42, 'pace': 0.10, 'early_save': 1.05},
        'ultra_aggressive_unbalanced':  {'mult': 1.24, 'marquee': 1.22, 'war_stretch': 0.12, 'withdraw_prob': 0.10, 'max_share': 0.40, 'pace': 0.09, 'early_save': 1.04},
        'marquee_unbalanced':           {'mult': 1.18, 'marquee': 1.28, 'war_stretch': 0.10, 'withdraw_prob': 0.12, 'max_share': 0.38, 'pace': 0.06, 'early_save': 1.02},
        'aggressive_rebuild':           {'mult': 1.16, 'marquee': 1.15, 'war_stretch': 0.09, 'withdraw_prob': 0.15, 'max_share': 0.35, 'pace': 0.06, 'early_save': 1.00},
        'ex_player_loyalty':            {'mult': 1.08, 'marquee': 1.10, 'war_stretch': 0.08, 'withdraw_prob': 0.18, 'max_share': 0.34, 'pace': 0.02, 'early_save': 0.96},
        'balanced_aggressive':          {'mult': 1.06, 'marquee': 1.08, 'war_stretch': 0.06, 'withdraw_prob': 0.22, 'max_share': 0.32, 'pace': 0.02, 'early_save': 0.98},
        'conservative_experienced':     {'mult': 0.98, 'marquee': 0.96, 'war_stretch': 0.03, 'withdraw_prob': 0.32, 'max_share': 0.28, 'pace': -0.04, 'early_save': 0.92},
        'balanced_budget_friendly':     {'mult': 0.97, 'marquee': 0.95, 'war_stretch': 0.04, 'withdraw_prob': 0.28, 'max_share': 0.28, 'pace': 0.00, 'early_save': 0.93},
        'budget_snipers':               {'mult': 0.88, 'marquee': 0.86, 'war_stretch': 0.05, 'withdraw_prob': 0.35, 'max_share': 0.24, 'pace': -0.09, 'early_save': 0.86},
        'extreme_budget_save':          {'mult': 0.84, 'marquee': 0.82, 'war_stretch': 0.02, 'withdraw_prob': 0.38, 'max_share': 0.22, 'pace': -0.08, 'early_save': 0.84},
    }

    # Pool scarcity: check how many quality players of same role remain in pool
    rem_pool = list(game_state.get('players_pool', [])) + list(game_state.get('additional_set', []))
    p_role = player.get('role', '')
    same_role_quality = sum(
        1 for rp in rem_pool
        if rp.get('role') == p_role and (rp.get('is_capped') or rp.get('base_price', 0) >= 100)
    )
    scarcity_mult = 1.18 if same_role_quality <= 4 else (1.08 if same_role_quality <= 10 else 1.0)
    p_bowl = (player.get('bowl_style') or '').lower()
    p_bat = (player.get('bat_style') or '').lower()
    p_prev = (player.get('stats', {}).get('prev_teams') or '').upper()
    p_last = (player.get('stats', {}).get('last_team') or '').upper()
    p_matches = player.get('stats', {}).get('ipl_matches', 0) or 0
    try:
        p_age = int(player.get('age')) if player.get('age') else 26
    except (TypeError, ValueError):
        p_age = 26

    val_meta = {}

    def _compute_team_fallback_val(team, t_data, sa):
        strat = TEAM_STRATEGIES[team]
        budget = t_data['budget']
        remaining_slots = squad_limits()[1] - sa['total']
        style = strat['bidding_style']
        prof = AI_PERSONALITY_PROFILES.get(style, AI_PERSONALITY_PROFILES['balanced_budget_friendly'])

        if remaining_slots <= 0 or budget < bp:
            val_meta[team] = {"val": 0, "safe": 0, "need": 0.0, "style": style, "reason": "No slots or below base price"}
            return 0
        if is_player_overseas_for(game_state, team, player) and sa['overseas'] >= squad_limits()[2]:
            val_meta[team] = {"val": 0, "safe": 0, "need": 0.0, "style": style, "reason": "Overseas limit (8) reached"}
            return 0

        initial_budget = INITIAL_BUDGETS.get(team, 6000)
        budget_pct_remaining = budget / max(initial_budget, 1)
        if budget_pct_remaining > 0.7:
            budget_mult = 1.15
        elif budget_pct_remaining > 0.5:
            budget_mult = 1.05
        elif budget_pct_remaining > 0.3:
            budget_mult = 0.90
        else:
            budget_mult = 0.62

        # Whole-auction purse pacing: slow down if already spent heavily with many slots left
        slots_to_18 = max(0, squad_limits()[0] - sa['total'])
        if slots_to_18 > 4 and budget_pct_remaining < 0.42:
            budget_mult *= 0.85

        xi_score = player_fits_xi_need(player, sa, team)
        need_mult = 1.24 if xi_score >= 2.0 else (1.10 if xi_score >= 1.2 else (0.95 if xi_score >= 0.6 else 0.78))

        # Franchise-specific strategic & role affinity
        affinity_mult = 1.0
        reason_parts = []
        if xi_score >= 1.8:
            reason_parts.append(f"Urgent XI gap ({xi_score:.1f})")
        elif xi_score >= 1.0:
            reason_parts.append(f"Good XI fit ({xi_score:.1f})")
        else:
            reason_parts.append(f"Depth/low need ({xi_score:.1f})")

        is_ex_player = (team in p_prev) or (team == p_last)
        if is_ex_player and style in ('ex_player_loyalty', 'budget_snipers'):
            affinity_mult *= 1.25
            reason_parts.append("Ex-player loyalty")
        if team == 'GT' and ('fast' in p_bowl or 'medium' in p_bowl) and sa['pace_bowlers'] < 5:
            affinity_mult *= 1.20
            reason_parts.append("GT pace priority")
        elif team == 'PBKS' and p_set_no <= 2 and p_role in ('WK-Batter', 'Batter', 'All-Rounder'):
            affinity_mult *= prof['marquee']
            reason_parts.append("PBKS marquee hunt")
        elif team == 'SRH' and (p_role in ('Batter', 'WK-Batter') or 'fast' in p_bowl):
            affinity_mult *= 1.16
            reason_parts.append("SRH firepower")
        elif team == 'RR' and (p_age <= 24 or 'spin' in p_bowl):
            affinity_mult *= 1.18
            reason_parts.append("RR youth/spin moneyball")
        elif team == 'CSK' and p_matches >= 60 and (p_role in ('All-Rounder', 'WK-Batter') or 'spin' in p_bowl):
            affinity_mult *= 1.15
            reason_parts.append("CSK experienced core")
        elif team == 'DC' and (p_age <= 26 or (p_matches >= 80 and player.get('is_capped'))):
            affinity_mult *= 1.14
            reason_parts.append("DC rebuild/captain target")
        elif team == 'LSG' and (p_set_no <= 2 or p_matches >= 100):
            affinity_mult *= prof['marquee']
            reason_parts.append("LSG marquee focus")
        elif team == 'RCB' and (p_role == 'All-Rounder' or 'fast' in p_bowl or 'lhb' in p_bat):
            affinity_mult *= 1.14
            reason_parts.append("RCB Chinnaswamy fit")

        # Capped vs Uncapped balance & early-set pacing
        squad_list = t_data.get('squad', [])
        capped_cnt = sum(1 for sp in squad_list if sp.get('is_capped'))
        uncapped_cnt = len(squad_list) - capped_cnt
        cap_mult = prof['early_save'] if (p_set_no <= 2 and xi_score < 1.5) else 1.0
        if not player.get('is_capped') and uncapped_cnt < 4 and sa['total'] >= 8:
            cap_mult *= 1.12
        if sa['total'] >= 20 and xi_score < 1.2:
            cap_mult *= 0.70  # Nearly full squad: avoid unnecessary bidding

        completion_mult = 1.15 if slots_to_18 > 5 else (1.05 if slots_to_18 > 0 else 0.92)
        val = int(market_value * prof['mult'] * budget_mult * completion_mult * need_mult * affinity_mult * scarcity_mult * cap_mult)
        variance = random.uniform(0.88, 1.12) if p_set_no <= 2 else random.uniform(0.90, 1.10)
        val = int(val * variance)

        _reserve_mult = 30
        safety_reserve = slots_to_18 * _reserve_mult
        if budget - safety_reserve < bp:
            val_meta[team] = {"val": 0, "safe": 0, "need": xi_score, "style": style, "reason": "Protected 18-slot reserve"}
            return 0
        safe_max = budget - safety_reserve
        if remaining_slots > 1:
            safe_max = min(safe_max, budget - (remaining_slots - 1) * _reserve_mult)
        set_cap = (2800 if budget >= 7000 else 2200) if p_set_no <= 2 else (1200 if player.get('is_capped') else 450)
        purse_cap = max(bp, int(budget * prof['max_share']))
        final_safe = min(safe_max, budget, set_cap, purse_cap)
        final_val = max(0, min(int(val), final_safe))
        val_meta[team] = {
            "val": final_val,
            "safe": final_safe,
            "need": round(xi_score, 2),
            "style": style,
            "reason": ", ".join(reason_parts) if reason_parts else "Standard squad fit",
        }
        return final_val

    # Precompute strategic fallback valuations for ALL teams (enables seamless AI takeover on disconnect)
    all_fallbacks = {}
    for team, t_data in game_state['teams'].items():
        sa = team_analyses.get(team) or analyse_squad(team)
        all_fallbacks[team] = _compute_team_fallback_val(team, t_data, sa)
    game_state['_fallback_ai_valuations'] = all_fallbacks
    game_state['_ai_val_meta'] = val_meta

    for ctx in teams_context:
        team = ctx['team']
        t_data = game_state['teams'][team]
        sa = team_analyses[team]
        budget = t_data['budget']
        remaining_slots = ctx['remaining_spots']
        default_result[team] = all_fallbacks.get(team, 0)

        if default_result[team] > 0:
            print(f"  [{team}] MV:₹{market_value}L | strat:{TEAM_STRATEGIES[team]['bidding_style']} → ₹{default_result[team]}L")

    
    # ── Call LLM ──
    print(f"\n{'='*80}")
    print(f"[PLAYER] {player['name']} | Role: {player['role']} | Base: ₹{player['base_price']}L | Market: ₹{market_value}L")
    print(f"[DYNAMIC FACTORS] Teams' aggressive factors adjusted by budget & slots:")
    
    try:
        if client is None or game_state.get('auction_mode') in INTL_MODES:
            raise RuntimeError("API_KEY not configured or international mode")
        completion = client.chat.completions.create(
            model="meta/llama-3.3-70b-instruct",
            messages=[{"role": "user", "content": prompt}],
            temperature=1,
            max_tokens=350,
            timeout=10,
        )
        content = completion.choices[0].message.content
        content = content.replace("```json", "").replace("```", "").strip()
        start = content.find('{')
        end   = content.rfind('}') + 1
        if start >= 0 and end > start:
            parsed = json.loads(content[start:end])
            
            # Merge: use LLM values where available, fallback elsewhere
            merged = dict(default_result)
            human_teams = {t for t in game_state['teams'] if is_human_team(game_state, t)}
            for team, llm_val in parsed.items():
                if team in merged and team not in human_teams:
                    t_data = game_state['teams'].get(team, {})
                    sa = team_analyses.get(team)
                    
                    # Enforce hard constraints on LLM output
                    llm_val = max(0, int(llm_val))
                    llm_val = min(llm_val, t_data.get('budget', 0))
                    if player['is_overseas'] and t_data.get('overseas_count', 0) >= squad_limits()[2]:
                        llm_val = 0
                    if t_data.get('total_players', 0) >= squad_limits()[1]:
                        llm_val = 0
                    if sa and sa['budget_pressure'] == 'critical':
                        llm_val = min(llm_val, sa['budget_per_slot'] * 2)
                    
                    merged[team] = llm_val
            
            # Make sure every non-user team has an entry
            for t in game_state['teams']:
                if t not in human_teams and t not in merged:
                    merged[t] = default_result.get(t, 0)
            
            # FINAL BUDGET RESERVE CHECK: Cap valuations to preserve squad completion budget
            p_set_no_llm = player.get('set_no', 99)
            set_cap_llm = 2000 if p_set_no_llm <= 2 else (1000 if player.get('is_capped') else 400)
            for team in merged:
                if team not in human_teams:
                    sa = team_analyses.get(team)
                    if sa:
                        slots_to_18 = max(0, squad_limits()[0] - sa['total'])
                        _reserve_mult = 30
                        min_reserve = slots_to_18 * _reserve_mult
                        if sa['budget'] - min_reserve < player['base_price']:
                            merged[team] = 0
                        else:
                            max_safe_bid = sa['budget'] - min_reserve
                            purse_cap_llm = max(player['base_price'], int(sa['budget'] * (0.45 if p_set_no_llm <= 2 else 0.30)))
                            merged[team] = min(merged[team], max_safe_bid, set_cap_llm, purse_cap_llm)

            print(f"\n[AI Vals] {player['name']} | Market:₹{market_value}L | {json.dumps(merged)}")
            return merged
    
    except Exception as e:
        print(f"[AI Error] {e} — using fallback valuations")
    
    human_teams = {t for t in game_state['teams'] if is_human_team(game_state, t)}
    # Make sure every non-user team has a fallback value
    for t in game_state['teams']:
        if t not in human_teams and t not in default_result:
            default_result[t] = 0
    
    # FINAL BUDGET RESERVE CHECK: Cap valuations to preserve squad completion budget (fallback)
    for team in default_result:
        if team not in human_teams:
            sa = team_analyses.get(team)
            if sa:
                slots_to_18 = max(0, squad_limits()[0] - sa['total'])
                _reserve_mult = 30
                min_reserve = slots_to_18 * _reserve_mult
                if sa['budget'] - min_reserve < player['base_price']:
                    default_result[team] = 0
                else:
                    max_safe_bid = sa['budget'] - min_reserve
                    default_result[team] = min(default_result[team], max_safe_bid)

    # POST-MARQUEE HARD CAP (fallback): Sets 3+ are non-marquee
    if player.get('set_no', 99) >= 3:
        cap_val = 1000 if player.get('is_capped') else 400
        for team in list(default_result.keys()):
            if team not in human_teams:
                default_result[team] = min(default_result[team], cap_val)

    # Add per-team random variance to fallback valuations (±15%) for realistic spread
    p_set_fallback = player.get('set_no', 99)
    for team in list(default_result.keys()):
        if default_result[team] > 0 and team not in human_teams:
            if p_set_fallback <= 2:
                variance = random.uniform(0.82, 1.15)
            elif p_set_fallback <= 4:
                variance = random.uniform(0.85, 1.12)
            else:
                variance = random.uniform(0.90, 1.08)
            varied_val = int(default_result[team] * variance)
            sa_check = team_analyses.get(team)
            if sa_check:
                slots_to_18 = max(0, squad_limits()[0] - sa_check['total'])
                _reserve_mult = 30
                min_reserve = slots_to_18 * _reserve_mult
                max_safe = max(0, sa_check['budget'] - min_reserve)
                varied_val = min(varied_val, max_safe, 2000 if p_set_fallback <= 2 else 1000)
            default_result[team] = max(player['base_price'], varied_val) if varied_val >= player['base_price'] else 0
    print(f"\n[FALLBACK Vals] {player['name']} | Market:₹{market_value}L | {json.dumps(default_result)}")
    return default_result

# ═══════════════════════════════════════════════════════════════════════════════
#  SERVER-AUTHORITATIVE AUCTION TIMER  +  UNIFIED BID PIPELINE  +  AI BIDDING WARS
# ═══════════════════════════════════════════════════════════════════════════════
#  * One deadline-based timer per "holder" (a multiplayer room dict, or SOLO_HOLDER
#    for single-player). The browser only DISPLAYS the countdown; the server decides
#    when bidding closes and when a player is sold / unsold.
#  * Every bid (human or AI) goes through apply_bid_locked(): one validation path,
#    one place that resets the countdown, one place that records bid history.
#  * AI franchises decide through a per-bid "plan" (reaction time + one decision per
#    team per accepted bid), so there are no polling storms, no duplicate bids and no
#    two teams bidding at the same instant.
# ═══════════════════════════════════════════════════════════════════════════════

AUCTION_LOCK = threading.RLock()
# Test-only switch: headless test harnesses call poll/finalize back-to-back without waiting in real time.
TIMER_BYPASS = os.getenv('AUCTION_TIMER_BYPASS') == '1'
TIMER_CHOICES = (5, 10)


def normalize_timer_choice(raw, default=10):
    """Only 5 or 10 seconds are valid per-bid timer settings."""
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return value if value in TIMER_CHOICES else default


# Single-player has no room dict, so it gets its own timer holder. Multiplayer rooms
# are their own holders (room['timer_deadline'] etc.), so rooms never share timer state.
def _new_solo_holder():
    return {
        "id": None,
        "is_solo": True,
        "bid_timer_seconds": 10,
        "timer_seconds": 10,
        "timer_running": False,
        "timer_deadline": 0.0,
        "timer_seq": 0,
        "paused": False,
    }


SOLO_HOLDER = _new_solo_holder()
SOLO_GAMES = {}
SOLO_LOCK = threading.RLock()
SOLO_TTL_SECONDS = 7200
SOLO_IDLE_EVICT_SECONDS = 600  # only evict games idle > 10 minutes
SOLO_MAX_GAMES = 300  # ~0.56 MB per game -> 266.2 MB total RSS for 300 games
SOLO_IP_LIMIT = 20
SOLO_IP_WINDOW = 3600
_SOLO_IP_CREATES = {}


def _prune_solo_games_locked(now):
    expired = [cid for cid, entry in SOLO_GAMES.items() if now - entry["last_seen"] > SOLO_TTL_SECONDS]
    for cid in expired:
        SOLO_GAMES.pop(cid, None)
    if len(SOLO_GAMES) >= SOLO_MAX_GAMES:
        idle = [(cid, e["last_seen"]) for cid, e in SOLO_GAMES.items() if now - e["last_seen"] > SOLO_IDLE_EVICT_SECONDS]
        idle.sort(key=lambda kv: kv[1])
        overflow = len(SOLO_GAMES) - SOLO_MAX_GAMES + 1
        for cid, _ in idle[:overflow]:
            SOLO_GAMES.pop(cid, None)


class _Crit:
    """Lock order is always rooms_lock -> AUCTION_LOCK (never the reverse)."""
    def __enter__(self):
        rooms_lock.acquire()
        AUCTION_LOCK.acquire()
        return self

    def __exit__(self, *exc):
        AUCTION_LOCK.release()
        rooms_lock.release()
        return False


def _holder_for_request():
    """Timer holder for the current HTTP request: the room if one is addressed, else solo."""
    room_id = request.headers.get('X-Room-Id') or request.args.get('room_id')
    if room_id:
        return rooms.get(room_id)
    entry = getattr(g, '_solo_entry', None)
    if entry is not None:
        return entry["holder"]
    return SOLO_HOLDER


def timer_remaining(holder):
    """Seconds left on the countdown (float). Frozen while the host has paused."""
    if not holder or not holder.get('timer_running'):
        return 0.0
    if holder.get('paused') and holder.get('timer_paused_remaining') is not None:
        return max(0.0, float(holder['timer_paused_remaining']))
    return max(0.0, float(holder.get('timer_deadline', 0.0)) - time.monotonic())


def timer_arm(holder):
    """(Re)start the full countdown. Called ONLY on a player entering bidding or an accepted bid."""
    total = int(holder.get('bid_timer_seconds', 10))
    holder['timer_deadline'] = time.monotonic() + total
    holder['timer_running'] = True
    holder['timer_seq'] = holder.get('timer_seq', 0) + 1
    holder['timer_seconds'] = total
    holder['timer_total'] = total        # length of THIS countdown (the host may change the setting mid-way)
    holder['timer_paused_remaining'] = total if holder.get('paused') else None


def timer_stop(holder):
    if not holder:
        return
    holder['timer_running'] = False
    holder['timer_seq'] = holder.get('timer_seq', 0) + 1
    holder['timer_seconds'] = int(holder.get('bid_timer_seconds', 10))
    holder['timer_paused_remaining'] = None


def timer_pause(holder):
    if holder.get('timer_running'):
        holder['timer_paused_remaining'] = max(0.0, holder.get('timer_deadline', 0.0) - time.monotonic())
    holder['timer_seq'] = holder.get('timer_seq', 0) + 1


def timer_resume(holder):
    remaining = holder.get('timer_paused_remaining')
    if holder.get('timer_running') and remaining is not None:
        holder['timer_deadline'] = time.monotonic() + remaining
    holder['timer_paused_remaining'] = None
    holder['timer_seq'] = holder.get('timer_seq', 0) + 1


def apply_bid_timer_setting(holder, seconds):
    """
    Change the per-bid timer setting of a holder (room). It is only a SETTING: the countdown that is
    already running keeps its own deadline untouched (never cut short, never stretched). The new length is
    picked up by timer_arm(), i.e. from the next accepted bid / next player onward.
    """
    seconds = normalize_timer_choice(seconds, default=int(holder.get('bid_timer_seconds', 10)))
    holder['bid_timer_seconds'] = seconds
    gs = holder.get('game_state')
    if gs is not None:
        gs['bid_timer_seconds'] = seconds
        gs['_current_timer_secs'] = seconds
    if not holder.get('timer_running'):
        holder['timer_seconds'] = seconds          # idle clock simply shows the new length
        holder['timer_total'] = seconds
    return seconds


def timer_snapshot(holder):
    """Everything a client needs to render the SAME countdown as everyone else."""
    if not holder:
        return {}
    remaining = timer_remaining(holder)
    return {
        "bid_timer_seconds": int(holder.get('bid_timer_seconds', 10)),
        "timer_total_seconds": int(holder.get('timer_total') or holder.get('bid_timer_seconds', 10)),
        "timer_running": bool(holder.get('timer_running')),
        "timer_remaining_ms": int(remaining * 1000),
        "timer_seconds": int(math.ceil(remaining)),
        "timer_seq": holder.get('timer_seq', 0),
        "paused": bool(holder.get('paused')),
        "server_ts": int(time.time() * 1000),
    }


# ─── SHARED BID RULES (used by humans AND AI) ─────────────────────────────────
def _reserve_multiplier(total_players):
    # Tiered reserve: >=10 players -> 30L/slot, >=5 -> 50L/slot, <5 -> 25L/slot
    return 30


def next_bid_amount(gs):
    if gs.get('current_bidder') is None:
        return gs['current_bid']              # opening bid at base price
    return gs['current_bid'] + get_increment(gs['current_bid'])


def validate_bid_rules(gs, team, player, new_bid):
    """Return None when `team` may legally bid `new_bid` on `player`, else the error text."""
    t = gs['teams'][team]
    min_squad, max_squad, max_os = squad_limits(gs.get('auction_mode', 'legacy'))
    if new_bid > t['budget']:
        return f"Not enough budget! You have {fmt_cr(t['budget'])}"
    slots_left = max(0, min_squad - t['total_players'])
    min_reserve = slots_left * _reserve_multiplier(t['total_players'])
    if slots_left and (t['budget'] - new_bid) < min_reserve:
        return (f"⚠️ This bid would leave insufficient budget to complete minimum {min_squad}-player squad! "
                f"You need {fmt_cr(min_reserve)} reserved for {slots_left} more slots.")
    if t['total_players'] >= max_squad:
        return f"Squad is full! ({max_squad} players max)"
    if is_player_overseas_for(gs, team, player) and t['overseas_count'] >= max_os:
        return f"Overseas slots full! ({max_os} max)"
    marquee = marquee_error(gs, team, new_bid)
    if marquee:
        return marquee
    max_os_price = get_mode_rules(gs.get('auction_mode')).get('max_overseas_price_lakh')
    if max_os_price and player.get('is_overseas') and new_bid > max_os_price:
        return f"Overseas players cannot be bought above {fmt_cr(max_os_price)} in this mode."
    return None


MARQUEE_PRICE, MARQUEE_TOP_PRICE, MARQUEE_MAX_BUYS = 1500, 2000, 4

def parse_rtm_limit(raw, default=4):
    """Host-configurable RTM cards: 0, 1, 2, 3, 4, or 5."""
    try:
        val = int(str(raw).strip()) if raw is not None and str(raw).strip() != '' else default
    except (TypeError, ValueError):
        val = default
    return max(0, min(5, val))


def parse_marquee(value):
    """Host setting -> {'enabled', 'cap'} (cap in lakhs, 0 = no spending cap)."""
    value = value if isinstance(value, dict) else {}
    try:
        cap = int(round(float(value.get('cap_cr') or 0) * 100))
    except (TypeError, ValueError, OverflowError):
        cap = 0
    cap = max(0, min(cap, 13000))
    return {"enabled": bool(value.get('enabled')) or cap > 0, "cap": cap}

def marquee_error(gs, team, price):
    """Why `team` may not buy at `price` under the marquee limits, or None. Retentions don't count."""
    rules = gs.get('marquee_rules') or {}
    if not rules.get('enabled'):
        return None
    cur_p = gs.get('current_player') or {}
    is_cur_marquee_set = int(cur_p.get('set_no') or 99) <= 2 or str(cur_p.get('set') or '').startswith('M')
    cap = int(rules.get('cap') or 0)
    marquee_cards = [
        c for c in gs.get('auction_log_cards', [])
        if c.get('team') == team and str(c.get('status', '')).startswith('sold')
        and (c['price'] >= MARQUEE_PRICE or int((c.get('player') or {}).get('set_no') or 99) <= 2)
    ]
    if cap > 0 and (is_cur_marquee_set or price >= MARQUEE_PRICE):
        spent_marquee = sum(c['price'] for c in marquee_cards)
        if spent_marquee + price > cap:
            return f"Marquee limit: spending on marquee players is capped at {fmt_cr(cap)}."
    if price < MARQUEE_PRICE:
        return None
    bought = [c['price'] for c in gs.get('auction_log_cards', [])
              if c.get('team') == team and str(c.get('status', '')).startswith('sold') and c['price'] >= MARQUEE_PRICE]
    if len(bought) >= MARQUEE_MAX_BUYS:
        return f"Marquee limit: only {MARQUEE_MAX_BUYS} buys of {fmt_cr(MARQUEE_PRICE)} or more."
    if price > MARQUEE_TOP_PRICE and any(b > MARQUEE_TOP_PRICE for b in bought):
        return f"Marquee limit: only one buy above {fmt_cr(MARQUEE_TOP_PRICE)}."
    return None


def apply_bid_locked(gs, holder, team, source='human', power=False):
    """
    THE single entry point for every bid. Caller must hold rooms_lock + AUCTION_LOCK.
    Returns (ok, payload_or_message, http_status).
    """
    import datetime
    player = gs.get('current_player')
    if not player:
        return False, "No active player to bid on", 200
    if gs.get('rtm_in_progress'):
        return False, "An RTM decision is pending - bidding is closed", 409
    if holder is not None:
        if holder.get('paused'):
            return False, "Auction is paused by host", 409
        if not holder.get('timer_running') or timer_remaining(holder) <= 0:
            return False, "Bidding timer has expired!", 409
    if team not in gs['teams']:
        return False, "Invalid team selected", 200
    if gs.get('current_bidder') == team:                     # nobody can outbid themselves
        return False, f"{team} already holds the highest bid!", 200

    new_bid = next_bid_amount(gs)
    err = validate_bid_rules(gs, team, player, new_bid)
    if err:
        return False, err, 200

    previous = gs.get('current_bidder')
    is_ai = (source == 'ai')
    gs['current_bid'] = new_bid
    gs['current_bidder'] = team
    gs['_bid_event_id'] = gs.get('_bid_event_id', 0) + 1
    war = ai_war_register_bid(gs, team, previous, is_ai, power)
    gs['bid_history'].append({
        'player_name': player['name'],
        'team': team,
        'price': new_bid,
        'timestamp': datetime.datetime.now().strftime('%H:%M:%S'),
        'is_ai': is_ai,
        'power': bool(power),
    })
    gs['last_bid'] = {
        "event_id": gs['_bid_event_id'],
        "team": team,
        "amount": new_bid,
        "is_ai": is_ai,
        "power": bool(power),
        "player": player['name'],
        "war": war,
    }
    if holder is not None:
        timer_arm(holder)                                    # ONLY accepted bids reset the clock
    return True, {"bid": new_bid, "bidder": team, "event_id": gs['_bid_event_id'],
                  "is_ai": is_ai, "power": bool(power), "war": war}, 200


# ─── AI FRANCHISE PROFILES ────────────────────────────────────────────────────
# One profile per existing TEAM_STRATEGIES["bidding_style"]. These do NOT replace the
# personalities, they parameterise how each one behaves inside a contested auction:
#   war        willingness to enter / stay in a bidding war            (0..1)
#   stretch    max premium over its own valuation when pushed/essential (fraction)
#   challenge  how much of that stretch each "you got outbid" unlocks   (fraction)
#   withdraw   chance to walk away near the ceiling to protect the purse
#   power      chance of an instant "surprise counter-bid" on a priority player
#   share      max share of CURRENT purse on one normal/high-priority player
#   share_ess  same, for an essential player (ultra styles may go very deep)
#   react      reaction-time range in seconds (scaled down for the 5s timer)
#   fatigue    ceiling shrink per own bid in a war (guarantees wars end)
#   reserve_slot  soft money kept per still-empty squad slot (beyond the hard 18-man rule)
#   marquee    extra enthusiasm for marquee players (LSG/PBKS style)
#   loyalty    extra value for players whose last IPL team is this franchise
#   sniper     waits for the clock to run down before bidding
#   spoiler    occasionally bids just to push the price up (DC persona)
_PROFILE_DEFAULTS = dict(loyalty=0.0, marquee=0.0, sniper=False, spoiler=False)
STYLE_PROFILES = {
    'ultra_aggressive_big_spender': dict(war=.95, stretch=.32, challenge=.07, withdraw=.04, power=.14, share=.50, share_ess=.65, react=(0.5, 1.5), fatigue=.008, reserve_slot=20, marquee=.20),
    'ultra_aggressive_unbalanced':  dict(war=.92, stretch=.30, challenge=.07, withdraw=.05, power=.16, share=.50, share_ess=.65, react=(0.5, 1.6), fatigue=.008, reserve_slot=15, marquee=.15),
    'marquee_unbalanced':           dict(war=.85, stretch=.28, challenge=.06, withdraw=.06, power=.12, share=.45, share_ess=.55, react=(0.6, 1.8), fatigue=.010, reserve_slot=25, marquee=.25),
    'aggressive_rebuild':           dict(war=.80, stretch=.22, challenge=.05, withdraw=.08, power=.10, share=.35, share_ess=.45, react=(0.6, 1.8), fatigue=.012, reserve_slot=30, marquee=.05, spoiler=True),
    'ex_player_loyalty':            dict(war=.72, stretch=.20, challenge=.05, withdraw=.10, power=.10, share=.35, share_ess=.45, react=(0.7, 2.0), fatigue=.012, reserve_slot=30, loyalty=.45),
    'balanced_aggressive':          dict(war=.66, stretch=.15, challenge=.04, withdraw=.12, power=.08, share=.30, share_ess=.42, react=(0.7, 2.0), fatigue=.014, reserve_slot=35),
    'conservative_experienced':     dict(war=.36, stretch=.07, challenge=.02, withdraw=.22, power=.02, share=.22, share_ess=.35, react=(1.0, 2.6), fatigue=.020, reserve_slot=45),
    'balanced_budget_friendly':     dict(war=.42, stretch=.09, challenge=.03, withdraw=.18, power=.03, share=.24, share_ess=.38, react=(0.9, 2.4), fatigue=.018, reserve_slot=45),
    'budget_snipers':               dict(war=.50, stretch=.13, challenge=.04, withdraw=.14, power=.06, share=.22, share_ess=.35, react=(1.2, 2.8), fatigue=.016, reserve_slot=40, sniper=True, loyalty=.20),
    'extreme_budget_save':          dict(war=.26, stretch=.06, challenge=.02, withdraw=.28, power=.02, share=.18, share_ess=.32, react=(1.2, 3.0), fatigue=.022, reserve_slot=50),
}


def _make_fearless(p):
    """
    Turn a franchise personality into its FEARLESS version: it still keeps its character (ultra spenders stay
    bolder than budget savers) but every franchise now enters wars sooner, stretches further when challenged,
    reacts faster and almost never walks away early. Purse / squad / overseas limits are NOT touched here -
    they are enforced by validate_bid_rules() for every single bid, and by hard_cap in ai_build_ctx().
    """
    q = dict(p)
    q['war'] = min(0.99, 0.55 + 0.45 * p['war'])                   # willingness to enter / stay in a war
    q['stretch'] = p['stretch'] * 1.4 + 0.08                       # premium over own valuation
    q['challenge'] = p['challenge'] * 1.8 + 0.02                   # each "you got outbid" unlocks more
    q['withdraw'] = p['withdraw'] * 0.30                           # far fewer early withdrawals
    q['power'] = min(0.45, p['power'] * 2.0 + 0.06)                # more instant counter-bids
    q['share'] = min(0.55, p['share'] * 1.25 + 0.04)               # share of purse on one player
    q['share_ess'] = min(0.70, p['share_ess'] * 1.20 + 0.04)
    lo, hi = p['react']
    q['react'] = (max(0.25, lo * 0.45), max(0.60, hi * 0.45))      # real-time reactions
    q['fatigue'] = p['fatigue'] * 0.40                             # wars last longer
    q['reserve_slot'] = p['reserve_slot'] * 0.50                   # soft reserve only (hard 18-man rule stays)
    return q


def _profile(style):
    base = dict(_PROFILE_DEFAULTS)
    base.update(STYLE_PROFILES.get(style) or STYLE_PROFILES['balanced_aggressive'])
    return _make_fearless(base)


def _squad_target(team):
    """TEAM_STRATEGIES squad_target, sanitised (a couple of literals are written like 19-22)."""
    v = TEAM_STRATEGIES.get(team, {}).get('squad_target')
    return v if isinstance(v, int) and 18 <= v <= 25 else 20


def _role_avoided(team, player):
    strat = TEAM_STRATEGIES.get(team, {})
    blob = (player.get('role', '') + ' ' + player.get('bowl_style', '') + ' ' +
            ('Overseas' if player.get('is_overseas') else 'Indian')).lower()
    return any(a.lower() in blob for a in strat.get('avoid_roles', []))


FEARLESS_VALUE_BOOST = 1.08            # AI franchises value players a bit higher than the baseline engine


# ─── BIDDING-WAR STATE ────────────────────────────────────────────────────────
def _new_war_state():
    return {"flips": 0, "challenged": {}, "bids": {}, "power_used": set(),
            "last_challenger": None, "rivals": []}


def ai_war_public(war):
    """JSON-safe summary of how hot the current bidding war is."""
    if not war:
        return {"flips": 0, "heat": 0.0, "rivals": []}
    return {"flips": war.get('flips', 0),
            "heat": round(min(1.0, war.get('flips', 0) / 10.0), 2),
            "rivals": list(war.get('rivals', []))}


def ai_war_register_bid(gs, team, previous, is_ai, power):
    war = gs.get('_war')
    if war is None:
        war = gs['_war'] = _new_war_state()
    war['bids'][team] = war['bids'].get(team, 0) + 1
    if previous and previous != team:
        war['flips'] += 1                                   # a lead change = a real challenge
        war['challenged'][previous] = war['challenged'].get(previous, 0) + 1
        war['last_challenger'] = team
        for t in (previous, team):
            if t in war['rivals']:
                war['rivals'].remove(t)
            war['rivals'].append(t)
        del war['rivals'][:-3]
    if power:
        war['power_used'].add(team)
    return ai_war_public(war)


def ai_prepare_player(gs):
    """Reset all per-player AI/war state. Called when a player enters the bidding stage."""
    gs['_war'] = _new_war_state()
    gs['_war_ctx'] = {}
    gs['_war_sa'] = {}
    gs['_ai_plan'] = None
    gs['_ai_withdrawn'] = set()
    gs['last_bid'] = None
    r = random.random()
    # Not every expensive player is a war: ~15% are "cold", ~15% are "hot", the rest are normal.
    gs['_player_hype'] = 0.85 if r < 0.15 else (1.18 if r > 0.85 else 1.0)
    if not gs.get('_pool_initial'):
        gs['_pool_initial'] = max(1, len(gs.get('players_pool', [])) + len(gs.get('additional_set', [])) + 1)


def ai_war_hard_reset(gs):
    for k in ('_war', '_war_ctx', '_war_sa', '_ai_plan', 'last_bid', '_player_hype', '_pool_initial'):
        gs.pop(k, None)


def _sa(gs, team):
    cache = gs.setdefault('_war_sa', {})
    if team not in cache:
        cache[team] = analyse_squad(team)
    return cache[team]


# ─── INTELLIGENT VALUATION (per team, per player) ─────────────────────────────
def ai_build_ctx(gs, team, player):
    """
    Turn the legacy engine's baseline valuation (LLM / fallback) into a franchise-specific
    decision context: refined value, ceilings, priority, hard purse cap, interest.
    """
    strat = TEAM_STRATEGIES.get(team, {})
    prof = _profile(strat.get('bidding_style', 'balanced_aggressive'))
    t = gs['teams'][team]
    base_price = player.get('base_price', 20)
    ctx = {"team": team, "prof": prof, "interested": False, "priority": "low", "spoiler": False,
           "value": 0.0, "ceiling_base": 0.0, "ceiling_max": 0.0, "hard_cap": 0, "stretch_cap": 0.0,
           "xi": 0.0, "ex": False, "marquee": False}

    # the previous franchise waits for its RTM instead of bidding
    if team == gs.get('rtm_eligible_team'):
        return ctx
    if _role_avoided(team, player):
        return ctx

    base = float(gs.get('ai_valuations', {}).get(team, 0) or 0)
    if base <= 0 and team in gs.get('_disconnected_ai_teams', set()):
        base = float(gs.get('_fallback_ai_valuations', {}).get(team, 0) or 0)

    market = float(compute_market_value(player))
    sa = _sa(gs, team)
    xi = float(player_fits_xi_need(player, sa, team))           # 0..3 how badly the XI needs him
    total = t['total_players']
    purse = t['budget']
    set_no = player.get('set_no', 99)
    marquee = bool(set_no <= 2 or market >= 1000)

    spoiler = False
    if base <= 0:
        # Price-spoiler personality (DC) - and now every bold franchise with money to burn - sometimes bids
        # to drive the price up even without need (fearless AI never just watches a rich player go cheap)
        if ((prof['spoiler'] or prof['war'] >= 0.80) and total < 22
                and purse >= market * (1.5 if prof['spoiler'] else 2.5)
                and sa['budget_pressure'] in ('low', 'medium')):
            base, spoiler = market * 0.70, True
        else:
            return ctx

    # ── 1. squad need (role gaps, saturation, overseas, XI) ──
    need_f = 0.90 + 0.12 * min(xi, 3.0)

    # ── 2. future availability: how many similar + elite players remain vs teams who need the role ──
    role = player.get('role', '')
    pool = gs.get('players_pool', [])
    supply = sum(1 for q in pool if q.get('role') == role and (q.get('is_capped') or q.get('base_price', 0) >= 100))
    elite_supply = sum(1 for q in pool if q.get('role') == role and compute_market_value(q) >= max(400, market * 0.7))
    demand = sum(1 for tm in gs['teams'] if tm != team and role in _sa(gs, tm)['critical_gaps'])
    if xi >= 1.5 and elite_supply <= max(1, demand):
        scarcity_f = 1.18                                       # last elite option for a needed role
    elif xi >= 1.5 and supply <= 2 + demand:
        scarcity_f = 1.12                                       # last good option for a role he needs
    elif xi < 0.8 and supply > 6 + 2 * demand:
        scarcity_f = 0.96                                       # plenty more coming - but fearless AI barely waits
    else:
        scarcity_f = 1.0

    # ── 3. auction stage ──
    init = max(1, gs.get('_pool_initial') or 1)
    progress = max(0.0, min(1.0, 1.0 - (len(gs.get('players_pool', [])) + len(gs.get('additional_set', [])) + 1) / init))
    stage_f = 1.0 if progress < 0.6 else 0.96

    # ── 4. purse health + previous spending ──
    slots_left = max(1, squad_limits()[1] - total)
    per_slot = purse / slots_left
    health_f = 0.93 if per_slot < 60 else (1.10 if per_slot > 260 else 1.02)
    spent = sum(sp.get('price', 0) for sp in t.get('squad', []))
    spent_ratio = spent / max(1, spent + purse)
    big_buys = sum(1 for sp in t.get('squad', []) if sp.get('price', 0) >= 1500)
    spend_f = 1.0
    if spent_ratio > 0.65 and progress < 0.45 and big_buys >= 2:
        spend_f *= 0.82                                          # protect purse for mid/late sets
    elif spent_ratio > 0.75 and progress < 0.5:
        spend_f *= 0.93                                          # burned a lot early - tiny discipline only
    if marquee and big_buys >= 4:
        spend_f *= 0.93                                          # already splurged on several stars

    # ── 5. loyalty to ex-players ──
    last = ((player.get('stats') or {}).get('last_team') or '').strip()
    prev_teams = ((player.get('stats') or {}).get('prev_teams') or '').upper()
    ex = (last == team) or (prof['loyalty'] > 0 and team in prev_teams.replace(',', ' ').split())
    loyalty_f = 1.0 + prof['loyalty'] if ex else 1.0

    marquee_f = 1.0 + prof['marquee'] if marquee else 1.0
    hype = gs.get('_player_hype', 1.0)

    diff_key = gs.get('ai_difficulty', 'realistic')
    diff_val = {'casual': 0.82, 'realistic': 1.0, 'cutthroat': 1.15}.get(diff_key, 1.0)
    if spoiler and diff_key == 'casual':
        return ctx
    value = base * need_f * scarcity_f * stage_f * health_f * spend_f * loyalty_f * marquee_f * hype * FEARLESS_VALUE_BOOST * diff_val
    value = min(value, base * 1.75)

    # ── priority ──
    critical_gap = role in sa['critical_gaps']
    if xi >= 2.2 or (critical_gap and total >= 14 and xi >= 1.5):
        priority = 'essential'
    elif xi >= 1.3 or (ex and prof['loyalty'] >= 0.4) or (marquee and prof['war'] >= 0.8 and xi >= 0.6):
        priority = 'high'
    elif xi >= 0.5:
        priority = 'normal'
    else:
        priority = 'low'
    if spoiler:
        priority = 'low'

    stretch_cap = {'essential': prof['stretch'], 'high': prof['stretch'] * 0.75,
                   'normal': prof['stretch'] * 0.35, 'low': 0.0}[priority]
    if ex and strat.get('bidding_style') == 'ex_player_loyalty':
        stretch_cap += 0.25                                      # "any price" for ex-players (KKR)
    if spoiler:
        stretch_cap = 0.0

    # ── hard cap: legal reserve + soft reserve + share of purse for one player ──
    min_sq = squad_limits(gs.get('auction_mode'))[0]
    reserve_legal = max(0, min_sq - total - 1) * max(30, _reserve_multiplier(total))
    if priority == 'essential':
        share = prof['share_ess']
    elif priority == 'high':
        share = (prof['share'] + prof['share_ess']) / 2.0
    else:
        share = prof['share'] * 0.6
    soft = prof['reserve_slot'] * max(0, min(_squad_target(team), 22) - total - 1)
    if priority == 'essential':
        soft *= 0.5
    legal_cap = purse - reserve_legal
    hard_cap = min(legal_cap, purse - soft, max(base_price, purse * share))
    hard_cap = max(hard_cap, min(legal_cap, base_price))         # an opening bid at base stays possible
    hard_cap = max(0, int(hard_cap))

    ceiling_base = min(value, hard_cap)
    ceiling_max = min(value * (1.0 + stretch_cap), base * 2.0, hard_cap)      # wars get big, never absurd
    ceiling_max = max(ceiling_max, ceiling_base)
    ctx.update({
        "interested": ceiling_base >= base_price,
        "priority": priority, "spoiler": spoiler, "value": value,
        "ceiling_base": ceiling_base, "ceiling_max": ceiling_max, "hard_cap": hard_cap,
        "stretch_cap": stretch_cap, "xi": xi, "ex": ex, "marquee": marquee,
    })
    return ctx


# ─── MARKET-BASED PRICE LIMITS ────────────────────────────────────────────────
REAL_PRICES_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "real_prices.csv")
_PRIORITY_WEIGHT = {'essential': 1.25, 'high': 1.10, 'normal': 1.0, 'low': 0.75}
_market_cache = {}


def _price_key(name):
    return re.sub(r'[^a-z0-9]', '', str(name).lower())


def real_prices():
    if 'prices' not in _market_cache:
        with open(REAL_PRICES_CSV, encoding="utf-8", newline="") as f:
            _market_cache['prices'] = {_price_key(r["name"]): int(r["price_lakh"]) for r in csv.DictReader(f)}
    return _market_cache['prices']


def price_calibration():
    """Learned from real sales: how the market's price compares with the rule model, per (role, capped)."""
    if 'calibration' not in _market_cache:
        prices, ratios = real_prices(), {}
        for p in build_mega_player_pool():
            real = prices.get(_price_key(p['name']))
            if real:
                ratios.setdefault((p['role'], bool(p['is_capped'])), []).append(real / max(compute_market_value(p), 1))
        _market_cache['calibration'] = {k: max(0.6, min(1.5, sorted(v)[len(v) // 2])) for k, v in ratios.items()}
    return _market_cache['calibration']


def anchor_price(player):
    """A player's fair price: mostly what he really sold for, else the model corrected by real sales."""
    if player.get('format') in ('odi', 'test', 't20i'):
        rating = float((player.get('stats') or {}).get('rating') or 65)
        bp = int(player.get('base_price') or 30)
        fair = int(bp * (1.0 + max(0.0, rating - 55.0) * 0.16))
        return max(bp, fair)
    model = compute_market_value(player)
    real = real_prices().get(_price_key(player['name']))
    if player.get('stats', {}).get('rating'):          # Legends: all-time rating leads, today's prices nudge it
        return max(player['base_price'], int(0.8 * model + 0.2 * real) if real else model)
    if real:
        return max(player['base_price'], int(0.7 * real + 0.3 * model))
    learned = price_calibration().get((player.get('role'), bool(player.get('is_capped'))), 1.0)
    return max(player['base_price'], int(model * learned))


def _squad_target(mode):
    low, high, _ = squad_limits(mode)
    if mode == 'mini_2027':                      # squads start mostly full: the few places left take the money
        return min(high, 23)
    return min(high, low + (3 if high <= 20 else 4))


def market_inflation(gs):
    """Money left in the room divided by the fair price of the talent still to fill the open places."""
    mode = gs.get('auction_mode', 'legacy')
    teams = gs['teams'].values()
    open_places = sum(max(0, _squad_target(mode) - t['total_players']) for t in teams)
    if not open_places:
        return 1.0
    remaining = list(gs.get('players_pool', [])) + list(gs.get('additional_set', []))
    if gs.get('current_player'):
        remaining.append(gs['current_player'])
    values = sorted((anchor_price(p) for p in remaining), reverse=True)[:open_places]
    money = sum(t['budget'] for t in teams)
    return max(0.6, min(3.0, money / max(sum(values), 1)))


def market_limit(gs, team, player, priority):
    """The most this franchise will pay: fair price x market heat x need x its own purse and taste."""
    mode = gs.get('auction_mode', 'legacy')
    t = gs['teams'][team]
    low, high, _ = squad_limits(mode)
    target = _squad_target(mode)
    places = max(1, target - t['total_players'])
    league_places = sum(max(0, target - x['total_players']) for x in gs['teams'].values())
    league_per_place = sum(x['budget'] for x in gs['teams'].values()) / max(league_places, 1)
    richness = max(0.7, min(1.8, (t['budget'] / places) / max(league_per_place, 1)))
    value = anchor_price(player) * market_inflation(gs) * _PRIORITY_WEIGHT[priority] * richness
    if priority == 'low':
        value *= random.uniform(0.85, 1.05)            # disciplined on low-priority depth lots
    else:
        value *= random.uniform(0.95, 1.30)            # owners never agree exactly, and lean to buying
    # Never spend the money needed to reach the minimum squad, and never the whole purse on one player.
    need = max(0, low - t['total_players'] - 1)         # places still to fill after this one
    keep = need * max(30, min(60, t['budget'] // (need + 1)))
    if t['total_players'] < low:
        value = max(value, player['base_price'])       # a short squad always takes a fair base price
    share = 0.30 if places > 4 else 0.55
    ceiling = min(t['budget'] - keep, max(player['base_price'], int(t['budget'] * share)), 2700)     # about the real IPL record
    return int(max(0, min(value, ceiling)))


def ai_get_ctx(gs, team):
    cache = gs.setdefault('_war_ctx', {})
    if team not in cache:
        cache[team] = ai_build_ctx(gs, team, gs['current_player'])
        cache[team]['market'] = market_limit(gs, team, gs['current_player'], cache[team]['priority'])
    return cache[team]


def ai_dynamic_ceiling(ctx, war):
    """Current maximum this franchise will pay: grows when repeatedly challenged, shrinks with fatigue."""
    team, prof = ctx['team'], ctx['prof']
    ceiling = ctx['ceiling_base']
    spare = ctx['ceiling_max'] - ctx['ceiling_base']
    challenged = war['challenged'].get(team, 0)
    if spare > 0 and challenged > 0 and ctx['stretch_cap'] > 0:
        unlock = min(1.0, challenged * prof['challenge'] / ctx['stretch_cap'])
        ceiling += spare * unlock                                # being challenged raises willingness
    fatigue = max(0.90, 1.0 - prof['fatigue'] * war['bids'].get(team, 0))
    cooling = 1.0 if war['flips'] <= 24 else max(0.88, 1.0 - 0.010 * (war['flips'] - 24))
    return min(ceiling * fatigue * cooling, ctx['hard_cap'])


def ai_team_wants_to_bid(gs, ctx, war, next_bid, opening, remaining, total):
    """One-shot decision (made once per team per accepted bid). Returns True/False."""
    prof, pr = ctx['prof'], ctx['priority']
    t = gs['teams'][ctx['team']]
    wanted = ai_dynamic_ceiling(ctx, war) > 0 or t['total_players'] < squad_limits(gs.get('auction_mode'))[0]
    if not wanted:
        return False
    # Being outbid can stretch an owner a little beyond the market limit, but never chase low-priority lots blindly.
    ceiling = ctx['market'] * (1.0 + min(0.12, 0.03 * war['challenged'].get(ctx['team'], 0)))
    if pr == 'low' and ctx['ceiling_base'] > 0 and next_bid > ctx['ceiling_base'] * 1.15 and t['total_players'] >= squad_limits(gs.get('auction_mode'))[0]:
        return False
    if next_bid > ceiling:                                       # price exceeded my calculated value
        return False
    if opening:
        p = {'essential': .99, 'high': .96, 'normal': .90, 'low': .62}[pr]
        if ctx['spoiler']:
            p = 0.30
        return random.random() < p

    frac = next_bid / max(ceiling, 1.0)
    # (rare) walk-away right at the ceiling only - fearless AI does not quit early
    if frac >= 0.93 and pr != 'essential':
        if random.random() < prof['withdraw'] * (1.0 + (frac - 0.93) * 8.0):
            gs.setdefault('_ai_withdrawn', set()).add(ctx['team'])
            return False

    p = 0.62 + 0.30 * prof['war']
    p += {'essential': .12, 'high': .07, 'normal': 0.0, 'low': -.12}[pr]
    if ctx['spoiler']:
        p = 0.40
    challenged = war['challenged'].get(ctx['team'], 0)
    if challenged:
        p += min(0.20, 0.06 * challenged)                        # pride: I was just outbid
    # Rival table-read: if leading rival desperately needs this role and has purse, push 1-2 increments
    leader = gs.get('current_bidder')
    if leader and leader != ctx['team'] and (prof['spoiler'] or prof['war'] >= 0.80):
        cur_p = gs.get('current_player') or {}
        l_role = cur_p.get('role', '')
        if l_role and l_role in _sa(gs, leader).get('critical_gaps', ()) and gs['teams'].get(leader, {}).get('budget', 0) > next_bid * 2.5:
            if next_bid < ctx['hard_cap'] * 0.85:
                p += 0.08
    if gs.get('ai_difficulty') == 'casual':
        p *= 0.85
    elif gs.get('ai_difficulty') == 'cutthroat':
        p += 0.06
    if frac > 0.85:
        p *= 1.0 - 0.25 * ((frac - 0.85) / 0.15)                 # price near my limit
    if remaining <= 0.35 * total:
        p += 0.10                                                # last-second drama
    return random.random() < max(0.12, min(0.98, p))


# ─── AI TURN-TAKING ───────────────────────────────────────────────────────────
def ai_build_plan(gs, holder, now):
    """After every accepted bid each interested AI franchise gets ONE reaction time."""
    total = int(holder.get('bid_timer_seconds', 10))
    remaining = timer_remaining(holder)
    scale = 0.55 if total <= 5 else 0.85
    leader = gs.get('current_bidder')
    war = gs.setdefault('_war', _new_war_state())
    withdrawn = gs.setdefault('_ai_withdrawn', set())
    plan = {"epoch": gs.get('_bid_event_id', 0), "teams": {}, "fallback_done": False}
    for team in gs['teams']:
        if team == leader or team in withdrawn or not _is_ai_controlled_team(gs, team):
            continue
        ctx = ai_get_ctx(gs, team)
        if not ctx['interested']:
            continue
        prof = ctx['prof']
        lo, hi = prof['react']
        delay = max(0.25, random.uniform(lo, hi) * scale)
        power = False
        if (leader and ctx['priority'] in ('high', 'essential') and war['flips'] >= 1
                and team not in war['power_used'] and random.random() < prof['power']):
            delay, power = random.uniform(0.10, 0.28), True      # instant surprise counter-bid
        if prof['sniper'] and ctx['priority'] != 'essential' and not power:
            delay = max(delay, remaining * random.uniform(0.25, 0.45))   # snipes, but no longer waits half the clock
        delay = min(delay, max(0.2, remaining - 0.9))            # always acts before the clock expires
        plan["teams"][team] = {"ready_at": now + delay, "decided": None, "power": power}
    return plan


def ai_bidding_step_locked(gs, holder, now=None):
    """
    Run at most ONE AI bid. Caller holds the locks. Returns the accepted-bid payload or None.
    Goes through apply_bid_locked(), i.e. exactly the same validation as a human bid.
    """
    player = gs.get('current_player')
    if not player or holder is None or gs.get('rtm_in_progress'):
        return None
    if holder.get('paused') or not holder.get('timer_running'):
        return None
    remaining = timer_remaining(holder)
    if remaining <= 0:
        return None
    now = now if now is not None else time.monotonic()
    total = int(holder.get('bid_timer_seconds', 10))

    plan = gs.get('_ai_plan')
    if not plan or plan['epoch'] != gs.get('_bid_event_id', 0):
        plan = gs['_ai_plan'] = ai_build_plan(gs, holder, now)

    war = gs.setdefault('_war', _new_war_state())
    opening = gs.get('current_bidder') is None
    next_bid = next_bid_amount(gs)
    ready = []
    for team, ent in plan['teams'].items():
        if ent['ready_at'] > now and not TIMER_BYPASS:
            continue
        if ent['decided'] is None:
            if (team == gs.get('current_bidder') or team in gs.get('_ai_withdrawn', set())
                    or not _is_ai_controlled_team(gs, team)
                    or validate_bid_rules(gs, team, player, next_bid) is not None):
                ent['decided'] = False
            else:
                ent['decided'] = ai_team_wants_to_bid(gs, ai_get_ctx(gs, team), war, next_bid, opening, remaining, total)
        if ent['decided']:
            ready.append((ent['ready_at'], team))

    if ready:
        ready.sort()
        team = ready[0][1]
        ok, res, _ = apply_bid_locked(gs, holder, team, 'ai', power=plan['teams'][team]['power'])
        if ok:
            return res
        plan['teams'][team]['decided'] = False
        return None

    # Squad-completion fallback (legacy behaviour): nobody opened, a team still short of 18 steps in late.
    if opening and not plan['fallback_done'] and remaining <= 0.5 * total:
        plan['fallback_done'] = True
        needy = [t for t in gs['teams']
                 if _is_ai_controlled_team(gs, t) and gs['teams'][t]['total_players'] < squad_limits()[0]
                 and t != gs.get('rtm_eligible_team')
                 and validate_bid_rules(gs, t, player, next_bid) is None]
        needy.sort(key=lambda t: gs['teams'][t]['total_players'])
        for team in needy:
            ok, res, _ = apply_bid_locked(gs, holder, team, 'ai')
            if ok:
                return res
    return None


# ─── ROUTES (ALL ORIGINAL ROUTES PRESERVED) ───────────────────────────────────

@app.route('/')
def index():
    return render_template('index.html',
                           teams=game_state['teams'],
                           team_colors=ALL_TEAM_COLORS)

@app.route('/sw.js')
def service_worker():
    resp = send_from_directory(app.static_folder, 'sw.js', mimetype='application/javascript')
    resp.headers['Service-Worker-Allowed'] = '/'
    resp.headers['Cache-Control'] = 'no-cache'
    return resp

@app.route('/manifest.webmanifest')
def web_manifest():
    return send_from_directory(app.static_folder, 'manifest.webmanifest', mimetype='application/manifest+json')

@app.route('/api/init', methods=['GET'])
def api_init():
    return jsonify({
        "teams": {k: {
            "budget": v["budget"],
            "overseas_count": v["overseas_count"],
            "total_players": v["total_players"],
            "squad": v["squad"],
            "colors": v["colors"],
        } for k, v in game_state['teams'].items()},
        "team_colors": ALL_TEAM_COLORS,
        "total_players_pool": len(game_state['players_pool']),
    })

@app.route('/api/set_team', methods=['POST'])
def set_team():
    data = request.json
    game_state['user_team'] = data['team']
    return jsonify({"status": "ok", "team": data['team']})

@app.route('/api/set_ai_difficulty', methods=['POST'])
def set_ai_difficulty():
    data = request.json or {}
    diff = str(data.get('difficulty') or 'realistic').lower()
    if diff not in ('casual', 'realistic', 'cutthroat'):
        return jsonify({"status": "fail", "msg": "Invalid difficulty"}), 400
    gs = game_state
    rid = (request.headers.get('X-Room-Id') or '').strip().upper()
    if rid and rid in rooms:
        gs = rooms[rid]['game_state']
    gs['ai_difficulty'] = diff
    return jsonify({"status": "ok", "difficulty": diff})

def _prefetch_next_valuation(gs, next_p):
    if not next_p or client is None:
        return
    name = next_p.get('name')
    if not name:
        return
    def _worker():
        try:
            vals = generate_ai_valuations(next_p)
            gs.setdefault('_prefetched_valuations', {})[name] = vals
        except Exception:
            pass
    threading.Thread(target=_worker, daemon=True).start()

@app.route('/api/start_player', methods=['POST'])
def start_player():
    # Let the SOLD / UNSOLD card stay on screen for its full 3.5 s before the next player is brought out.
    _since = time.monotonic() - game_state.get('_last_sale_ts', -1e9)
    if not TIMER_BYPASS and 0 <= _since < SALE_DISPLAY_MS / 1000.0:
        time.sleep(SALE_DISPLAY_MS / 1000.0 - _since)
    if game_state.get('auction_mode') in RETENTION_MODES and game_state.get('phase') == 'retention':
        return jsonify({"status": "fail", "msg": "Cannot start auction while Mini retention is in progress"}), 409
    # Never open a second player while one is still on the block (live bidding, or an RTM decision pending).
    if game_state.get('current_player'):
        return jsonify({"status": "busy", "msg": "A player is already on the block"}), 409
    # Check if main pool is empty
    game_state['last_result'] = None
    game_state['_passed_teams'] = set()
    if not game_state['players_pool']:
        # Main sets are done -> Accelerated Round 1 (all main-phase unsold, ordered BA/AL/WK/FA/SP)
        _raw = [p for p in game_state['additional_set'] if not p.get('_accel_pass')]
        if _raw and game_state.get('auction_mode') != 'legends':
            _rest = [p for p in game_state['additional_set'] if p.get('_accel_pass')]
            game_state['additional_set'] = build_accelerated_queue(_raw, 1) + _rest
        # Try additional set (unsold players)
        if game_state['additional_set']:
            player = game_state['additional_set'].pop(0)
            game_state['current_player'] = player
            game_state['current_bid'] = player['base_price']
            game_state['current_bidder'] = None
            game_state['user_passed'] = False
            game_state['_prev_bidder'] = None  # Reset bidding battle state
            game_state['_battle_stall_rounds'] = 0
            game_state['_ai_withdrawn'] = set()
            game_state['_ai_bid_interest'] = set()
            game_state['_current_timer_secs'] = int(game_state.get('bid_timer_seconds', 10))
            game_state['round_num'] += 1
            game_state['auction_started'] = True
        else:
            # Auction complete
            return jsonify({"status": "game_over", "sold": game_state['total_sold'], "unsold": game_state['total_unsold']})
    else:
        player = game_state['players_pool'].pop(0)
        game_state['current_player'] = player
        game_state['current_bid'] = player['base_price']
        game_state['current_bidder'] = None
        game_state['user_passed'] = False
        game_state['_prev_bidder'] = None  # Reset bidding battle state
        game_state['_battle_stall_rounds'] = 0
        game_state['_ai_withdrawn'] = set()
        game_state['round_num'] += 1
        game_state['auction_started'] = True

    # Generate AI valuations via full intelligence engine (use pre-fetched if ready)
    pref = (game_state.get('_prefetched_valuations') or {}).pop(player.get('name'), None)
    game_state['ai_valuations'] = pref if pref else generate_ai_valuations(player)
    if game_state.get('players_pool'):
        _prefetch_next_valuation(game_state, game_state['players_pool'][0])
    
    # Check RTM eligibility
    rtm_eligible_team = None
    rtm_cards_available = 0
    last_team_clean = (player.get('stats', {}).get('last_team') or '').strip()
    if last_team_clean and last_team_clean in game_state['teams']:
        rtm_cards = game_state['rtm_cards_available'].get(last_team_clean, 0)
        if rtm_allowed(game_state, last_team_clean, player):
            rtm_eligible_team = last_team_clean
            rtm_cards_available = rtm_cards
    
    # Bidding stage begins NOW: reset war/AI state and start the authoritative countdown.
    holder = _holder_for_request()
    with _Crit():
        ai_prepare_player(game_state)
        timer_arm(holder)
        timer_info = timer_snapshot(holder)

    return jsonify({
        "status": "active",
        "timer": timer_info,
        "player": player,
        "base_price": player['base_price'],
        "rtm_eligible_team": rtm_eligible_team,
        "rtm_cards_available": rtm_cards_available,
        "teams": {k: {
            "budget": v["budget"],
            "overseas_count": v["overseas_count"],
            "total_players": v["total_players"],
            "squad": v["squad"],
            "colors": v["colors"],
        } for k, v in game_state['teams'].items()},
        "players_remaining": len(game_state['players_pool']),
        "round_num": game_state['round_num'],
        "ai_valuations_summary": {k: v for k, v in game_state['ai_valuations'].items()},
    })

@app.route('/api/place_bid', methods=['POST'])
def place_bid():
    room_id = request.headers.get('X-Room-Id') or request.args.get('room_id')
    sid = request.headers.get('X-Participant-Id')
    with _Crit():
        team = None
        holder = _holder_for_request()
        if room_id:
            room = rooms.get(room_id)
            holder = room
            if room and sid in room['participants']:
                team = room['participants'][sid].get('team')
            # Multiplayer: the team comes ONLY from the server-side participant record (never a client header)
            if not team:
                return jsonify({"status": "fail", "msg": "You are not seated as an owner in this room (reconnect or pick a franchise)"}), 403
            if not is_human_team(game_state, team):
                return jsonify({"status": "fail", "msg": f"{team} is not a human-controlled team"}), 403
        else:
            team = request.headers.get('X-Team') or game_state['user_team']
        if team not in game_state['teams']:
            return jsonify({"status": "fail", "msg": "Invalid team selected"})
        if room_id and team in game_state.get('_passed_teams', set()):
            return jsonify({"status": "fail", "msg": f"{team} has passed on this player"})

        ok, result, code = apply_bid_locked(game_state, holder, team, 'human')
        if not ok:
            return jsonify({"status": "fail", "msg": result, "timer": timer_snapshot(holder)}), code
        return jsonify({"status": "success", "bid": result['bid'], "bidder": result['bidder'],
                        "event_id": result['event_id'], "war": result['war'],
                        "timer": timer_snapshot(holder)})

@app.route('/api/user_pass', methods=['POST'])
def user_pass():
    room_id = request.headers.get('X-Room-Id') or request.args.get('room_id')
    if room_id:
        sid = request.headers.get('X-Participant-Id')
        with rooms_lock:
            room = rooms.get(room_id)
            team = room['participants'].get(sid, {}).get('team') if room else None
        if not team:
            return jsonify({"status": "fail", "msg": "Not an owner in this room"}), 403
        game_state.setdefault('_passed_teams', set()).add(team)
    else:
        game_state['user_passed'] = True
    return jsonify({"status": "ok"})

@app.route('/api/poll', methods=['POST'])
def poll_auction():
    """
    Single-player heartbeat (multiplayer rooms are driven by the server timer loop instead).
    Runs one AI decision step through the shared engine and reports the server-side timer,
    so the browser only ever DISPLAYS the countdown. When the server says "expired" the
    client asks /api/finalize, which re-checks the deadline itself.
    """
    holder = _holder_for_request()
    with _Crit():
        gs = game_state
        if not gs['current_player']:
            return jsonify({"action": "wait", "timer": timer_snapshot(holder)})
        if gs.get('rtm_in_progress'):
            return jsonify({"action": "wait", "timer": timer_snapshot(holder)})
        if holder.get('timer_running') and not holder.get('paused') and timer_remaining(holder) <= 0:
            return jsonify({"action": "expired", "timer": timer_snapshot(holder)})
        res = ai_bidding_step_locked(gs, holder)
        snap = timer_snapshot(holder)
        if not res:
            return jsonify({"action": "wait", "timer": snap})
        winner, amount = res['bidder'], res['bid']
        user_next = amount + get_increment(amount)
        if gs.get('_is_multiplayer_room'):
            passed = gs.get('_passed_teams', set())
            user_can_bid = any(
                t != winner and t not in passed and user_next <= gs['teams'][t]['budget']
                for t in get_human_teams(gs)
            )
        else:
            user_can_bid = (user_next <= gs['teams'][gs['user_team']]['budget'] and not gs['user_passed'])
        return jsonify({
            "action": "bid",
            "team": winner,
            "amount": amount,
            "team_color": ALL_TEAM_COLORS.get(winner, {}).get("primary", "#fff"),
            "user_can_counter": user_can_bid,
            "is_ai": True,
            "power": res['power'],
            "event_id": res['event_id'],
            "war": res['war'],
            "timer": snap,
        })


@app.route('/api/timer', methods=['GET'])
def api_timer():
    """Resync endpoint: the authoritative countdown for the solo game or the addressed room."""
    holder = _holder_for_request()
    with _Crit():
        return jsonify(timer_snapshot(holder))

@app.route('/api/finalize', methods=['POST'])
def finalize_player():
    """
    Finalize the current player. The SERVER decides when this is allowed: while the countdown is
    still running the request is refused, so no browser can end a player early. Calls are
    serialized and idempotent (a second call finds no active player).
    """
    holder = _holder_for_request()
    with _Crit():
        gs = game_state
        if gs.get('current_player') and not gs.get('rtm_in_progress') and holder is not None:
            if not TIMER_BYPASS and holder.get('timer_running') and timer_remaining(holder) > 0.05:
                return jsonify({"status": "wait", "msg": "Bidding timer is still running",
                                "timer": timer_snapshot(holder)}), 409
        resp = _finalize_core()
        timer_stop(holder)
        return resp


def _complete_rtm_sale(gs, winner, price, status_type):
    """Finalize an RTM or RTM-counter sale: update team, total_sold, card, history, and reset lot state."""
    player = gs['current_player']
    gs['rtm_in_progress'] = False
    gs['rtm_eligible_team'] = None

    t = gs['teams'][winner]
    is_os = is_player_overseas_for(gs, winner, player)
    t['budget'] -= price
    t['total_players'] += 1
    if is_os:
        t['overseas_count'] += 1
    t['squad'].append({
        "name": player['name'],
        "price": price,
        "role": player.get('role', 'Batter'),
        "is_overseas": is_os,
        "country": player.get('country', 'India'),
        "bat_style": player.get('bat_style', ''),
        "bowl_style": player.get('bowl_style', ''),
    })
    gs['total_sold'] += 1

    create_player_card(player, winner, price, status_type)
    gs['sold_history'].insert(0, {
        "name": player['name'],
        "role": player.get('role', 'Batter'),
        "team": winner,
        "price": price,
        "is_overseas": bool(player.get('is_overseas')),
        "country": player.get('country', 'India'),
        "status": status_type,
        "color": ALL_TEAM_COLORS.get(winner, {}).get("primary", "#666"),
        "player": player,
    })
    gs['last_result'] = {
        "result_status": status_type,
        "winner": winner,
        "price": price,
        "player_name": player['name'],
        "round_num": gs.get('round_num', 0),
    }

    gs['current_player'] = None
    gs['current_bidder'] = None
    gs['current_bid'] = 0
    gs['user_passed'] = False


def _finalize_core():
    winner = game_state['current_bidder']
    price  = game_state['current_bid']
    player = game_state['current_player']
    
    # Safety check if player is None
    if not player:
        return jsonify({
            "status": "error",
            "msg": "No player to finalize",
            "teams": {k: {
                "budget":         v["budget"],
                "overseas_count": v["overseas_count"],
                "total_players":  v["total_players"],
                "squad":          v["squad"],
                "colors":         v["colors"],
            } for k, v in game_state['teams'].items()},
            "history":           game_state['sold_history'][:20],
            "players_remaining": len(game_state['players_pool']),
        })
    
    # Check RTM eligibility
    rtm_eligible_team = game_state.get('rtm_eligible_team')
    rtm_cards = game_state.get('rtm_cards_available', {}).get(rtm_eligible_team, 0) if rtm_eligible_team else 0
    
    # If RTM is applicable and there's a winning bid
    if winner and rtm_eligible_team and rtm_allowed(game_state, rtm_eligible_team, player):
        # RTM team has the option to match
        t_rtm = game_state['teams'].get(rtm_eligible_team)
        if t_rtm and t_rtm['budget'] >= price:
            # Can afford - trigger RTM flow
            game_state['rtm_in_progress'] = True
            game_state['rtm_highest_bidder'] = winner
            game_state['rtm_highest_bid'] = price
            
            # Check if RTM team is human or AI (supports all human owners in multiplayer)
            is_rtm_user_team = is_human_team(game_state, rtm_eligible_team)
            
            if is_rtm_user_team:
                # User is RTM team - show UI for user to decide match/raise/pass
                return jsonify({
                    "status": "rtm_pending",
                    "rtm_team": rtm_eligible_team,
                    "is_user_rtm": True,
                    "rtm_cards_left": rtm_cards,
                    "highest_bidder": winner,
                    "highest_bid": price,
                    "player_name": player['name'],
                    "can_afford": True,
                    "msg": f"🎯 You have RTM! Match at ₹{price}L, raise higher, or pass?",
                })
            else:
                # AI is RTM team - will auto-decide
                return jsonify({
                    "status": "rtm_ai_pending",
                    "rtm_team": rtm_eligible_team,
                    "is_user_rtm": False,
                    "rtm_cards_left": rtm_cards,
                    "highest_bidder": winner,
                    "highest_bid": price,
                    "player_name": player['name'],
                    "msg": f"🤖 {rtm_eligible_team} is evaluating RTM... (auto-deciding)",
                    "teams": {k: {
                        "budget": v["budget"],
                        "overseas_count": v["overseas_count"],
                        "total_players": v["total_players"],
                        "squad": v["squad"],
                        "colors": v["colors"],
                    } for k, v in game_state['teams'].items()},
                })
    
    # No RTM or RTM not triggered - proceed with normal finalization
    if winner:
        t = game_state['teams'][winner]
        is_os = is_player_overseas_for(game_state, winner, player)
        t['budget']       -= price
        t['total_players'] += 1
        if is_os:
            t['overseas_count'] += 1
        t['squad'].append({
            "name":        player['name'],
            "price":       price,
            "role":        player.get('role', 'Batter'),
            "is_overseas": is_os,
            "country":     player.get('country', 'India'),
            "bat_style":   player.get('bat_style',''),
            "bowl_style":  player.get('bowl_style',''),
        })
        game_state['total_sold'] += 1
        msg    = f"SOLD to {winner} for {fmt_cr(price)}"
        status = "sold"
    else:
        # UNSOLD - real IPL flow: unsold players return in Accelerated Round 1, then Accelerated Round 2.
        game_state['total_unsold'] += 1
        game_state['unsold_players'].append(player)
        if game_state.get('auction_mode') == 'legends':
            # Legends: one second chance only, so the auction can finish.
            if not player.get('_reoffered'):
                game_state['additional_set'].append(dict(player, _reoffered=True))
        else:
            _ap = int(player.get('_accel_pass') or 0)
            if _ap == 0:
                # Main-phase unsold wait here; start_player turns them into Accelerated Round 1.
                game_state['additional_set'].append(player)
            elif _ap < ACCELERATED_MAX_ROUNDS:
                # Round-1 unsold queue behind the remaining accelerated players -> they form Round 2.
                _next = dict(player, set=f"Accelerated {_ap + 1}", set_no=1000 + _ap + 1, _accel_pass=_ap + 1,
                             orig_set=player.get('orig_set') or player.get('set'))
                game_state['additional_set'].append(_next)
        msg    = "UNSOLD"
        status = "unsold"
    
    # Create player card for auction log
    create_player_card(player, winner, price, status)
    
    history_entry = {
        "name":        player['name'],
        "role":        player.get('role', 'Batter'),
        "team":        winner or "UNSOLD",
        "price":       price if winner else 0,
        "is_overseas": bool(player.get('is_overseas')),
        "country":     player.get('country', 'India'),
        "status":      status,
        "color":       ALL_TEAM_COLORS.get(winner, {}).get("primary", "#666") if winner else "#666",
        "player":      player,
    }
    game_state['sold_history'].insert(0, history_entry)
    game_state['last_result'] = {
        "result_status": status,
        "winner": winner,
        "price": price if winner else 0,
        "player_name": player['name'],
        "round_num": game_state.get('round_num', 0),
    }
    
    # Reset bidding state for next player
    game_state['current_player'] = None
    game_state['current_bidder'] = None
    game_state['current_bid'] = 0
    game_state['user_passed'] = False
    game_state['rtm_eligible_team'] = None
    
    return jsonify({
        "status":          "completed",
        "result_status":   status,
        "msg":             msg,
        "winner":          winner,
        "price":           price,
        "teams": {k: {
            "budget":         v["budget"],
            "overseas_count": v["overseas_count"],
            "total_players":  v["total_players"],
            "squad":          v["squad"],  # Include squad for auto-update
            "colors":         v["colors"],
        } for k, v in game_state['teams'].items()},
        "history":           game_state['sold_history'][:20],
        "players_remaining": len(game_state['players_pool']),
        "additional_set_count": len(game_state.get('additional_set', [])),
    })

@app.route('/api/rtm_exercise', methods=['POST'])
def rtm_exercise():
    """RTM team decides whether to use RTM card or pass"""
    data = request.get_json() or {}
    use_rtm = data.get('use_rtm', False)
    room_id = request.headers.get('X-Room-Id') or request.args.get('room_id')
    sid = request.headers.get('X-Participant-Id')

    with _Crit():
        rtm_team = game_state.get('rtm_eligible_team')
        if not rtm_team or not game_state.get('rtm_in_progress'):
            return jsonify({"status": "error", "msg": "No RTM in progress"}), 400

        # Only allow if caller controls the RTM team
        if room_id:
            room = rooms.get(room_id)
            actor_team = room['participants'].get(sid, {}).get('team') if room and sid else None
            if not actor_team or actor_team != rtm_team or not is_human_team(game_state, rtm_team):
                return jsonify({"status": "error", "msg": "Only RTM team can exercise RTM"}), 403
        elif not is_human_team(game_state, rtm_team):
            return jsonify({"status": "error", "msg": "Only RTM team can exercise RTM"}), 400

        highest_bidder = game_state.get('rtm_highest_bidder')
        highest_bid = game_state.get('rtm_highest_bid', 0)

        if use_rtm:
            # RTM team uses the card (legacy: consumed now; mega: consumed only when RTM completes)
            _rtm_cards_left = begin_rtm_use(game_state, rtm_team)

            # RTM team can decide to raise or just match
            rtm_raise_price = data.get('rtm_raise_price', highest_bid)  # Default: match current price
            if rtm_raise_price < highest_bid:
                rtm_raise_price = highest_bid  # Can't lower the price

            t_rtm = game_state['teams'][rtm_team]
            if rtm_raise_price > t_rtm['budget']:
                return jsonify({"status": "error", "msg": f"RTM raise price ₹{rtm_raise_price}L exceeds your budget ₹{t_rtm['budget']}L"}), 400

            blocked = marquee_error(game_state, game_state.get('rtm_eligible_team'), rtm_raise_price)
            if blocked:
                return jsonify({"status": "error", "msg": blocked}), 400

            # Check budget reserve
            slots_to_18 = max(0, squad_limits()[0] - t_rtm['total_players'])
            _reserve_mult = 30
            min_reserve = slots_to_18 * _reserve_mult
            if t_rtm['budget'] - rtm_raise_price < min_reserve:
                return jsonify({"status": "error", "msg": f"RTM raise would compromise squad completion. Need ₹{min_reserve}L reserved."}), 400

            # Update the bid to RTM team's raise price
            game_state['rtm_highest_bid'] = rtm_raise_price

            return jsonify({
                "status": "rtm_used",
                "rtm_team": rtm_team,
                "msg": f"{rtm_team} used RTM card and {'raised to' if rtm_raise_price > highest_bid else 'matched'} ₹{rtm_raise_price}L!",
                "highest_bidder": highest_bidder,
                "current_price": rtm_raise_price,
                "rtm_cards_left": _rtm_cards_left,
                "awaiting_counter": True,  # Highest bidder now decides if they counter-raise
                "teams": {k: {
                    "budget": v["budget"],
                    "overseas_count": v["overseas_count"],
                    "total_players": v["total_players"],
                    "squad": v["squad"],
                    "colors": v["colors"],
                } for k, v in game_state['teams'].items()},
            })
        else:
            # RTM team passes - player goes to highest bidder
            _complete_rtm_sale(game_state, highest_bidder, highest_bid, "sold")
            return jsonify({
                "status": "rtm_passed",
                "msg": f"{rtm_team} passed on RTM",
                "winner": highest_bidder,
                "price": highest_bid,
                "teams": {k: {
                    "budget": v["budget"],
                    "overseas_count": v["overseas_count"],
                    "total_players": v["total_players"],
                    "squad": v["squad"],
                    "colors": v["colors"],
                } for k, v in game_state['teams'].items()},
                "history": game_state['sold_history'][:20],
                "players_remaining": len(game_state['players_pool']),
            })

@app.route('/api/rtm_increment', methods=['POST'])
def rtm_increment():
    """Highest bidder decides whether to raise bid after RTM is used"""
    data = request.get_json() or {}
    raise_bid = data.get('raise_bid', False)
    try:
        new_price = int(data.get('new_price', 0) or 0)
    except (TypeError, ValueError):
        return jsonify({"status": "error", "msg": "Invalid counter-bid price"}), 400

    with _Crit():
        if not game_state.get('rtm_in_progress'):
            return jsonify({"status": "error", "msg": "No RTM in progress"}), 400

        rtm_team = game_state.get('rtm_eligible_team')
        highest_bidder = game_state.get('rtm_highest_bidder')
        current_price = game_state.get('rtm_highest_bid', 0)

        if raise_bid and new_price > current_price:
            t_bidder = game_state['teams'][highest_bidder]
            if new_price > t_bidder['budget']:
                return jsonify({"status": "error", "msg": f"Counter-bid exceeds {highest_bidder} budget"}), 400
            if not keeps_squad_viable(game_state, highest_bidder, new_price):
                return jsonify({"status": "error", "msg": "Counter-bid would compromise squad completion reserve"}), 400
            blocked = marquee_error(game_state, highest_bidder, new_price)
            if blocked:
                return jsonify({"status": "error", "msg": blocked}), 400
            # Bidder raises - RTM team gets final chance to match
            game_state['rtm_highest_bid'] = new_price
            game_state['current_bid'] = new_price

            # Check if RTM team can afford the new price
            t_rtm = game_state['teams'][rtm_team]
            can_afford = t_rtm['budget'] >= new_price

            return jsonify({
                "status": "bid_raised",
                "msg": f"{highest_bidder} raised bid to ₹{new_price}L",
                "new_price": new_price,
                "rtm_team": rtm_team,
                "highest_bidder": highest_bidder,
                "can_rtm_afford": can_afford,
                "awaiting_final_rtm": True,
                "teams": {k: {
                    "budget": v["budget"],
                    "overseas_count": v["overseas_count"],
                    "total_players": v["total_players"],
                    "squad": v["squad"],
                    "colors": v["colors"],
                } for k, v in game_state['teams'].items()},
            })
        else:
            # Bidder doesn't raise - player goes to RTM team at original price
            _complete_rtm_sale(game_state, rtm_team, current_price, "sold_rtm")
            return jsonify({
                "status": "rtm_success",
                "msg": f"{rtm_team} retained via RTM for ₹{current_price}L",
                "winner": rtm_team,
                "price": current_price,
                "teams": {k: {
                    "budget": v["budget"],
                    "overseas_count": v["overseas_count"],
                    "total_players": v["total_players"],
                    "squad": v["squad"],
                    "colors": v["colors"],
                } for k, v in game_state['teams'].items()},
                "history": game_state['sold_history'][:20],
                "players_remaining": len(game_state['players_pool']),
            })

@app.route('/api/rtm_final_match', methods=['POST'])
def rtm_final_match():
    """RTM team's final decision to match raised bid or pass"""
    data = request.get_json() or {}
    match_bid = data.get('match_bid', False)

    with _Crit():
        if not game_state.get('rtm_in_progress'):
            return jsonify({"status": "error", "msg": "No RTM in progress"}), 400

        rtm_team = game_state.get('rtm_eligible_team')
        highest_bidder = game_state.get('rtm_highest_bidder')
        final_price = game_state.get('rtm_highest_bid', 0)

        if match_bid:
            winner = rtm_team
            status_type = "sold_rtm"
            msg = f"{rtm_team} matched RTM for ₹{final_price}L!"
        else:
            winner = highest_bidder
            status_type = "sold"
            msg = f"{rtm_team} couldn't match - {highest_bidder} wins for ₹{final_price}L"

        _complete_rtm_sale(game_state, winner, final_price, status_type)
        return jsonify({
            "status": "completed",
            "msg": msg,
            "winner": winner,
            "price": final_price,
            "teams": {k: {
                "budget": v["budget"],
                "overseas_count": v["overseas_count"],
                "total_players": v["total_players"],
                "squad": v["squad"],
                "colors": v["colors"],
            } for k, v in game_state['teams'].items()},
            "history": game_state['sold_history'][:20],
            "players_remaining": len(game_state['players_pool']),
        })

@app.route('/api/rtm_ai_decide', methods=['POST'])
def rtm_ai_decide():
    """AI RTM team decides to use/pass RTM. If user is highest bidder, return decision point. If AI vs AI, return complete result."""
    if not game_state.get('rtm_in_progress'):
        return jsonify({"status": "error", "msg": "No RTM in progress"}), 400
    
    player = game_state['current_player']
    rtm_team = game_state.get('rtm_eligible_team')
    highest_bidder = game_state.get('rtm_highest_bidder')
    price = game_state.get('rtm_highest_bid', 0)
    
    t_rtm = game_state['teams'][rtm_team]
    
    # AI decision: Use RTM based on realistic factors (50-50 decision framework)
    use_rtm = False
    sa = analyse_squad(rtm_team)
    
    if t_rtm['budget'] >= price + get_increment(price) and keeps_squad_viable(game_state, rtm_team, price + get_increment(price)) and not marquee_error(game_state, rtm_team, price + get_increment(price)):
        needs_squad_completion = sa['total'] < squad_limits()[0]
        has_critical_gap = len(sa['critical_gaps']) > 0
        xi_fit = player_fits_xi_need(player, sa, rtm_team)
        
        if needs_squad_completion:
            use_rtm = True
        elif xi_fit > 0.7 and price <= sa['budget'] * 0.3:
            use_rtm = random.random() < 0.6
        elif has_critical_gap and price <= sa['budget_per_slot'] * 1.5:
            use_rtm = random.random() < 0.55
        elif sa['total'] < 8 and TEAM_STRATEGIES[rtm_team].get('bidding_style','').startswith('ultra') or 'aggressive' in TEAM_STRATEGIES[rtm_team].get('bidding_style',''):
            use_rtm = random.random() < 0.5
        else:
            use_rtm = random.random() < 0.25
    
    rtm_used = use_rtm
    
    # Check if highest bidder is human (supports all human owners in multiplayer)
    is_user_bidder = is_human_team(game_state, highest_bidder)
    
    if use_rtm:
        # RTM team deducts card
        rtm_cards_left = begin_rtm_use(game_state, rtm_team)
        
        # RTM team raises the price
        new_price = price + get_increment(price)
        game_state['rtm_highest_bid'] = new_price
        
        if is_user_bidder:
            # User needs to decide counter-raise - return decision point 
            # Frontend will show increment modal
            return jsonify({
                "status": "rtm_ai_used_awaiting_user",
                "rtm_team": rtm_team,
                "highest_bidder": highest_bidder,
                "rtm_raised_price": new_price,
                "original_price": price,
                "rtm_cards_left": rtm_cards_left,
                "msg": f"🎯 {rtm_team} used RTM and raised to ₹{new_price}L! Your decision needed.",
                "awaiting_user_counter": True
            })
        else:
            # AI vs AI - AI highest bidder decides to counter-raise or not
            t_bidder = game_state['teams'][highest_bidder]
            sa_bidder = analyse_squad(highest_bidder)
            
            bid_raised = False
            final_price = new_price
            counter_price = new_price  # Track for step display
            final_winner = rtm_team  # Default: RTM team wins
            
            # AI logic: Raise if budget allows and player is valuable
            if t_bidder['budget'] >= new_price + 100:
                slots_to_18_bidder = max(0, 18 - t_bidder['total_players'])
                min_reserve_bidder = slots_to_18_bidder * 100
                can_afford_raise = (t_bidder['budget'] - new_price - 100 >= min_reserve_bidder
                                    and not marquee_error(game_state, highest_bidder, new_price + get_increment(new_price)))
                
                if sa_bidder.get('budget_pressure') not in ['critical', 'high'] and can_afford_raise:
                    # Raise by 10-20% of current price
                    increment = max(50, int(new_price * 0.15))
                    increment = max(0, min(increment, 3000 - new_price))   # no runaway final raise
                    counter_price = new_price + increment
                    if counter_price <= t_bidder['budget'] and keeps_squad_viable(game_state, highest_bidder, counter_price):
                        bid_raised = True
                        final_price = counter_price
                        game_state['rtm_highest_bid'] = final_price
            
            if bid_raised:
                # AI highest bidder raised - now RTM team makes final decision
                if t_rtm['budget'] >= final_price and keeps_squad_viable(game_state, rtm_team, final_price):
                    # Match if still within budget and valuable
                    if final_price <= sa.get('budget_per_slot', 0) * 2.5:
                        # Match - RTM team wins
                        final_winner = rtm_team
                    else:
                        # Too expensive - let go
                        final_winner = highest_bidder
                else:
                    # Can't afford - highest bidder wins
                    final_winner = highest_bidder
            # else: RTM team wins at raised price
            
            # Build RTM steps for frontend animation
            rtm_steps = [{"text": f"<b>{rtm_team}</b> uses RTM → raises bid to <b>₹{new_price}L</b>", "color": "#FF6B35"}]
            if bid_raised:
                rtm_steps.append({"text": f"<b>{highest_bidder}</b> counter-bids to <b>₹{counter_price}L</b>", "color": "#3B82F6"})
                if final_winner == rtm_team:
                    rtm_steps.append({"text": f"<b>{rtm_team}</b> MATCHES — player retained via RTM at <b>₹{final_price}L</b>", "color": "#22C55E"})
                else:
                    rtm_steps.append({"text": f"<b>{rtm_team}</b> backs down — <b>{highest_bidder}</b> wins at <b>₹{final_price}L</b>", "color": "#EF4444"})
            else:
                rtm_steps.append({"text": f"<b>{highest_bidder}</b> passes — <b>{rtm_team}</b> wins via RTM at <b>₹{new_price}L</b>", "color": "#22C55E"})
            
            # Finalize the sale
            game_state['rtm_in_progress'] = False
            game_state['rtm_eligible_team'] = None
            
            t_winner = game_state['teams'][final_winner]
            t_winner['budget'] -= final_price
            t_winner['total_players'] += 1
            if player['is_overseas']:
                t_winner['overseas_count'] += 1
            t_winner['squad'].append({
                "name": player['name'],
                "price": final_price,
                "role": player['role'],
                "is_overseas": player['is_overseas'],
                "country": player['country'],
                "bat_style": player.get('bat_style',''),
                "bowl_style": player.get('bowl_style',''),
            })
            
            status_type = "sold_rtm" if final_winner == rtm_team else "sold"
            create_player_card(player, final_winner, final_price, status_type)
            game_state['sold_history'].insert(0, {
                "name": player['name'],
                "role": player['role'],
                "team": final_winner,
                "price": final_price,
                "is_overseas": player['is_overseas'],
                "country": player['country'],
                "status": status_type,
                "color": ALL_TEAM_COLORS.get(final_winner, {}).get("primary", "#666"),
                "player": player,
            })
            
            # Reset state
            game_state['current_player'] = None
            game_state['current_bidder'] = None
            game_state['current_bid'] = 0
            game_state['user_passed'] = False
            
            return jsonify({
                "status": "completed",
                "msg": f"{final_winner} wins for ₹{final_price}L",
                "winner": final_winner,
                "price": final_price,
                "rtm_steps": rtm_steps,
                "teams": {k: {
                    "budget": v["budget"],
                    "overseas_count": v["overseas_count"],
                    "total_players": v["total_players"],
                    "squad": v["squad"],
                    "colors": v["colors"],
                } for k, v in game_state['teams'].items()},
                "history": game_state['sold_history'][:20],
                "players_remaining": len(game_state['players_pool']),
            })
    else:
        # RTM team passes - highest bidder wins
        rtm_steps = [{"text": f"<b>{rtm_team}</b> passes RTM — <b>{highest_bidder}</b> wins at <b>₹{price}L</b>", "color": "#EF4444"}]
        
        game_state['rtm_in_progress'] = False
        game_state['rtm_eligible_team'] = None
        
        t_winner = game_state['teams'][highest_bidder]
        t_winner['budget'] -= price
        t_winner['total_players'] += 1
        if player['is_overseas']:
            t_winner['overseas_count'] += 1
        t_winner['squad'].append({
            "name": player['name'],
            "price": price,
            "role": player['role'],
            "is_overseas": player['is_overseas'],
            "country": player['country'],
            "bat_style": player.get('bat_style',''),
            "bowl_style": player.get('bowl_style',''),
        })
        
        create_player_card(player, highest_bidder, price, "sold")
        game_state['sold_history'].insert(0, {
            "name": player['name'],
            "role": player['role'],
            "team": highest_bidder,
            "price": price,
            "is_overseas": player['is_overseas'],
            "country": player['country'],
            "status": "sold",
            "color": ALL_TEAM_COLORS.get(highest_bidder, {}).get("primary", "#666"),
            "player": player,
        })
        
        # Reset state
        game_state['current_player'] = None
        game_state['current_bidder'] = None
        game_state['current_bid'] = 0
        game_state['user_passed'] = False
        
        return jsonify({
            "status": "completed",
            "msg": f"{rtm_team} passed on RTM",
            "winner": highest_bidder,
            "price": price,
            "rtm_steps": rtm_steps,
            "teams": {k: {
                "budget": v["budget"],
                "overseas_count": v["overseas_count"],
                "total_players": v["total_players"],
                "squad": v["squad"],
                "colors": v["colors"],
            } for k, v in game_state['teams'].items()},
            "history": game_state['sold_history'][:20],
            "players_remaining": len(game_state['players_pool']),
        })

@app.route('/api/rtm_ai_counter', methods=['POST'])
def rtm_ai_counter():
    """AI highest bidder decides whether to raise counter-bid"""
    if not game_state.get('rtm_in_progress'):
        return jsonify({"status": "error", "msg": "No RTM in progress"}), 400
    
    player = game_state['current_player']
    rtm_team = game_state.get('rtm_eligible_team')
    highest_bidder = game_state.get('rtm_highest_bidder')
    current_price = game_state.get('rtm_highest_bid', 0)
    
    t_bidder = game_state['teams'][highest_bidder]
    sa_bidder = analyse_squad(highest_bidder)
    
    raise_bid = False
    new_price = current_price
    
    # AI logic: Raise if budget allows and player is valuable
    if t_bidder['budget'] >= current_price + get_increment(current_price):
        if sa_bidder.get('budget_pressure') not in ['critical', 'high']:
            new_price = current_price + get_increment(current_price)
            if new_price <= t_bidder['budget']:
                raise_bid = True
    
    if raise_bid:
        game_state['rtm_highest_bid'] = new_price
        return jsonify({
            "status": "bid_raised",
            "msg": f"{highest_bidder} raised bid to ₹{new_price}L",
            "new_price": new_price,
            "rtm_team": rtm_team,
            "can_rtm_afford": game_state['teams'][rtm_team]['budget'] >= new_price,
            "awaiting_final_rtm": True
        })
    else:
        # Bidder doesn't raise - RTM team wins
        game_state['rtm_in_progress'] = False
        game_state['rtm_eligible_team'] = None
        
        t_rtm = game_state['teams'][rtm_team]
        t_rtm['budget'] -= current_price
        t_rtm['total_players'] += 1
        if player['is_overseas']:
            t_rtm['overseas_count'] += 1
        t_rtm['squad'].append({
            "name": player['name'],
            "price": current_price,
            "role": player['role'],
            "is_overseas": player['is_overseas'],
            "country": player['country'],
            "bat_style": player.get('bat_style',''),
            "bowl_style": player.get('bowl_style',''),
        })
        
        # Create player card
        create_player_card(player, rtm_team, current_price, "sold_rtm")
        
        game_state['sold_history'].insert(0, {
            "name": player['name'],
            "role": player['role'],
            "team": rtm_team,
            "price": current_price,
            "is_overseas": player['is_overseas'],
            "country": player['country'],
            "status": "sold_rtm",
            "color": ALL_TEAM_COLORS.get(rtm_team, {}).get("primary", "#666"),
            "player": player,
        })
        
        # Reset state
        game_state['current_player'] = None
        game_state['current_bidder'] = None
        game_state['current_bid'] = 0
        game_state['user_passed'] = False
        
        return jsonify({
            "status": "completed",
            "msg": f"{rtm_team} retained via RTM for ₹{current_price}L",
            "winner": rtm_team,
            "price": current_price,
            "teams": {k: {
                "budget": v["budget"],
                "overseas_count": v["overseas_count"],
                "total_players": v["total_players"],
                "squad": v["squad"],
                "colors": v["colors"],
            } for k, v in game_state['teams'].items()},
            "history": game_state['sold_history'][:20],
            "players_remaining": len(game_state['players_pool']),
        })

@app.route('/api/rtm_ai_final', methods=['POST'])
def rtm_ai_final():
    """AI RTM team makes final decision after counter-raise"""
    with _Crit():
        if not game_state.get('rtm_in_progress'):
            return jsonify({"status": "error", "msg": "No RTM in progress"}), 400

        rtm_team = game_state.get('rtm_eligible_team')
        highest_bidder = game_state.get('rtm_highest_bidder')
        final_price = game_state.get('rtm_highest_bid', 0)

        t_rtm = game_state['teams'][rtm_team]
        sa_rtm = analyse_squad(rtm_team)

        # AI decision: Match if affordable and within reasonable limit
        match_bid = False
        if t_rtm['budget'] >= final_price and keeps_squad_viable(game_state, rtm_team, final_price):
            if final_price <= sa_rtm.get('budget_per_slot', 0) * 2.5:
                match_bid = True

        winner = rtm_team if match_bid else highest_bidder
        status_type = "sold_rtm" if match_bid else "sold"
        msg = (f"{rtm_team} matched RTM for ₹{final_price}L!" if match_bid
               else f"{rtm_team} couldn't match - {highest_bidder} wins for ₹{final_price}L")
        _complete_rtm_sale(game_state, winner, final_price, status_type)
        return jsonify({
            "status": "completed",
            "msg": msg,
            "winner": winner,
            "price": final_price,
            "teams": {k: {
                "budget": v["budget"],
                "overseas_count": v["overseas_count"],
                "total_players": v["total_players"],
                "squad": v["squad"],
                "colors": v["colors"],
            } for k, v in game_state['teams'].items()},
            "history": game_state['sold_history'][:20],
            "players_remaining": len(game_state['players_pool']),
        })

@app.route('/api/team_squad/<team_name>', methods=['GET'])
def get_team_squad(team_name):
    if team_name not in game_state['teams']:
        return jsonify({"error": "Team not found"}), 404
    t = game_state['teams'][team_name]
    done = [tr for tr in game_state.get('trades', []) if tr.get('status') == 'accepted' and team_name in (tr['from_team'], tr['to_team'])]
    traded = []
    for tr in done:
        mine_out = _trade_names(tr, 'give') if tr['from_team'] == team_name else _trade_names(tr, 'receive')
        mine_in = _trade_names(tr, 'receive') if tr['from_team'] == team_name else _trade_names(tr, 'give')
        cash = int(tr.get('cash_amount') or 0)
        paid = cash if ((tr.get('cash_direction') == 'from_to') == (tr['from_team'] == team_name)) and cash else 0
        got = cash if cash and not paid else 0
        traded.append({"trade_id": tr['trade_id'], "with": tr['to_team'] if tr['from_team'] == team_name else tr['from_team'],
                       "sent": mine_out, "received": mine_in, "cash_paid": paid, "cash_received": got})
    return jsonify({
        "team":           team_name,
        "budget":         t['budget'],
        "squad":          t['squad'],
        "overseas_count": t['overseas_count'],
        "total_players":  t['total_players'],
        "colors":         t['colors'],
        "rtm_left":       int((game_state.get('rtm_cards_available') or {}).get(team_name, 0) or 0),
        "trades":         traded,
    })

@app.route('/api/reset', methods=['POST'])
def reset_game():
    holder = _holder_for_request()
    req = request.get_json(silent=True) or {}
    with _Crit():
        marquee = parse_marquee(req['marquee']) if 'marquee' in req else game_state.get('marquee_rules')
        resp = _reset_game_impl()
        ok = not isinstance(resp, tuple)
        if ok:
            for old in ('bracket', 'knockout_votes', 'knockout_result', 'post_auction_xi'):
                game_state.pop(old, None)
        if ok and marquee:
            game_state['marquee_rules'] = marquee
        if ok and 'rtm_limit' in req:
            _rl_mode = game_state.get('auction_mode', 'legacy')
            if _rl_mode in ('mega', 'mega_retain') or _rl_mode in INTL_MODES:
                _rl = parse_rtm_limit(req.get('rtm_limit'), default=(0 if _rl_mode in INTL_MODES else 4))
                game_state['rtm_max_cards'] = _rl
                if _rl_mode == 'mega' or _rl_mode in INTL_MODES:
                    game_state['rtm_cards_available'] = {t: _rl for t in game_state['teams']}
        if ok and holder is not None:
            holder['bid_timer_seconds'] = normalize_timer_choice(
                req.get('bid_timer_seconds'), default=int(holder.get('bid_timer_seconds', 10)))
            holder['paused'] = bool(holder.get('paused')) if not holder.get('is_solo') else False
            timer_stop(holder)
            ai_war_hard_reset(game_state)
        return resp


def _reset_game_impl():
    global PLAYERS_POOL_MASTER
    PLAYERS_POOL_MASTER              = load_players()
    _req = request.get_json(silent=True) or {}
    _cur_mode = game_state.get('auction_mode', 'legacy')
    _mode = _req.get('mode', _cur_mode)
    _raw_timer = _req.get('bid_timer_seconds')
    _timer_sec = int(_raw_timer) if str(_raw_timer).strip() in ('5', '10') else int(game_state.get('bid_timer_seconds', 10))
    if _mode not in AUCTION_MODES:
        return jsonify({"status": "fail", "msg": f"Unknown auction mode: {_mode}"}), 400
    if _mode != 'legacy' or _cur_mode != 'legacy':
        _fresh = create_fresh_game_state(_mode)
        _fresh['bid_timer_seconds'] = _timer_sec
        _fresh['_human_teams'] = set(game_state.get('_human_teams', set()))
        _fresh['user_team'] = game_state.get('user_team', _fresh['user_team'])
        if game_state.get('_is_multiplayer_room'):
            _fresh['_is_multiplayer_room'] = True
            if _mode in RETENTION_MODES:
                run_ai_retention(_fresh)
        game_state.clear()
        game_state.update(_fresh)
        return jsonify({"status": "reset_ok", "mode": _mode})
    game_state['teams']              = build_initial_teams()
    game_state['players_pool']       = list(PLAYERS_POOL_MASTER)
    game_state['current_player']     = None
    game_state['current_bid']        = 0
    game_state['current_bidder']     = None
    game_state['ai_valuations']      = {}
    game_state['sold_history']       = []
    game_state['unsold_players']     = []
    game_state['additional_set']     = []
    if not game_state.get('_is_multiplayer_room'):
        game_state['user_team']      = "RCB"
    game_state['user_passed']        = False
    game_state['_passed_teams']      = set()
    game_state['total_sold']         = 0
    game_state['total_unsold']       = 0
    game_state['auction_started']    = False
    game_state['round_num']          = 0
    game_state['bid_history']        = []
    game_state['rtm_cards_available']= dict(RTM_CARDS_INITIAL)
    game_state['rtm_in_progress']    = False
    game_state['rtm_eligible_team']  = None
    game_state['rtm_highest_bidder'] = None
    game_state['rtm_highest_bid']    = 0
    game_state['_disconnected_ai_teams'] = set()
    game_state['_fallback_ai_valuations'] = {}
    game_state['_ai_withdrawn'] = set()
    game_state['bid_timer_seconds'] = _timer_sec
    game_state['trades']             = []
    game_state['trade_seq']          = 0
    return jsonify({"status": "reset_ok"})


def _resolve_retention_actor(gs):
    """Resolve (is_host, actor_team, error_response) for retention endpoints."""
    room_id = request.headers.get('X-Room-Id') or request.args.get('room_id')
    if room_id:
        with rooms_lock:
            room = rooms.get(room_id)
            if not room:
                return False, None, (jsonify({"status": "fail", "msg": "Room not found"}), 404)
            sid = request.headers.get('X-Participant-Id')
            tok = (request.headers.get('X-Participant-Token') or '').strip()
            part = room['participants'].get(sid) if sid else None
            if not sid or not part:
                return False, None, (jsonify({"status": "fail", "msg": "Unauthorized participant"}), 403)
            expected_tok = part.get('participant_token')
            if expected_tok and (request.method != 'GET' or tok) and tok != expected_tok:
                return False, None, (jsonify({"status": "fail", "msg": "Participant authentication failed"}), 403)
            is_host = (sid == room['host_sid'])
            actor_team = part.get('team')
            return is_host, actor_team, None
    actor_team = request.headers.get('X-Team') or gs.get('user_team')
    return True, actor_team, None


@app.route('/api/retention/state', methods=['GET'])
def api_retention_state():
    if game_state.get('auction_mode') not in RETENTION_MODES:
        return jsonify({"status": "fail", "msg": "Retention is only available in mini auction mode"}), 400
    with retention_lock:
        retention = game_state.get('retention') or {}
        return jsonify({
            "status": "ok",
            "mode": game_state.get('auction_mode'),
            "max_retentions": game_state.get('retention', {}).get('max_retentions', MINI_MAX_RETENTIONS),
            "phase": game_state.get('phase', 'retention'),
            "finalized": bool(retention.get('finalized', False)),
            "human_teams": sorted(get_human_teams(game_state)),
            "summary": retention_summary(game_state),
        })


@app.route('/api/retention/limit', methods=['POST'])
def api_retention_limit():
    """Host sets how many players each franchise may retain (0-6)."""
    if game_state.get('auction_mode') not in RETENTION_MODES or game_state.get('phase') != 'retention':
        return jsonify({"status": "fail", "msg": "Retention is not open"}), 400
    is_host, _, err = _resolve_retention_actor(game_state)
    if err:
        return err
    if not is_host:
        return jsonify({"status": "fail", "msg": "Only the host can set the retention limit"}), 403
    limit = (request.get_json(silent=True) or {}).get('limit')
    if not isinstance(limit, int) or isinstance(limit, bool) or not 0 <= limit <= MINI_MAX_RETENTIONS:
        return jsonify({"status": "fail", "msg": "Limit must be a whole number from 0 to 6"}), 400
    with retention_lock:
        retention = game_state['retention']
        retention['max_retentions'] = limit
        # Everyone chooses again under the new limit.
        for t in game_state['teams']:
            retention['selections'][t], retention['confirmed'][t], retention['warnings'][t] = [], False, []
        run_ai_retention(game_state)
    return jsonify({"status": "ok", "max_retentions": limit, "summary": retention_summary(game_state)})


@app.route('/api/retention/select', methods=['POST'])
def api_retention_select():
    if game_state.get('auction_mode') not in RETENTION_MODES:
        return jsonify({"status": "fail", "msg": "Retention is only available in mini auction mode"}), 400
    if game_state.get('phase') != 'retention':
        return jsonify({"status": "fail", "msg": "Retention phase has already ended"}), 400

    is_host, actor_team, err = _resolve_retention_actor(game_state)
    if err:
        return err

    data = request.get_json(silent=True) or {}
    if 'prices' in data or 'budget' in data:
        return jsonify({"status": "fail", "msg": "Client-supplied prices or budget overrides are not allowed"}), 400

    team = data.get('team') or actor_team
    if team not in game_state['teams']:
        return jsonify({"status": "fail", "msg": f"Invalid team: {team!r}"}), 400

    human_teams = get_human_teams(game_state)
    if team not in human_teams:
        return jsonify({"status": "fail", "msg": f"Team {team} is AI-controlled"}), 403
    if actor_team != team:
        return jsonify({"status": "fail", "msg": f"You cannot modify another owner's team ({team})"}), 403

    raw_players = data.get('players', data.get('retained_players', []))
    if not isinstance(raw_players, list):
        return jsonify({"status": "fail", "msg": "players must be a list"}), 400

    player_names = []
    for item in raw_players:
        if isinstance(item, dict):
            if any(k in item for k in ('price', 'contract_price', 'budget')):
                return jsonify({"status": "fail", "msg": "Client-supplied player prices are not allowed"}), 400
            player_names.append(item.get('name'))
        else:
            player_names.append(item)

    with retention_lock:
        if game_state.get('phase') != 'retention':
            return jsonify({"status": "fail", "msg": "Retention phase has already ended"}), 400
        res = validate_retention(game_state, team, player_names)
        if not res['valid']:
            return jsonify({"status": "fail", "msg": res['error']}), 400
        game_state['retention']['selections'][team] = res['player_names']
        game_state['retention']['confirmed'][team] = False
        game_state['retention']['warnings'][team] = res['warnings']
        summary = retention_summary(game_state, team)
    return jsonify({"status": "ok", "team": team, "summary": summary, "warnings": res['warnings']})


@app.route('/api/retention/confirm', methods=['POST'])
def api_retention_confirm():
    if game_state.get('auction_mode') not in RETENTION_MODES:
        return jsonify({"status": "fail", "msg": "Retention is only available in mini auction mode"}), 400
    if game_state.get('phase') != 'retention':
        return jsonify({"status": "fail", "msg": "Retention phase has already ended"}), 400

    is_host, actor_team, err = _resolve_retention_actor(game_state)
    if err:
        return err

    data = request.get_json(silent=True) or {}
    team = data.get('team') or actor_team
    if team not in game_state['teams']:
        return jsonify({"status": "fail", "msg": f"Invalid team: {team!r}"}), 400

    human_teams = get_human_teams(game_state)
    if team not in human_teams:
        return jsonify({"status": "fail", "msg": f"Team {team} is AI-controlled"}), 403
    if actor_team != team:
        return jsonify({"status": "fail", "msg": f"You cannot confirm another owner's team ({team})"}), 403

    with retention_lock:
        if game_state.get('phase') != 'retention':
            return jsonify({"status": "fail", "msg": "Retention phase has already ended"}), 400
        names = game_state['retention']['selections'].get(team, [])
        res = validate_retention(game_state, team, names)
        if not res['valid']:
            return jsonify({"status": "fail", "msg": res['error']}), 400
        game_state['retention']['confirmed'][team] = True
        game_state['retention']['warnings'][team] = res['warnings']
        summary = retention_summary(game_state, team)
    return jsonify({"status": "ok", "team": team, "confirmed": True, "summary": summary})


@app.route('/api/retention/finish', methods=['POST'])
def api_retention_finish():
    if game_state.get('auction_mode') not in RETENTION_MODES:
        return jsonify({"status": "fail", "msg": "Retention is only available in mini auction mode"}), 400
    if game_state.get('phase') != 'retention':
        return jsonify({"status": "fail", "msg": "Retention has already been finalized"}), 400

    is_host, _, err = _resolve_retention_actor(game_state)
    if err:
        return err
    if not is_host:
        return jsonify({"status": "fail", "msg": "Only the host can finish retention"}), 403

    try:
        finalize_retention(game_state)
    except PermissionError as exc:
        return jsonify({"status": "fail", "msg": str(exc)}), 409
    except ValueError as exc:
        return jsonify({"status": "fail", "msg": str(exc)}), 400

    return jsonify({
        "status": "ok",
        "phase": game_state['phase'],
        "pool_size": len(game_state['players_pool']),
        "rtm_cards_available": game_state['rtm_cards_available'],
        "summary": retention_summary(game_state),
    })

@app.route('/api/get_sets_data', methods=['GET'])
def get_sets_data():
    """Return players grouped by set with navigation support"""
    from collections import defaultdict
    
    # Get requested set (default to current player's set)
    requested_set = request.args.get('set', None)
    
    # Get current player info
    current_player_name = game_state.get('current_player', {}).get('name') if game_state.get('current_player') else None
    current_player_set = game_state.get('current_player', {}).get('set', 'Unknown') if game_state.get('current_player') else None
    
    # Track processed players to avoid duplicates
    processed_names = set()
    sets_data = defaultdict(list)
    all_set_names = set()
    
    # Add sold players (prioritize sold status over remaining)
    # BUT skip unsold players - they'll appear in Additional Set only
    for entry in game_state.get('sold_history', []):
        player = entry['player']
        # Skip unsold players - they're handled in Additional Set
        if entry['team'] == 'UNSOLD' or entry.get('status') == 'unsold':
            continue
        
        set_name = player.get('set', 'Unknown')
        all_set_names.add(set_name)
        if player['name'] not in processed_names:
            processed_names.add(player['name'])
            sets_data[set_name].append({
                'name': player['name'],
                'role': player['role'],
                'country': player['country'],
                'base_price': player['base_price'],
                'status': 'SOLD',
                'sold_to': entry['team'],  # Use sold_to for frontend
                'sold_price': entry['price'],  # Use sold_price for frontend
                'is_current': False
            })
    
    # Add current player being auctioned
    if game_state.get('current_player'):
        player = game_state['current_player']
        set_name = player.get('set', 'Unknown')
        all_set_names.add(set_name)
        if player['name'] not in processed_names:
            processed_names.add(player['name'])
            sets_data[set_name].append({
                'name': player['name'],
                'role': player['role'],
                'country': player['country'],
                'base_price': player['base_price'],
                'status': 'CURRENT',
                'sold_to': None,
                'sold_price': None,
                'is_current': True
            })
    
    # Add remaining players in pool (not yet auctioned)
    for player in game_state.get('players_pool', []):
        set_name = player.get('set', 'Unknown')
        all_set_names.add(set_name)
        if player['name'] not in processed_names:
            processed_names.add(player['name'])
            sets_data[set_name].append({
                'name': player['name'],
                'role': player['role'],
                'country': player['country'],
                'base_price': player['base_price'],
                'status': 'REMAINING',
                'sold_to': None,
                'sold_price': None,
                'is_current': False
            })
    
    # Add unsold players in additional set (will come back later)
    if game_state.get('additional_set'):
        for player in game_state.get('additional_set', []):
            _bucket = player.get('set', 'Additional') if player.get('_accel_pass') else 'Additional'
            all_set_names.add(_bucket)
            if player['name'] not in processed_names:
                processed_names.add(player['name'])
                sets_data[_bucket].append({
                    'name': player['name'],
                    'role': player['role'],
                    'country': player['country'],
                    'base_price': player['base_price'],
                    'status': 'UNSOLD',
                    'sold_to': None,
                    'sold_price': None,
                    'is_current': False
                })
    
    # Sort all set names by set_no (from players data)
    # Build a map of set_name -> set_no
    set_order_map = {}
    for player_list in sets_data.values():
        for p_info in player_list:
            # We need to look up the original player to get set_no
            pass
    
    # Alternative: get set info from players_pool and sold_history
    for player in game_state.get('players_pool', []):
        set_name = player.get('set', 'Unknown')
        set_no = player.get('set_no', 999)
        if set_name not in set_order_map or set_no < set_order_map[set_name]:
            set_order_map[set_name] = set_no
    
    for entry in game_state.get('sold_history', []):
        player = entry['player']
        set_name = player.get('set', 'Unknown')
        set_no = player.get('set_no', 999)
        if set_name not in set_order_map or set_no < set_order_map[set_name]:
            set_order_map[set_name] = set_no
    
    for player in game_state.get('additional_set', []):
        set_name = player.get('set', 'Unknown')
        set_no = player.get('set_no', 999)
        if set_name not in set_order_map or set_no < set_order_map[set_name]:
            set_order_map[set_name] = set_no
    
    # Sort sets by set_no, then alphabetically for unknown sets
    sorted_sets = sorted(
        [s for s in all_set_names if s != 'Additional'],
        key=lambda s: (set_order_map.get(s, 999), s)
    )
    if 'Additional' in all_set_names:
        sorted_sets.append('Additional')
    
    # Determine which set to display (default to current player's set)
    display_set = requested_set if requested_set else current_player_set
    if not display_set or display_set not in sorted_sets:
        display_set = sorted_sets[0] if sorted_sets else None
    
    # Find prev/next sets for navigation
    current_index = sorted_sets.index(display_set) if display_set in sorted_sets else 0
    prev_set = sorted_sets[current_index - 1] if current_index > 0 else None
    next_set = sorted_sets[current_index + 1] if current_index < len(sorted_sets) - 1 else None
    
    # Return only the requested set with navigation info
    set_display_name = display_set if display_set else 'Unknown'
    if display_set == 'Additional':
        set_display_name = 'Additional Set (Unsold)'
    
    return jsonify({
        'current_set': {
            'set_name': set_display_name,
            'players': sets_data.get(display_set, [])
        },
        'navigation': {
            'prev_set': prev_set,
            'next_set': next_set,
            'all_sets': sorted_sets,
            'current_index': current_index,
            'total_sets': len(sorted_sets)
        },
        'is_current_player_set': (display_set == current_player_set)
    })

@app.route('/api/get_auction_cards', methods=['GET'])
def get_auction_cards():
    """Return player cards for completed auctions (chronological log)"""
    return jsonify({
        'cards': game_state.get('auction_log_cards', []),
        'total_cards': len(game_state.get('auction_log_cards', []))
    })

@app.route('/api/get_live_log', methods=['GET'])
def get_live_log():
    """Return live bidding log for current auction"""
    log = []
    
    # Add entries from bid history (last 50 bids)
    bid_history = game_state.get('bid_history', [])
    for entry in bid_history[-50:]:
        log.append({
            'player_name': entry.get('player_name', 'Unknown'),
            'team': entry.get('team', 'Unknown'),
            'price': entry.get('price', 0),
            'action': 'BID',
            'timestamp': entry.get('timestamp', '')
        })
    
    # Add sold entries
    for entry in game_state.get('sold_history', [])[-20:]:
        log.append({
            'player_name': entry['player']['name'],
            'team': entry['team'],
            'price': entry['price'],
            'action': 'SOLD',
            'timestamp': entry.get('timestamp', '')
        })
    
    # Sort by timestamp if available, otherwise keep order
    log.sort(key=lambda x: x.get('timestamp', ''), reverse=False)
    
    return jsonify({
        'log': log,
        'total_entries': len(log)
    })

def _build_capped_lookup(gs):
    """Build normalized-name -> is_capped lookup from sold_history, master pool, and supplementary roster."""
    lookup = {}
    for p in PLAYERS_POOL_MASTER:
        lookup[_normalize_player_name(p.get('name'))] = bool(p.get('is_capped', False))
    for p in load_supplementary_players():
        lookup[_normalize_player_name(p.get('name'))] = bool(p.get('is_capped', False))
    for entry in gs.get('sold_history', []):
        pl = entry.get('player') or {}
        if pl.get('name') and isinstance(pl.get('is_capped'), bool):
            lookup[_normalize_player_name(pl['name'])] = pl['is_capped']
    return lookup

def _build_auction_results_payload(gs):
    """Build room-safe auction results summary, franchise squads, and deduplicated sold/unsold lists."""
    capped_lookup = _build_capped_lookup(gs)

    final_by_name = {}
    for entry in gs.get('sold_history', []):
        pl = entry.get('player') or {}
        name = entry.get('name') or pl.get('name') or ''
        key = _normalize_player_name(name)
        if not key or key in final_by_name:
            continue
        status = entry.get('status', 'sold' if entry.get('team') and entry.get('team') != 'UNSOLD' else 'unsold')
        is_capped = pl.get('is_capped')
        if not isinstance(is_capped, bool):
            is_capped = capped_lookup.get(key, False)
        is_overseas = entry.get('is_overseas', pl.get('is_overseas', False))
        final_by_name[key] = {
            "name": name,
            "role": entry.get('role') or pl.get('role') or '',
            "country": entry.get('country') or pl.get('country') or 'India',
            "team": entry.get('team') if status == 'sold' else 'UNSOLD',
            "price": int(entry.get('price') or 0) if status == 'sold' else 0,
            "base_price": int(pl.get('base_price') or 0),
            "is_overseas": bool(is_overseas),
            "is_capped": bool(is_capped),
            "status": status,
        }

    sold_players = [p for p in final_by_name.values() if p['status'] == 'sold']
    unsold_players = [p for p in final_by_name.values() if p['status'] == 'unsold']

    franchises = {}
    total_remaining_purse = 0
    total_squad_spent = 0
    for team, tdata in gs.get('teams', {}).items():
        rem = int(tdata.get('budget', 0))
        total_remaining_purse += rem
        squad_list = []
        team_spent = 0
        for sp in tdata.get('squad', []):
            sp_price = int(sp.get('price') or 0)
            team_spent += sp_price
            sp_name = sp.get('name', '')
            is_capped = sp.get('is_capped')
            if not isinstance(is_capped, bool):
                is_capped = capped_lookup.get(_normalize_player_name(sp_name), False)
            squad_list.append({
                "name": sp_name,
                "role": sp.get('role', ''),
                "country": sp.get('country', 'India'),
                "price": sp_price,
                "is_overseas": bool(sp.get('is_overseas', False)),
                "is_capped": bool(is_capped),
            })
        total_squad_spent += team_spent
        franchises[team] = {
            "team": team,
            "color": ALL_TEAM_COLORS.get(team, {}).get("primary", "#E8B84B"),
            "total_players": int(tdata.get('total_players', len(squad_list))),
            "overseas_count": int(tdata.get('overseas_count', 0)),
            "remaining_purse": rem,
            "total_spent": team_spent,
            "squad": squad_list,
        }

    total_auction_spent = sum(p['price'] for p in sold_players)
    return {
        "total_sold": len(sold_players),
        "total_unsold": len(unsold_players),
        "total_spent": total_auction_spent,
        "total_squad_spent": total_squad_spent,
        "total_remaining_purse": total_remaining_purse,
        "auction_completed": is_auction_completed(gs),
        "franchises": franchises,
        "sold_players": sold_players,
        "unsold_players": unsold_players,
        "trades": list(gs.get('trades', [])),
    }

@app.route('/api/auction_results', methods=['GET'])
def api_auction_results():
    """Return room-scoped (or single-player) auction results dashboard data."""
    return jsonify(_build_auction_results_payload(game_state))

def _model_value(p):
    try:
        return int(anchor_price({"name": p.get('name', ''), "role": p.get('role', 'Batter'),
                                 "is_capped": bool(p.get('is_capped', True)), "is_overseas": bool(p.get('is_overseas')),
                                 "base_price": int(p.get('base_price') or 20), "stats": p.get('stats') or {},
                                 "age": p.get('age', '27'), "country": p.get('country', 'India'), "set": p.get('set', 'BA3')}))
    except Exception:
        return int(p.get('price') or 0)


def _grade_letter(score):
    for cut, g in ((90, 'A+'), (82, 'A'), (74, 'B+'), (66, 'B'), (58, 'C+'), (50, 'C')):
        if score >= cut:
            return g
    return 'D'


@app.route('/api/final_report', methods=['GET'])
def api_final_report():
    """End-of-auction report: team grades (depth, balance, value for money), best/worst buys, steal and splurge."""
    gs = game_state
    low, high, max_os = squad_limits()
    teams, buys = [], []
    for code, t in gs['teams'].items():
        squad = t.get('squad', [])
        spent = sum(int(p.get('price') or 0) for p in squad if not p.get('retained'))
        cnt = {'wk': 0, 'bat': 0, 'ar': 0, 'bowl': 0}
        for p in squad:
            r = str(p.get('role', '')).lower()
            k = 'wk' if ('wk' in r or 'keeper' in r) else 'ar' if 'all' in r else 'bowl' if 'bowl' in r else 'bat'
            cnt[k] += 1
        worth = sum(_model_value(p) for p in squad)
        paid = sum(int(p.get('price') or 0) for p in squad)
        for p in squad:
            if p.get('retained') or p.get('traded'):
                continue
            price, val = int(p.get('price') or 0), _model_value(p)
            if price > 0:
                buys.append({"team": code, "name": p['name'], "role": p.get('role'), "price": price, "value": val, "diff": val - price})
        balance = (min(cnt['wk'], 2) / 2 * 8 + min(cnt['bat'], 5) / 5 * 10 + min(cnt['ar'], 4) / 4 * 10
                   + min(cnt['bowl'], 6) / 6 * 12)                       # 40 points
        depth = min(1.0, len(squad) / max(1, low)) * 20
        t['_rep'] = {"worth": worth, "paid": paid, "balance": balance, "depth": depth}
        teams.append({"team": code, "players": len(squad), "overseas": t.get('overseas_count', 0), "spent": spent,
                      "purse_left": t.get('budget', 0), "worth": worth, "paid": paid, "counts": cnt})
    max_worth = max([x['worth'] for x in teams] + [1])
    for x in teams:
        rep = gs['teams'][x['team']].pop('_rep')
        vfm = max(0.0, min(1.0, 0.5 + (rep['worth'] - rep['paid']) / max(1, rep['paid']) * 0.5)) if rep['paid'] else 0.5
        score = rep['worth'] / max_worth * 40 + rep['balance'] * 0.5 + rep['depth'] * 0.5 + vfm * 20
        if x['overseas'] > max_os:
            score -= 10
        x['score'] = round(max(0, min(100, score)), 1)
        x['grade'] = _grade_letter(x['score'])
    teams.sort(key=lambda x: -x['score'])
    for i, x in enumerate(teams, 1):
        x['rank'] = i
    steals = sorted(buys, key=lambda b: -b['diff'])
    overpaid = sorted(buys, key=lambda b: b['diff'])
    top = sorted(buys, key=lambda b: -b['price'])
    return jsonify({"status": "ok", "teams": teams, "steals": steals[:3], "overpaid": overpaid[:3], "costliest": top[:3],
                    "sold": gs.get('total_sold', 0), "unsold": gs.get('total_unsold', 0), "completed": is_auction_completed(gs)})


def _best_xi(squad):
    """Best XI by model value: max 4 overseas, at least 1 keeper and 5 bowling options (bowlers + all-rounders)."""
    def kind(p):
        r = str(p.get('role', '')).lower()
        return 'wk' if ('wk' in r or 'keeper' in r) else 'ar' if 'all' in r else 'bowl' if 'bowl' in r else 'bat'
    ranked = sorted(({"p": p, "v": _model_value(p), "k": kind(p), "os": bool(p.get('is_overseas'))} for p in squad), key=lambda x: -x['v'])
    chosen, os_n = [], 0

    def take(x):
        nonlocal os_n
        if x in chosen or (x['os'] and os_n >= 4) or len(chosen) >= 11:
            return False
        chosen.append(x); os_n += 1 if x['os'] else 0
        return True
    for x in ranked:
        if x['k'] == 'wk':
            take(x); break
    for x in ranked:
        if sum(1 for c in chosen if c['k'] in ('bowl', 'ar')) >= 5:
            break
        if x['k'] in ('bowl', 'ar'):
            take(x)
    for x in ranked:
        take(x)
    return chosen


@app.route('/api/league_sim', methods=['GET'])
def api_league_sim():
    """Simulate a season from the final squads: double round robin, then Q1 / Eliminator / Q2 / Final."""
    import random
    import match_sim
    gs = game_state
    if gs.get('auction_mode') in INTL_MODES:
        return jsonify({"status": "fail", "msg": "Season simulation is only available for IPL modes."}), 400
    strength, xis, squads, sheets = {}, {}, {}, {}
    for code, t in gs['teams'].items():
        sq = t.get('squad', [])
        squads[code] = sq
        xi = _best_xi(sq)
        xis[code] = [x['p']['name'] for x in xi]
        strength[code] = sum(x['v'] for x in xi) + (0 if len(xi) >= 11 else -(11 - len(xi)) * 150)
        sheets[code] = {
            "bat": match_sim.auto_sheet(sq, "bat"),
            "bowl": match_sim.auto_sheet(sq, "bowl"),
        }
    codes = list(strength)
    mean = sum(strength.values()) / max(1, len(codes))
    scale = max(50.0, mean * 0.18)
    try:
        seed = int(request.args.get('seed', ''))
    except ValueError:
        seed = None
    rng = random.Random(seed if seed is not None else random.randrange(1 << 30))

    bat_totals = {}
    bowl_totals = {}
    nrr_acc = {c: {"rf": 0, "of": 0.0, "ra": 0, "oa": 0.0} for c in codes}

    def _record_stats(res):
        for t_code, pmap in res.get("bat_stats", {}).items():
            for pname, st in pmap.items():
                cur = bat_totals.setdefault((t_code, pname), {"runs": 0, "balls": 0})
                cur["runs"] += st["runs"]
                cur["balls"] += st["balls"]
        for t_code, pmap in res.get("bowl_stats", {}).items():
            for pname, st in pmap.items():
                cur = bowl_totals.setdefault((t_code, pname), {"wkts": 0, "runs": 0, "balls": 0})
                cur["wkts"] += st["wkts"]
                cur["runs"] += st["runs"]
                cur["balls"] += st["balls"]

    def play_match(a, b, record_nrr=False):
        if len(squads.get(a, [])) >= 2 and len(squads.get(b, [])) >= 2:
            res = match_sim.play_detailed(a, b, squads, sheets, rng=rng)
            _record_stats(res)
            if record_nrr:
                f, s = res["first"], res["second"]
                ov1 = 20.0 if res["w1"] >= 10 else max(1, res["b1"]) / 6.0
                ov2 = 20.0 if res["w2"] >= 10 else max(1, res["b2"]) / 6.0
                nrr_acc[f]["rf"] += res["r1"]; nrr_acc[f]["of"] += ov1
                nrr_acc[f]["ra"] += res["r2"]; nrr_acc[f]["oa"] += ov2
                nrr_acc[s]["rf"] += res["r2"]; nrr_acc[s]["of"] += ov2
                nrr_acc[s]["ra"] += res["r1"]; nrr_acc[s]["oa"] += ov1
            return res["winner"], res["summary"]
        win_p = 1.0 / (1.0 + math.exp(-(strength[a] - strength[b]) / scale))
        w = a if rng.random() < win_p else b
        if record_nrr:
            l = b if w == a else a
            nrr_acc[w]["rf"] += 165; nrr_acc[w]["of"] += 20.0; nrr_acc[w]["ra"] += 150; nrr_acc[w]["oa"] += 20.0
            nrr_acc[l]["rf"] += 150; nrr_acc[l]["of"] += 20.0; nrr_acc[l]["ra"] += 165; nrr_acc[l]["oa"] += 20.0
        return w, f"{w} won"

    pts = {c: {"team": c, "played": 0, "won": 0, "lost": 0, "points": 0, "nrr": 0.0} for c in codes}
    for i, a in enumerate(codes):
        for b in codes[i + 1:]:
            for home, away in ((a, b), (b, a)):
                w, _ = play_match(home, away, record_nrr=True)
                l = away if w == home else home
                pts[w]['won'] += 1; pts[w]['points'] += 2; pts[w]['played'] += 1
                pts[l]['lost'] += 1; pts[l]['played'] += 1
    for c, acc in nrr_acc.items():
        rf_rate = acc["rf"] / acc["of"] if acc["of"] > 0 else 0.0
        ra_rate = acc["ra"] / acc["oa"] if acc["oa"] > 0 else 0.0
        pts[c]["nrr"] = round(rf_rate - ra_rate, 3)

    table = sorted(pts.values(), key=lambda r: (-r['points'], -r['nrr'], -r['won'], -strength[r['team']]))
    for i, r in enumerate(table, 1):
        r['pos'] = i; r['strength'] = int(strength[r['team']])
    top = [r['team'] for r in table[:4]]
    po = []
    if len(top) == 4:
        q1w, q1s = play_match(top[0], top[1]); q1l = top[1] if q1w == top[0] else top[0]
        elw, els = play_match(top[2], top[3])
        q2w, q2s = play_match(q1l, elw)
        champ, fs = play_match(q1w, q2w)
        po = [{"match": "Qualifier 1", "a": top[0], "b": top[1], "winner": q1w, "summary": q1s},
              {"match": "Eliminator", "a": top[2], "b": top[3], "winner": elw, "summary": els},
              {"match": "Qualifier 2", "a": q1l, "b": elw, "winner": q2w, "summary": q2s},
              {"match": "Final", "a": q1w, "b": q2w, "winner": champ, "summary": fs}]
    else:
        champ = table[0]['team'] if table else None

    # Season awards (Orange Cap, Purple Cap, MVP) from actual ball-by-ball simulated innings
    awards = {}
    if bat_totals:
        (oc_team, oc_name), oc_st = max(
            bat_totals.items(),
            key=lambda kv: (kv[1]["runs"], kv[1]["runs"] / max(1, kv[1]["balls"]))
        )
        awards['orange_cap'] = {"name": oc_name, "team": oc_team, "stat": f"{oc_st['runs']} runs"}
    if bowl_totals:
        (pc_team, pc_name), pc_st = max(
            bowl_totals.items(),
            key=lambda kv: (kv[1]["wkts"], -kv[1]["runs"] / max(1, kv[1]["balls"]))
        )
        awards['purple_cap'] = {"name": pc_name, "team": pc_team, "stat": f"{pc_st['wkts']} wkts"}

    mvp_scores = {}
    top_set = set(top) if top else set(codes)
    for (t_code, pname), st in bat_totals.items():
        sr_bonus = max(0.0, (st["runs"] * 100.0 / max(1, st["balls"]) - 125.0) * 0.4) if st["balls"] >= 30 else 0.0
        mvp_scores[(t_code, pname)] = mvp_scores.get((t_code, pname), 0.0) + st["runs"] + sr_bonus
    for (t_code, pname), st in bowl_totals.items():
        econ_bonus = max(0.0, (8.5 - st["runs"] * 6.0 / max(1, st["balls"])) * 8.0) if st["balls"] >= 24 else 0.0
        mvp_scores[(t_code, pname)] = mvp_scores.get((t_code, pname), 0.0) + st["wkts"] * 25.0 + econ_bonus
    if mvp_scores:
        (mv_team, mv_name), mv_pts = max(
            mvp_scores.items(),
            key=lambda kv: kv[1] * (1.15 if kv[0][0] == champ else 1.06 if kv[0][0] in top_set else 1.0)
        )
        awards['mvp'] = {"name": mv_name, "team": mv_team, "stat": f"{int(round(mv_pts))} pts"}

    return jsonify({"status": "ok", "table": table, "playoffs": po, "champion": champ,
                    "xi": {c: xis[c] for c in codes}, "awards": awards})


@app.route('/api/ai_squad_scout', methods=['GET'])
def api_ai_squad_scout():
    """Return a concise AI scouting report (strengths, gaps, trade advice) for a franchise."""
    gs = game_state
    rid = (request.headers.get('X-Room-Id') or '').strip().upper()
    if rid and rid in rooms:
        gs = rooms[rid]['game_state']
    team = (request.args.get('team') or gs.get('user_team') or 'CSK').strip().upper()
    t = gs.get('teams', {}).get(team)
    if not t:
        return jsonify({"status": "fail", "msg": "Unknown team"}), 404

    sq = t.get('squad') or []
    sa = _sa(gs, team)
    xi = _best_xi(sq)
    xi_names = [x['p'].get('name', '') for x in xi]
    cnt = {'wk': 0, 'bat': 0, 'ar': 0, 'bowl': 0}
    for p in sq:
        cnt[_ai_role_bucket(p.get('role'))] += 1

    strengths = []
    if cnt['ar'] >= 3:
        strengths.append(f"Strong all-rounder core ({cnt['ar']} ARs) gives batting & bowling flexibility")
    if cnt['bowl'] >= 5:
        strengths.append(f"Deep bowling attack ({cnt['bowl']} frontline bowlers)")
    if cnt['bat'] >= 5:
        strengths.append(f"Solid batting depth ({cnt['bat']} batters)")
    if len(xi) >= 11:
        strengths.append("Balanced Starting XI already locked in")
    if not strengths:
        strengths.append("Flexible purse left to target marquee gaps" if t.get('budget', 0) >= 2500 else "Core nucleus taking shape")

    gaps = list(sa.get('critical_gaps') or [])
    if cnt['wk'] == 0:
        gaps.append("No frontline Wicketkeeper yet")
    if cnt['bowl'] < 4:
        gaps.append("Need more frontline bowlers")
    if cnt['bat'] < 4:
        gaps.append("Need more specialist batters")
    if not gaps:
        gaps.append("No major role gaps — focus on bench depth & backups")

    advice = "Target " + (", ".join(gaps[:2]) if gaps and gaps[0] != "No major role gaps — focus on bench depth & backups" else "value backups or a marquee upgrade via trade.")
    source = "engine"

    if client is not None and sq:
        try:
            roster_txt = ", ".join(f"{p.get('name')} ({p.get('role')}, {fmt_cr(p.get('price', 0))})" for p in sq[:20])
            scout_prompt = (
                f"You are an IPL cricket scout. Briefly analyse {team}'s current squad:\n"
                f"Players ({len(sq)}): {roster_txt}\n"
                f"Purse left: {fmt_cr(t.get('budget', 0))}, Overseas: {t.get('overseas_count', 0)}.\n"
                f"Reply in strict JSON with keys: strengths (array of 2 short strings), "
                f"weaknesses (array of 2 short strings), trade_advice (1 short sentence)."
            )
            comp = client.chat.completions.create(
                model="meta/llama-3.3-70b-instruct",
                messages=[{"role": "user", "content": scout_prompt}],
                temperature=0.5,
                max_tokens=220,
                timeout=6,
            )
            raw = comp.choices[0].message.content or ""
            s_i, e_i = raw.find('{'), raw.rfind('}') + 1
            if s_i >= 0 and e_i > s_i:
                parsed = json.loads(raw[s_i:e_i])
                if isinstance(parsed.get('strengths'), list) and parsed['strengths']:
                    strengths = [str(x) for x in parsed['strengths'][:3]]
                if isinstance(parsed.get('weaknesses'), list) and parsed['weaknesses']:
                    gaps = [str(x) for x in parsed['weaknesses'][:3]]
                if parsed.get('trade_advice'):
                    advice = str(parsed['trade_advice'])
                source = "llama-3.3-70b"
        except Exception:
            pass

    return jsonify({
        "status": "ok",
        "team": team,
        "source": source,
        "strengths": strengths,
        "weaknesses": gaps,
        "trade_advice": advice,
        "best_xi": xi_names[:11],
        "purse_left": t.get('budget', 0),
    })


@app.route('/api/export_results', methods=['GET'])
def api_export_results():
    """Export actual auction results, franchise squad, or unsold players as CSV."""
    export_type = (request.args.get('type') or 'complete').strip().lower()
    team = (request.args.get('team') or '').strip().upper()
    results = _build_auction_results_payload(game_state)

    buf = io.StringIO()
    writer = csv.writer(buf)

    if export_type == 'squad':
        if team not in results['franchises']:
            return jsonify({"status": "fail", "msg": "Invalid franchise selected"}), 400
        f_data = results['franchises'][team]
        writer.writerow(["Franchise", "Player Name", "Role", "Country", "Capped Status", "Overseas/Indian", "Sold Price (Lakhs)", "Sold Price (Cr)"])
        for p in f_data['squad']:
            writer.writerow([
                team,
                p['name'],
                p['role'],
                p['country'],
                "Capped" if p['is_capped'] else "Uncapped",
                "Overseas" if p['is_overseas'] else "Indian",
                p['price'],
                f"{p['price'] / 100:.2f}",
            ])
        filename = f"ipl_auction_{team.lower()}_squad.csv"
    elif export_type == 'unsold':
        writer.writerow(["Player Name", "Role", "Country", "Capped Status", "Overseas/Indian", "Base Price (Lakhs)"])
        for p in results['unsold_players']:
            writer.writerow([
                p['name'],
                p['role'],
                p['country'],
                "Capped" if p['is_capped'] else "Uncapped",
                "Overseas" if p['is_overseas'] else "Indian",
                p['base_price'],
            ])
        filename = "ipl_auction_unsold_players.csv"
    else:
        writer.writerow(["Player Name", "Status", "Franchise", "Role", "Country", "Capped Status", "Overseas/Indian", "Final Price (Lakhs)", "Final Price (Cr)"])
        for p in results['sold_players'] + results['unsold_players']:
            writer.writerow([
                p['name'],
                p['status'].upper(),
                p['team'],
                p['role'],
                p['country'],
                "Capped" if p['is_capped'] else "Uncapped",
                "Overseas" if p['is_overseas'] else "Indian",
                p['price'],
                f"{p['price'] / 100:.2f}",
            ])
        filename = "ipl_auction_complete_results.csv"

    return Response(
        buf.getvalue(),
        mimetype='text/csv',
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

# ─── SAVED GAMES + TEAM PURCHASE PDF ─────────────────────────────────────────
# Every team can download a PDF of what it BOUGHT in the auction (price, role, purse left).
# Results are also saved (memory + saved_games/<ROOM>.json) when an auction completes, every 10 sales, and when a
# room empties out - so a team can still fetch its PDF with the Room ID after the room is gone.
SAVED_GAMES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'saved_games')
MAX_SAVED_GAMES_IN_MEMORY = 100
finished_games = {}            # room_id -> snapshot dict


def _safe_room_key(room_id):
    return re.sub(r'[^A-Z0-9_-]', '_', str(room_id or '').strip().upper())[:24]


def _team_purchase_report(gs, team, room_id=None, room_name=None):
    """What `team` bought at the auction (players still in its squad), plus totals and purse left."""
    tdata = gs['teams'][team]
    in_squad = {_normalize_player_name(sp.get('name')) for sp in tdata.get('squad', [])}
    purchases, seen = [], set()
    for entry in reversed(gs.get('sold_history', [])):              # sold_history is newest-first -> oldest first
        if entry.get('team') != team or entry.get('status') not in ('sold', 'sold_rtm'):
            continue
        key = _normalize_player_name(entry.get('name'))
        if not key or key in seen:
            continue
        seen.add(key)
        if key not in in_squad:                                     # traded away later
            continue
        pl = entry.get('player') or {}
        purchases.append({
            "name": entry.get('name') or pl.get('name') or '',
            "role": entry.get('role') or pl.get('role') or '',
            "country": entry.get('country') or pl.get('country') or 'India',
            "is_overseas": bool(entry.get('is_overseas', pl.get('is_overseas', False))),
            "price": int(entry.get('price') or 0),
        })
    return {
        "team": team,
        "room_id": room_id,
        "room_name": room_name,
        "mode": gs.get('auction_mode', 'legacy'),
        "purchases": purchases,
        "players_bought": len(purchases),
        "overseas_bought": sum(1 for x in purchases if x['is_overseas']),
        "total_spent": sum(x['price'] for x in purchases),
        "purse_left": int(tdata.get('budget', 0)),
        "squad_size": int(tdata.get('total_players', len(tdata.get('squad', [])))),
        "completed": bool(is_auction_completed(gs)),
        "generated_at": time.strftime('%d %b %Y, %H:%M UTC', time.gmtime()),
    }


def _save_game_snapshot(room):
    """Persist every team's purchase report for a room (best effort, never raises)."""
    try:
        gs = room['game_state']
        if not gs.get('auction_started'):
            return
        snap = {
            "room_id": room['id'],
            "room_name": room.get('name'),
            "mode": gs.get('auction_mode', 'legacy'),
            "completed": bool(is_auction_completed(gs)),
            "saved_at": time.time(),
            "reports": {t: _team_purchase_report(gs, t, room['id'], room.get('name')) for t in gs['teams']},
        }
        key = _safe_room_key(room['id'])
        finished_games[key] = snap
        while len(finished_games) > MAX_SAVED_GAMES_IN_MEMORY:
            finished_games.pop(next(iter(finished_games)))
        try:
            os.makedirs(SAVED_GAMES_DIR, exist_ok=True)
            tmp = os.path.join(SAVED_GAMES_DIR, f'{key}.json.tmp')
            with open(tmp, 'w', encoding='utf-8') as fh:
                json.dump(snap, fh)
            os.replace(tmp, os.path.join(SAVED_GAMES_DIR, f'{key}.json'))
        except OSError as e:                                         # read-only / ephemeral disk: memory copy still works
            print(f"[saved game] disk save skipped for {key}: {e}")
    except Exception as e:
        print(f"[saved game] snapshot failed: {e}")


def _autosave_room_locked(room):
    """Called after room broadcasts: snapshot on completion, on every 10th sale and whenever trades change."""
    gs = room['game_state']
    if not gs.get('auction_started'):
        return
    done = is_auction_completed(gs)
    sig = (gs.get('total_sold', 0), len(gs.get('trades', [])), done)
    if room.get('_save_sig') == sig:
        return
    if done or sig[0] % 10 == 0 or (room.get('_save_sig') and room['_save_sig'][1] != sig[1]):
        room['_save_sig'] = sig
        _save_game_snapshot(room)


def _load_saved_game(room_id):
    key = _safe_room_key(room_id)
    snap = finished_games.get(key)
    if snap:
        return snap
    try:
        with open(os.path.join(SAVED_GAMES_DIR, f'{key}.json'), encoding='utf-8') as fh:
            snap = json.load(fh)
        finished_games[key] = snap
        return snap
    except (OSError, ValueError):
        return None


def _pdf_money(lakhs):
    return f"Rs. {(lakhs or 0) / 100:.2f} Cr"          # built-in PDF fonts have no rupee glyph


def build_team_pdf(report):
    """Render one franchise's purchases as a PDF (bytes)."""
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    team = report['team']
    hex_color = (ALL_TEAM_COLORS.get(team, {}).get('primary') or '#1F3A5F')
    try:
        accent = colors.HexColor(hex_color)
    except Exception:
        accent = colors.HexColor('#1F3A5F')
    lum = 0.299 * accent.red + 0.587 * accent.green + 0.114 * accent.blue
    on_accent = colors.black if lum > 0.62 else colors.white

    styles = getSampleStyleSheet()
    h1 = ParagraphStyle('h1', parent=styles['Title'], fontSize=22, leading=26, alignment=0, spaceAfter=2)
    sub = ParagraphStyle('sub', parent=styles['Normal'], fontSize=9.5, textColor=colors.HexColor('#475569'), leading=13)
    cell = ParagraphStyle('cell', parent=styles['Normal'], fontSize=9.5, leading=12)
    note = ParagraphStyle('note', parent=styles['Normal'], fontSize=9, textColor=colors.HexColor('#64748B'), leading=12)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title=f"{team} - IPL Auction purchases", author="IPL Auction Simulator")
    story = []
    story.append(Paragraph(f"{escape(team)} &mdash; Auction Purchases", h1))
    meta = [f"Mode: {escape(str(report.get('mode', 'legacy')).title())}"]
    if report.get('room_name'):
        meta.append(f"Room: {escape(str(report['room_name']))} ({escape(str(report.get('room_id') or ''))})")
    meta.append(escape(report.get('generated_at', '')))
    meta.append("Final results" if report.get('completed') else "Auction in progress / saved so far")
    story.append(Paragraph(' &nbsp;|&nbsp; '.join(meta), sub))
    story.append(Spacer(1, 6 * mm))

    summary = Table([
        ['Players bought', 'Overseas bought', 'Total spent', 'Purse left'],
        [str(report['players_bought']), str(report['overseas_bought']),
         _pdf_money(report['total_spent']), _pdf_money(report['purse_left'])],
    ], colWidths=[40 * mm, 40 * mm, 48 * mm, 48 * mm])
    summary.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), accent), ('TEXTCOLOR', (0, 0), (-1, 0), on_accent),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, 0), 9),
        ('FONTNAME', (0, 1), (-1, 1), 'Helvetica-Bold'), ('FONTSIZE', (0, 1), (-1, 1), 13),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#CBD5E1')),
        ('BACKGROUND', (0, 1), (-1, 1), colors.HexColor('#F8FAFC')),
    ]))
    story.append(summary)
    story.append(Spacer(1, 7 * mm))

    if not report['purchases']:
        story.append(Paragraph("This franchise did not buy any player at the auction.", cell))
    else:
        rows = [['#', 'Player', 'Role', 'Origin', 'Price']]
        for i, x in enumerate(report['purchases'], 1):
            origin = ('Overseas' if x['is_overseas'] else 'Indian')
            rows.append([str(i), Paragraph(escape(x['name']), cell), Paragraph(escape(x['role']), cell),
                         origin, _pdf_money(x['price'])])
        rows.append(['', Paragraph('<b>Total</b>', cell), '', '', Paragraph(f"<b>{_pdf_money(report['total_spent'])}</b>", cell)])
        rows.append(['', Paragraph('<b>Purse left</b>', cell), '', '', Paragraph(f"<b>{_pdf_money(report['purse_left'])}</b>", cell)])
        t = Table(rows, colWidths=[10 * mm, 62 * mm, 40 * mm, 24 * mm, 38 * mm], repeatRows=1)
        t.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), accent), ('TEXTCOLOR', (0, 0), (-1, 0), on_accent),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, -1), 9.5),
            ('ALIGN', (4, 0), (4, -1), 'RIGHT'), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('ROWBACKGROUNDS', (0, 1), (-1, -3), [colors.white, colors.HexColor('#F1F5F9')]),
            ('LINEBELOW', (0, 0), (-1, -3), 0.25, colors.HexColor('#E2E8F0')),
            ('LINEABOVE', (0, -2), (-1, -2), 0.8, colors.HexColor('#94A3B8')),
            ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ]))
        story.append(t)
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph("Lists players bought at the auction (retained players and players traded in are not included). "
                           "Prices in crore (Cr).", note))
    doc.build(story)
    return buf.getvalue()


def _pdf_response(report):
    try:
        data = build_team_pdf(report)
    except ImportError:
        return jsonify({"status": "fail", "msg": "PDF support is not installed on the server (pip install reportlab)."}), 501
    fname = f"ipl_auction_{report['team'].lower()}_purchases.pdf"
    return Response(data, mimetype='application/pdf',
                    headers={"Content-Disposition": f'attachment; filename="{fname}"', "Cache-Control": "no-store"})


@app.route('/api/team_pdf', methods=['GET'])
def api_team_pdf():
    """PDF of what one franchise bought - for the current room (X-Room-Id) or the single-player game."""
    team = (request.args.get('team') or '').strip().upper()
    gs = game_state
    if team not in gs['teams']:
        return jsonify({"status": "fail", "msg": "Invalid franchise selected"}), 400
    room_id = request.headers.get('X-Room-Id') or request.args.get('room_id')
    room_name = None
    if room_id:
        with rooms_lock:
            r = rooms.get(room_id)
            room_name = r.get('name') if r else None
    return _pdf_response(_team_purchase_report(gs, team, room_id, room_name))


@app.route('/api/saved_game/<room_id>/pdf', methods=['GET'])
def api_saved_game_pdf(room_id):
    """PDF of a franchise's purchases by Room ID - works for live rooms and for rooms that are already gone."""
    team = (request.args.get('team') or '').strip().upper()
    key = _safe_room_key(room_id)
    with rooms_lock:
        live = next((r for rid, r in rooms.items() if _safe_room_key(rid) == key), None)
        if live:
            gs = live['game_state']
            if team not in gs['teams']:
                return jsonify({"status": "fail", "msg": "Invalid franchise selected"}), 400
            return _pdf_response(_team_purchase_report(gs, team, live['id'], live.get('name')))
    snap = _load_saved_game(key)
    if not snap:
        return jsonify({"status": "fail", "msg": f"No saved auction found for Room ID '{key}'."}), 404
    report = (snap.get('reports') or {}).get(team)
    if not report:
        return jsonify({"status": "fail", "msg": "Invalid franchise selected"}), 400
    return _pdf_response(report)


# ─── PLAYER TRADE SYSTEM ─────────────────────────────────────────────────────

def _resolve_trade_actor(gs):
    """Resolve (room_id, actor_team, actor_name, is_host, error_response) using existing room auth."""
    room_id = request.headers.get('X-Room-Id') or request.args.get('room_id')
    if room_id:
        sid = request.headers.get('X-Participant-Id')
        token = (request.headers.get('X-Participant-Token') or '').strip()
        with rooms_lock:
            room = rooms.get(room_id)
            if not room:
                return None, None, None, False, (jsonify({"status": "fail", "msg": "Room not found"}), 404)
            part = room['participants'].get(sid)
            if not part:
                return None, None, None, False, (jsonify({"status": "fail", "msg": "Participant not seated in this room"}), 403)
            expected_tok = part.get('participant_token')
            if expected_tok and token != expected_tok:
                return None, None, None, False, (jsonify({"status": "fail", "msg": "Participant authentication failed"}), 403)
            return room_id, part.get('team'), (part.get('name') or 'Player'), (sid == room['host_sid']), None
    return None, gs.get('user_team'), 'You', True, None

def _find_squad_player(squad, player_name):
    target = _normalize_player_name(player_name)
    for idx, sp in enumerate(squad):
        if _normalize_player_name(sp.get('name')) == target:
            return idx, sp
    return -1, None

def _ai_counter_offer(gs, trade):
    """When an AI owner declines, work out the cash top-up from the proposer that would make the deal work for it."""
    gets = [dict(x) for x in (trade.get('give_players') or [trade.get('give_player')])]
    gives = [dict(x) for x in (trade.get('receive_players') or [trade.get('receive_player')])]
    ok, _, val_in, val_out = _ai_evaluate_trade_squads(gs, trade['to_team'], gets, gives, 0, 'none')
    if not ok:
        return None
    need = int(val_out * 1.06 - val_in) + 5
    if need <= 0:
        return None
    need = ((need + 4) // 5) * 5                       # round up to 5 lakh
    from_budget = int(gs['teams'][trade['from_team']].get('budget', 0))
    if need > from_budget or need > val_out:
        return None
    return {"cash_amount": need, "cash_direction": "from_to",
            "msg": f"{trade['to_team']} (AI) would accept if you add {fmt_cr(need)} in cash."}


def _as_name_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        v = [v]
    out, seen = [], set()
    for n in v:
        n = str(n or '').strip()
        k = _normalize_player_name(n)
        if n and k not in seen:
            seen.add(k)
            out.append(n)
    return out


def _validate_trade_offer(gs, from_team, to_team, give_names, receive_names, cash_amount, cash_direction, ignore_trade_id=None):
    """Validate all trade rules before creation and before atomic execution.
    Each side can send one or more players ("N for M")."""
    teams = gs.get('teams', {})
    give_names, receive_names = _as_name_list(give_names), _as_name_list(receive_names)
    if not from_team or not to_team or from_team not in teams or to_team not in teams:
        return None, "Both franchises must be valid."
    if from_team == to_team:
        return None, "Cannot trade with the same franchise."
    if not give_names or not receive_names:
        return None, "Pick at least one player on each side (pure cash transfers are not allowed)."

    if isinstance(cash_amount, bool) or not isinstance(cash_amount, (int, float)):
        return None, "Invalid cash adjustment amount."
    cash_amount = int(cash_amount)
    if cash_amount < 0:
        return None, "Cash adjustment cannot be negative."
    if cash_amount == 0:
        cash_direction = 'none'
    elif cash_direction not in ('from_to', 'to_from'):
        return None, "Invalid cash payment direction."

    if gs.get('rtm_in_progress'):
        return None, "Cannot execute trade while RTM decision is in progress."

    # A franchise that is leading the bid on the player on the block waits for the hammer
    if gs.get('current_player') and gs.get('current_bidder') in (from_team, to_team):
        return None, f"{gs.get('current_bidder')} is leading the bid on {gs['current_player'].get('name')}. Wait for the hammer."

    from_tdata, to_tdata = teams[from_team], teams[to_team]
    give_idxs, give_players, rec_idxs, rec_players = [], [], [], []
    for n in give_names:
        i, pl = _find_squad_player(from_tdata.get('squad', []), n)
        if pl is None:
            return None, f"{n} is not in {from_team}'s current squad."
        give_idxs.append(i); give_players.append(dict(pl))
    for n in receive_names:
        i, pl = _find_squad_player(to_tdata.get('squad', []), n)
        if pl is None:
            return None, f"{n} is not in {to_team}'s current squad."
        rec_idxs.append(i); rec_players.append(dict(pl))

    involved = {_normalize_player_name(p['name']) for p in give_players + rec_players}
    cur_p = gs.get('current_player')
    if cur_p and _normalize_player_name(cur_p.get('name')) in involved:
        return None, f"{cur_p.get('name')} is currently being auctioned."

    for tr in gs.get('trades', []):
        if tr.get('trade_id') == ignore_trade_id or tr.get('status') != 'pending':
            continue
        used = {_normalize_player_name(x.get('name')) for x in (tr.get('give_players') or []) + (tr.get('receive_players') or [])}
        clash = involved & used
        if clash:
            nm = next(p['name'] for p in give_players + rec_players if _normalize_player_name(p['name']) in clash)
            return None, f"{nm} is already in a pending trade ({tr['trade_id']})."

    _, max_squad, max_os = squad_limits()
    from_after = len(from_tdata.get('squad', [])) - len(give_players) + len(rec_players)
    to_after = len(to_tdata.get('squad', [])) - len(rec_players) + len(give_players)
    if from_after > max_squad or to_after > max_squad:
        return None, f"Trade would exceed the maximum squad size of {max_squad}."

    give_os = sum(1 for p in give_players if p.get('is_overseas'))
    rec_os = sum(1 for p in rec_players if p.get('is_overseas'))
    from_os_after = int(from_tdata.get('overseas_count', 0)) - give_os + rec_os
    to_os_after = int(to_tdata.get('overseas_count', 0)) - rec_os + give_os
    if from_os_after > max_os:
        return None, f"{from_team} would exceed the maximum {max_os} overseas players limit."
    if to_os_after > max_os:
        return None, f"{to_team} would exceed the maximum {max_os} overseas players limit."

    from_budget = int(from_tdata.get('budget', 0))
    to_budget = int(to_tdata.get('budget', 0))
    if cash_direction == 'from_to':
        from_budget_after, to_budget_after = from_budget - cash_amount, to_budget + cash_amount
    elif cash_direction == 'to_from':
        from_budget_after, to_budget_after = from_budget + cash_amount, to_budget - cash_amount
    else:
        from_budget_after, to_budget_after = from_budget, to_budget
    if from_budget_after < 0:
        return None, f"{from_team} does not have enough purse ({fmt_cr(from_budget)}) for the \u20b9{cash_amount / 100:.2f} Cr cash."
    if to_budget_after < 0:
        return None, f"{to_team} does not have enough purse ({fmt_cr(to_budget)}) for the \u20b9{cash_amount / 100:.2f} Cr cash."

    return {
        "give_idxs": give_idxs, "rec_idxs": rec_idxs,
        "give_players": give_players, "rec_players": rec_players,
        "give_player": give_players[0], "rec_player": rec_players[0],
        "cash_amount": cash_amount, "cash_direction": cash_direction,
        "from_os_after": from_os_after, "to_os_after": to_os_after,
        "from_budget_after": from_budget_after, "to_budget_after": to_budget_after,
    }, None


def _trade_names(trade, side):
    key = 'give_players' if side == 'give' else 'receive_players'
    lst = trade.get(key) or [trade.get('give_player' if side == 'give' else 'receive_player')]
    return [x['name'] for x in lst if x]


def _execute_trade_atomic(gs, trade):
    """Revalidate and atomically swap players + adjust purses; rolls back on any error."""
    from_team, to_team = trade['from_team'], trade['to_team']
    details, err = _validate_trade_offer(
        gs, from_team, to_team, _trade_names(trade, 'give'), _trade_names(trade, 'receive'),
        trade['cash_amount'], trade['cash_direction'], ignore_trade_id=trade['trade_id'])
    if err:
        return err

    teams = gs['teams']
    from_tdata, to_tdata = teams[from_team], teams[to_team]
    snap = {k: (list(from_tdata['squad']), list(to_tdata['squad']), from_tdata[k2], to_tdata[k2])
            for k, k2 in (('b', 'budget'), ('o', 'overseas_count'), ('t', 'total_players'))}
    snap_from_squad, snap_to_squad = list(from_tdata['squad']), list(to_tdata['squad'])
    try:
        give_set = set(details['give_idxs'])
        rec_set = set(details['rec_idxs'])
        new_from = [sp for i, sp in enumerate(snap_from_squad) if i not in give_set]
        new_to = [sp for i, sp in enumerate(snap_to_squad) if i not in rec_set]
        for sp in details['rec_players']:
            sp = dict(sp); sp['traded'] = True; sp['traded_from'] = to_team; sp['trade_id'] = trade['trade_id']
            sp.pop('retained', None)
            new_from.append(sp)
        for sp in details['give_players']:
            sp = dict(sp); sp['traded'] = True; sp['traded_from'] = from_team; sp['trade_id'] = trade['trade_id']
            sp.pop('retained', None)
            new_to.append(sp)
        from_tdata['squad'], to_tdata['squad'] = new_from, new_to
        from_tdata['budget'], to_tdata['budget'] = details['from_budget_after'], details['to_budget_after']
        from_tdata['overseas_count'], to_tdata['overseas_count'] = details['from_os_after'], details['to_os_after']
        from_tdata['total_players'], to_tdata['total_players'] = len(new_from), len(new_to)
    except Exception as e:
        from_tdata['squad'], to_tdata['squad'] = snap_from_squad, snap_to_squad
        from_tdata['budget'], to_tdata['budget'] = snap['b'][2], snap['b'][3]
        from_tdata['overseas_count'], to_tdata['overseas_count'] = snap['o'][2], snap['o'][3]
        from_tdata['total_players'], to_tdata['total_players'] = snap['t'][2], snap['t'][3]
        return f"Trade execution failed: {e}"
    return None


def _trade_player_value(p):
    """What a franchise thinks a squad player is worth (lakhs)."""
    paid = int(p.get('price') or 0)
    try:
        model = anchor_price({"name": p.get('name', ''), "role": p.get('role', 'Batter'),
                              "is_capped": bool(p.get('is_capped', True)), "is_overseas": bool(p.get('is_overseas')),
                              "base_price": int(p.get('base_price') or 20), "stats": p.get('stats') or {},
                              "age": p.get('age', '27'), "country": p.get('country', 'India'), "set": p.get('set', 'BA3')})
    except Exception:
        model = paid
    return int(0.6 * model + 0.4 * paid) if paid else int(model)


def _ai_role_bucket(role):
    r = str(role or '').lower()
    if 'wk' in r or 'keeper' in r:
        return 'wk'
    if 'all' in r:
        return 'ar'
    if 'bowl' in r:
        return 'bowl'
    return 'bat'


def _ai_evaluate_trade_squads(gs, to_team, gets, gives, cash, cash_dir):
    """Check squad balance, star protection, and role-need-adjusted values for an AI team."""
    t_data = gs['teams'].get(to_team) or {}
    squad = list(t_data.get('squad') or [])
    give_names = {p.get('name') for p in gives}
    old_cnt = {'wk': 0, 'bat': 0, 'ar': 0, 'bowl': 0}
    new_cnt = {'wk': 0, 'bat': 0, 'ar': 0, 'bowl': 0}
    for sp in squad:
        b = _ai_role_bucket(sp.get('role'))
        old_cnt[b] += 1
        if sp.get('name') not in give_names:
            new_cnt[b] += 1
    for gp in gets:
        new_cnt[_ai_role_bucket(gp.get('role'))] += 1

    # Protect critical squad roles (never self-sabotage)
    if old_cnt['wk'] >= 1 and new_cnt['wk'] == 0:
        return False, f"{to_team} won't trade away its only wicketkeeper", 0, 0
    if old_cnt['bowl'] >= 4 and new_cnt['bowl'] < 4 and new_cnt['bowl'] < old_cnt['bowl']:
        return False, f"{to_team} needs its bowling depth", 0, 0
    if old_cnt['bat'] >= 4 and new_cnt['bat'] < 4 and new_cnt['bat'] < old_cnt['bat']:
        return False, f"{to_team} needs its batting depth", 0, 0

    sa = _sa(gs, to_team)
    gaps = set(sa.get('critical_gaps') or ())
    targets = {'wk': 2, 'bat': 6, 'ar': 4, 'bowl': 6}
    val_in = 0
    for p in gets:
        v = _trade_player_value(p)
        b = _ai_role_bucket(p.get('role'))
        if p.get('role') in gaps:
            v = int(v * 1.18)
        elif old_cnt[b] >= targets[b] + 1:
            v = int(v * 0.82)
        val_in += v
    val_out = sum(_trade_player_value(p) for p in gives)

    # Block 2-for-1 star exploits
    max_out = max((_trade_player_value(p) for p in gives), default=0)
    max_in = max((_trade_player_value(p) for p in gets), default=0)
    cash_net = cash if cash_dir == 'from_to' else (-cash if cash_dir == 'to_from' else 0)
    if max_out >= 800 and max_in < max_out * 0.72 and (val_in + cash_net) < val_out * 1.25:
        return False, f"{to_team} won't trade a star player without a comparable star or major premium", val_in, val_out

    return True, "", val_in, val_out


def _ai_trade_decision(gs, trade):
    """An AI owner accepts only when the deal is cricket-smart and makes its squad better off."""
    gets = [dict(x) for x in (trade.get('give_players') or [trade.get('give_player')])]
    gives = [dict(x) for x in (trade.get('receive_players') or [trade.get('receive_player')])]
    cash = int(trade.get('cash_amount') or 0)
    cash_dir = trade.get('cash_direction') or 'none'

    ok, reason, value_in, value_out = _ai_evaluate_trade_squads(gs, trade['to_team'], gets, gives, cash, cash_dir)
    if not ok:
        return False, reason

    if cash_dir == 'from_to':
        value_in += cash
    elif cash_dir == 'to_from':
        value_out += cash
    if value_in > value_out * 1.06:
        return True, "it improves the squad balance and value"
    if value_in >= value_out * 0.98 and cash == 0 and len(gets) > len(gives):
        return True, "it adds useful depth for fair value"
    return False, f"it values what it gives ({fmt_cr(value_out)}) above what it would get ({fmt_cr(value_in)})"


def _emit_trade_notification(room_id, event_kind, trade, message):
    if not room_id:
        return
    socketio.emit('trade_notification', {
        "kind": event_kind,
        "trade": trade,
        "msg": message,
        "event_id": uuid.uuid4().hex,
    }, to=room_id)

@app.route('/api/trades', methods=['GET'])
def api_get_trades():
    room_id, actor_team, _, is_host, err_resp = _resolve_trade_actor(game_state)
    if err_resp:
        return err_resp
    return jsonify({
        "status": "ok",
        "actor_team": actor_team,
        "is_host": is_host,
        "auction_completed": is_auction_completed(game_state),
        "trades": list(game_state.get('trades', [])),
        "teams": {
            k: {
                "budget": v["budget"],
                "overseas_count": v["overseas_count"],
                "total_players": v["total_players"],
                "squad": v["squad"],
                "colors": v["colors"],
                "rtm_left": int((game_state.get('rtm_cards_available') or {}).get(k, 0) or 0),
            } for k, v in game_state['teams'].items()
        }
    })

@app.route('/api/trades/create', methods=['POST'])
def api_create_trade():
    room_id, actor_team, actor_name, is_host, err_resp = _resolve_trade_actor(game_state)
    if err_resp:
        return err_resp
    if not actor_team:
        return jsonify({"status": "fail", "msg": "Select a franchise before creating a trade offer."}), 403

    data = request.get_json(silent=True) or {}
    from_team = (data.get('from_team') or actor_team).strip().upper()
    if room_id and from_team != actor_team:
        return jsonify({"status": "fail", "msg": f"You can only create trade offers for your own franchise ({actor_team})."}), 403
    if not room_id and from_team != actor_team:
        return jsonify({"status": "fail", "msg": f"You can only create trade offers for {actor_team}."}), 403

    to_team = (data.get('to_team') or '').strip().upper()
    give_names = _as_name_list(data.get('give_players') if data.get('give_players') is not None else data.get('give_player'))
    receive_names = _as_name_list(data.get('receive_players') if data.get('receive_players') is not None else data.get('receive_player'))
    cash_amount = data.get('cash_amount', 0)
    cash_direction = (data.get('cash_direction') or 'none').strip().lower()

    import datetime
    ai_owned = False
    counter = None
    with trade_lock:
        details, err = _validate_trade_offer(game_state, from_team, to_team, give_names, receive_names, cash_amount, cash_direction)
        if err:
            return jsonify({"status": "fail", "msg": err}), 400

        game_state['trade_seq'] = int(game_state.get('trade_seq', 0)) + 1
        trade_id = f"TRD-{game_state['trade_seq']:03d}"
        now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        trade = {
            "trade_id": trade_id,
            "room_id": room_id or "SINGLEPLAYER",
            "created_at": now_str,
            "updated_at": now_str,
            "from_team": from_team,
            "to_team": to_team,
            "give_players": details['give_players'],
            "receive_players": details['rec_players'],
            "give_player": details['give_player'],
            "receive_player": details['rec_player'],
            "cash_amount": details['cash_amount'],
            "cash_direction": details['cash_direction'],
            "created_by": actor_name,
            "status": "pending",
            "completed": False,
            "post_auction": is_auction_completed(game_state),
        }
        game_state.setdefault('trades', []).insert(0, trade)

        # AI franchises answer straight away
        ai_owned = (_is_ai_controlled_team(game_state, to_team) if room_id else (to_team != actor_team))
        ai_msg = None
        if ai_owned:
            ok, why = _ai_trade_decision(game_state, trade)
            if ok:
                exec_err = _execute_trade_atomic(game_state, trade)
                if exec_err:
                    trade['status'] = 'rejected'
                    ai_msg = f"{to_team} (AI) declined: {exec_err}"
                else:
                    trade['status'] = 'accepted'
                    trade['completed'] = True
                    trade['post_auction'] = is_auction_completed(game_state)
                    ai_msg = f"{to_team} (AI) accepted: {', '.join(details['give_players'][i]['name'] for i in range(len(details['give_players'])))} \u21c4 {', '.join(p['name'] for p in details['rec_players'])}"
            else:
                trade['status'] = 'rejected'
                ai_msg = f"{to_team} (AI) declined: {why}."
                try:
                    counter = _ai_counter_offer(game_state, trade)
                except Exception:
                    counter = None
            trade['updated_at'] = now_str

    if ai_msg:
        kind = 'accepted' if trade['status'] == 'accepted' else 'rejected'
        _emit_trade_notification(room_id, kind, trade, ai_msg)
        return jsonify({"status": "success" if kind == 'accepted' else "declined", "msg": ai_msg, "trade": trade, "counter": counter})
    msg = f"{from_team} sent a trade offer to {to_team}: {', '.join(p['name'] for p in details['give_players'])} \u21c4 {', '.join(p['name'] for p in details['rec_players'])}"
    _emit_trade_notification(room_id, 'created', trade, msg)
    return jsonify({"status": "success", "msg": msg, "trade": trade})

@app.route('/api/trades/respond', methods=['POST'])
def api_respond_trade():
    room_id, actor_team, _, _, err_resp = _resolve_trade_actor(game_state)
    if err_resp:
        return err_resp

    data = request.get_json(silent=True) or {}
    trade_id = (data.get('trade_id') or '').strip().upper()
    decision = (data.get('decision') or '').strip().lower()
    if decision not in ('accept', 'reject'):
        return jsonify({"status": "fail", "msg": "Decision must be 'accept' or 'reject'."}), 400

    import datetime
    with trade_lock:
        trade = next((t for t in game_state.get('trades', []) if t.get('trade_id') == trade_id), None)
        if not trade:
            return jsonify({"status": "fail", "msg": f"Trade {trade_id} not found."}), 404
        if trade.get('status') != 'pending' or trade.get('completed'):
            return jsonify({"status": "fail", "msg": f"Trade {trade_id} is already {trade.get('status')} and cannot be modified."}), 409

        # In multiplayer, strictly only the receiving franchise owner can accept or reject
        if room_id and actor_team != trade['to_team']:
            return jsonify({"status": "fail", "msg": f"Only {trade['to_team']}'s owner can accept or reject this trade."}), 403
        # In single-player, allow acting on offers involving user_team or AI counterparty
        if not room_id and actor_team not in (trade['to_team'], trade['from_team']):
            return jsonify({"status": "fail", "msg": "Not authorized for this trade."}), 403

        now_str = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        if decision == 'reject':
            trade['status'] = 'rejected'
            trade['updated_at'] = now_str
            msg = f"{trade['to_team']} rejected trade {trade_id} from {trade['from_team']}."
            _emit_trade_notification(room_id, 'rejected', trade, msg)
            return jsonify({"status": "success", "msg": msg, "trade": trade})

        err = _execute_trade_atomic(game_state, trade)
        if err:
            return jsonify({"status": "fail", "msg": err}), 400

        trade['status'] = 'accepted'
        trade['completed'] = True
        trade['post_auction'] = is_auction_completed(game_state)
        trade['updated_at'] = now_str
        msg = f"Trade {trade_id} completed: {trade['from_team']} ({', '.join(_trade_names(trade, 'give'))}) ↔ {trade['to_team']} ({', '.join(_trade_names(trade, 'receive'))})"

    _emit_trade_notification(room_id, 'accepted', trade, msg)
    return jsonify({"status": "success", "msg": msg, "trade": trade})

@app.route('/api/trades/cancel', methods=['POST'])
def api_cancel_trade():
    room_id, actor_team, _, _, err_resp = _resolve_trade_actor(game_state)
    if err_resp:
        return err_resp

    data = request.get_json(silent=True) or {}
    trade_id = (data.get('trade_id') or '').strip().upper()

    import datetime
    with trade_lock:
        trade = next((t for t in game_state.get('trades', []) if t.get('trade_id') == trade_id), None)
        if not trade:
            return jsonify({"status": "fail", "msg": f"Trade {trade_id} not found."}), 404
        if trade.get('status') != 'pending' or trade.get('completed'):
            return jsonify({"status": "fail", "msg": f"Trade {trade_id} is already {trade.get('status')}."}), 409
        if actor_team != trade['from_team']:
            return jsonify({"status": "fail", "msg": f"Only {trade['from_team']} can cancel this pending offer."}), 403

        trade['status'] = 'cancelled'
        trade['updated_at'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    msg = f"{trade['from_team']} cancelled trade offer {trade_id}."
    _emit_trade_notification(room_id, 'cancelled', trade, msg)
    return jsonify({"status": "success", "msg": msg, "trade": trade})

# ─── MULTIPLAYER ROOMS & REAL-TIME SYNC ──────────────────────────────────────

rooms = {}
sid_to_room = {}
rooms_lock = threading.Lock()
_timer_thread_started = False

def generate_room_id():
    while True:
        code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
        if code not in rooms:
            return code

def is_auction_completed(gs):
    """Return True if the room's auction has finished all pools and has no active player."""
    if not gs or not gs.get('auction_started'):
        return False
    return (
        gs.get('current_player') is None
        and not gs.get('rtm_in_progress')
        and len(gs.get('players_pool', [])) == 0
        and len(gs.get('additional_set', [])) == 0
    )

def _bought_counts(gs):
    """{team: players bought in the auction so far} - drives the in-auction 'My Team PDF' button (cached per sale/trade)."""
    sig = (gs.get('total_sold', 0), len(gs.get('trades', [])))
    cached = gs.get('_bought_cache')
    if cached and cached[0] == sig:
        return cached[1]
    counts = {t: _team_purchase_report(gs, t)['players_bought'] for t in gs['teams']}
    gs['_bought_cache'] = (sig, counts)
    return counts


def serialize_room_state(room):
    gs = room['game_state']
    mode = gs.get('auction_mode', 'legacy')
    phase = gs.get('phase', 'auction')
    retention_payload = None
    if mode in RETENTION_MODES:
        ret = gs.get('retention') or {}
        retention_payload = {
            "phase": phase,
            "finalized": bool(ret.get('finalized', False)),
            "mode": mode,
            "max_retentions": ret.get('max_retentions', MINI_MAX_RETENTIONS),
            "human_teams": sorted(get_human_teams(gs)),
            "selections": {t: list(v) for t, v in ret.get('selections', {}).items()},
            "confirmed": {t: bool(v) for t, v in ret.get('confirmed', {}).items()},
            "teams": retention_summary(gs),
        }
    return {
        "room_id": room['id'],
        "room_name": room['name'],
        "is_public": room['is_public'],
        "has_password": bool(room.get('password_hash')),
        "host_sid": room['host_sid'],
        "paused": room['paused'],
        "auto_paused": bool(room.get('auto_paused')),
        "bid_timer_seconds": room.get('bid_timer_seconds', gs.get('bid_timer_seconds', 10)),
        "timer_seconds": int(math.ceil(timer_remaining(room))) if room.get('timer_running') else room.get('timer_seconds', 10),
        "timer_running": room['timer_running'],
        "timer_total_seconds": int(room.get('timer_total') or room.get('bid_timer_seconds', 10)),
        "timer_remaining_ms": int(timer_remaining(room) * 1000),
        "timer_seq": room.get('timer_seq', 0),
        "server_ts": int(time.time() * 1000),
        "participants": [
            {**{k: v for k, v in p.items() if k not in ('participant_token', '_last_chat', '_last_reaction')},
             "seat_phase": _seat_phase(room, p),
             "seat_seconds_left": _seat_seconds_left(room, p)}
            for p in room['participants'].values()
        ],
        "taken_teams": [p['team'] for p in room['participants'].values()
                        if p.get('team') and not (room.get('is_public') and _seat_phase(room, p) == 'ai')],
        "auction_mode": mode,
        "phase": phase,
        "retention": retention_payload,
        "auction": {
            "auction_mode": mode,
            "phase": phase,
            "auction_started": gs.get('auction_started', False),
            "current_player": gs.get('current_player'),
            "current_bid": gs.get('current_bid', 0),
            "current_bidder": gs.get('current_bidder'),
            "round_num": gs.get('round_num', 0),
            "players_remaining": len(gs.get('players_pool', [])),
            "total_sold": gs.get('total_sold', 0),
            "total_unsold": gs.get('total_unsold', 0),
            "bought_counts": _bought_counts(gs),
            "bid_history": gs.get('bid_history', [])[-15:],
            "last_bid": gs.get('last_bid'),
            "war": ai_war_public(gs.get('_war')),
            "sold_history": gs.get('sold_history', [])[:20],
            "last_result": gs.get('last_result'),
            "rtm_eligible_team": gs.get('rtm_eligible_team'),
            "rtm_cards_available": gs.get('rtm_cards_available', {}).get(gs.get('rtm_eligible_team'), 0) if gs.get('rtm_eligible_team') else 0,
            "rtm_in_progress": bool(gs.get('rtm_in_progress', False)),
            "rtm_highest_bidder": gs.get('rtm_highest_bidder'),
            "rtm_highest_bid": gs.get('rtm_highest_bid', 0),
            "auction_completed": is_auction_completed(gs),
            "trades": list(gs.get('trades', [])),
            "teams": {k: {
                "budget": v["budget"],
                "overseas_count": v["overseas_count"],
                "total_players": v["total_players"],
                "squad": v["squad"],
                "colors": v["colors"],
            } for k, v in gs['teams'].items()},
        }
    }

def broadcast_room_state(room_id):
    with rooms_lock:
        _prune_disconnected_locked()
        room = rooms.get(room_id)
        if not room:
            return
        _autosave_room_locked(room)
        payload = serialize_room_state(room)
    socketio.emit('room_state_update', payload, to=room_id)

def _lakh_to_cr_text(text):
    """'...raised to ₹450L...' -> '...raised to ₹4.50 Cr...' (server RTM messages use lakhs)."""
    return re.sub(r"₹\s?(\d+(?:\.\d+)?)\s?L\b", lambda m: f"₹{float(m.group(1)) / 100:.2f} Cr", text or "")

def emit_rtm_announcement(room_id, data):
    """Tell EVERY player in the room what is happening with an RTM card (used / raised / countered / result)."""
    room = rooms.get(room_id)
    if not room or not isinstance(data, dict):
        return
    gs = room.get('game_state') or {}
    pl = (gs.get('current_player') or {}).get('name') or ((gs.get('sold_history') or [{}])[-1].get('name') if gs.get('sold_history') else '')
    st = data.get('status')
    steps = []
    if data.get('rtm_steps'):                                  # AI vs AI resolved in one go
        for stp in data['rtm_steps']:
            steps.append({"text": _lakh_to_cr_text(stp.get('text', '')), "color": stp.get('color', '#FF6B35')})
    elif st in ('rtm_pending', 'rtm_ai_pending'):
        steps.append({"text": f"<b>{data.get('rtm_team')}</b> has an RTM card for this player — highest bid <b>₹{float(data.get('highest_bid', 0)) / 100:.2f} Cr</b> by <b>{data.get('highest_bidder')}</b>", "color": "#F59E0B"})
    elif st == 'rtm_used':
        steps.append({"text": _lakh_to_cr_text(data.get('msg', '')), "color": "#FF6B35"})
    elif st == 'rtm_ai_used_awaiting_user':
        steps.append({"text": f"<b>{data.get('rtm_team')}</b> used RTM and raised to <b>₹{float(data.get('rtm_raised_price', 0)) / 100:.2f} Cr</b>", "color": "#FF6B35"})
    elif st == 'bid_raised':
        steps.append({"text": _lakh_to_cr_text(data.get('msg', '')), "color": "#3B82F6"})
    if not steps:
        return
    plain = re.sub(r"<[^>]+>", "", " → ".join(x['text'] for x in steps))
    socketio.emit('rtm_announcement', {
        "event_id": uuid.uuid4().hex, "player": pl, "steps": steps,
        "team": data.get('rtm_team'), "stage": st or 'result',
    }, to=room_id)
    room['_chat_seq'] = room.get('_chat_seq', 0) + 1
    msg = {"id": room['_chat_seq'], "sid": None, "name": "AUCTION", "team": data.get('rtm_team'),
           "text": f"🎯 RTM · {pl}: {plain}", "ts": int(time.time() * 1000), "system": True}
    chat = room.setdefault('chat', [])
    chat.append(msg)
    if len(chat) > CHAT_HISTORY_LIMIT:
        del chat[:len(chat) - CHAT_HISTORY_LIMIT]
    socketio.emit('chat_message', msg, to=room_id)

def emit_auction_sound(room_id, sound_type):
    """Emit a room-scoped auction sound event with a unique ID for deduplication."""
    if not room_id or sound_type not in ('bid', 'sold'):
        return
    socketio.emit('auction_sound', {
        "type": sound_type,
        "event_id": uuid.uuid4().hex,
    }, to=room_id)

# ─── SEAT POLICY (what happens to a franchise when its owner leaves) ──────────
#   PRIVATE room : seat is reserved for its owner for 10 minutes. AI plays the team meanwhile and the owner
#                  can come back with the Room ID (token-verified) and take the team back.
#   PUBLIC  room : AI plays the team the whole time the owner is away.
#                  minutes 0-5  -> seat RESERVED: only the owner can come back (Room ID + previous franchise +
#                                  saved token or same player name); no other player may join it.
#                  after 5 min  -> seat OPEN: any new player may take it (the AI steps off the team). The owner can
#                                  still come back as long as nobody else has taken the seat.
#                  When a player who took over leaves, the same cycle starts again for that seat.
#                  (A seat nobody comes back to is cleaned up after 30 minutes so empty rooms do not live forever.)
RECONNECT_GRACE_SECONDS = 600          # private-room hold
PRIVATE_HOLD_SECONDS = RECONNECT_GRACE_SECONDS
PUBLIC_HOLD_SECONDS = 300              # public: seat reserved for its owner (AI plays meanwhile)
PUBLIC_AI_SECONDS = 1500               # public: seat open to others; owner may still return until someone takes it (30 min total)


def _seat_total_hold(room):
    return (PUBLIC_HOLD_SECONDS + PUBLIC_AI_SECONDS) if room.get('is_public') else PRIVATE_HOLD_SECONDS


def _seat_phase(room, p, now=None):
    """'online' | 'hold' (public: reserved for its owner, AI plays) | 'ai' (AI plays; public seat is open to new players) | 'expired'."""
    if p.get('connected', True):
        return 'online'
    now = time.time() if now is None else now
    age = now - p.get('disconnected_at', now)
    if room.get('is_public'):
        if age < PUBLIC_HOLD_SECONDS:
            return 'hold'
        if age <= PUBLIC_HOLD_SECONDS + PUBLIC_AI_SECONDS:
            return 'ai'
        return 'expired'
    return 'ai' if age <= PRIVATE_HOLD_SECONDS else 'expired'


def _seat_seconds_left(room, p, now=None):
    """Seconds until the current phase of a disconnected seat ends (0 for online seats)."""
    if p.get('connected', True):
        return 0
    now = time.time() if now is None else now
    age = now - p.get('disconnected_at', now)
    if room.get('is_public') and age < PUBLIC_HOLD_SECONDS:
        return max(0, int(math.ceil(PUBLIC_HOLD_SECONDS - age)))
    return max(0, int(math.ceil(_seat_total_hold(room) - age)))


def _refresh_seat_control_locked(room):
    """Re-derive which franchises are AI-played while their owner is away. True if anything changed."""
    gs = room['game_state']
    held = gs.setdefault('_held_teams', set())
    ai = gs.setdefault('_disconnected_ai_teams', set())
    before = (frozenset(held), frozenset(ai))
    now = time.time()
    for p in room['participants'].values():
        team = p.get('team')
        if not team:
            continue
        ph = _seat_phase(room, p, now)
        if ph in ('hold', 'ai'):                # AI plays for the whole time the owner is away
            ai.add(team); held.discard(team)
        else:                                   # online (or expired, which prune removes)
            held.discard(team); ai.discard(team)
    return before != (frozenset(held), frozenset(ai))


def _team_joinable_by_new_player(room, team):
    """True if a NEW person may take `team`: nobody owns it, or (public room) its owner has been away > 5 minutes."""
    owner = next((p for p in room['participants'].values() if p.get('team') == team), None)
    if owner is None:
        return True
    return bool(room.get('is_public')) and _seat_phase(room, owner) == 'ai'


def _ensure_host_locked(room):
    """Make sure the host is somebody who is actually connected (hand it to the first connected player)."""
    host = room['participants'].get(room['host_sid'])
    if host and host.get('connected', True):
        return False
    for sid, p in room['participants'].items():
        if p.get('connected', True):
            room['host_sid'] = sid
            for s2, q in room['participants'].items():
                q['is_host'] = (s2 == sid)
            if p.get('team') in room['game_state']['teams']:
                room['game_state']['user_team'] = p['team']
            return True
    return False


def _prune_disconnected_locked():
    """Release seats whose hold has run out and keep held/AI control in sync. Returns room ids changed."""
    changed = []
    now = time.time()
    for rid, room in list(rooms.items()):
        stale = [sid for sid, p in room['participants'].items() if _seat_phase(room, p, now) == 'expired']
        for sid in stale:
            part = room['participants'].pop(sid)
            if part.get('team'):
                gs = room['game_state']
                gs['_human_teams'].discard(part['team'])
                gs.setdefault('_disconnected_ai_teams', set()).discard(part['team'])
                gs.setdefault('_held_teams', set()).discard(part['team'])
                _sync_mini_retention_ownership(gs, newly_ai_team=part['team'])
        seat_changed = _refresh_seat_control_locked(room)
        if stale:
            if not room['participants']:
                _save_game_snapshot(room)       # nobody left: keep what every team bought
                rooms.pop(rid, None)
            else:
                changed.append(rid)
        elif seat_changed:
            changed.append(rid)
    return changed

def _auto_pause_sync_locked():
    """No human connected in a running auction -> pause it (timer frozen, nothing is sold while everyone is away);
    the first human who comes back resumes it. A host's own manual pause is never undone automatically.
    Call with rooms_lock + AUCTION_LOCK held. Returns the room ids whose state changed."""
    changed = []
    for rid, room in list(rooms.items()):
        gs = room['game_state']
        anyone = any(p.get('connected', True) for p in room['participants'].values())
        running = bool(room.get('timer_running') or gs.get('current_player'))
        if not anyone and running and not room.get('paused'):
            room['paused'] = True
            room['auto_paused'] = True
            timer_pause(room)
            changed.append(rid)
        elif anyone and room.get('auto_paused'):
            room['auto_paused'] = False
            if room.get('paused'):
                room['paused'] = False
                timer_resume(room)
            changed.append(rid)
    return changed


def room_timer_loop():
    """
    ONE background loop for every room (and nothing else). Per room it:
      1. closes bidding + finalizes (SOLD / UNSOLD) the moment the server deadline passes,
      2. lets AI franchises react through the shared engine (same validation as humans),
      3. publishes whole-second ticks so every client shows the same countdown.
    A room with an RTM decision pending, or paused by the host, is never finalized here.
    """
    while True:
        socketio.sleep(0.25)
        expired_rooms, auto_finalized, tick_payloads, bid_rooms, pruned_rooms = [], [], [], [], []
        try:
            with rooms_lock:
                with AUCTION_LOCK:
                    pruned_rooms = _prune_disconnected_locked()
                    pruned_rooms = list(dict.fromkeys(pruned_rooms + _auto_pause_sync_locked()))
                    now = time.monotonic()
                    for rid, room in list(rooms.items()):
                        gs = room['game_state']
                        if (not room.get('timer_running') or room.get('paused')
                                or not gs.get('current_player') or gs.get('rtm_in_progress')):
                            continue
                        token = _current_game_state.set(gs)
                        try:
                            # every online human owner passed -> wrap up quickly (legacy behaviour)
                            online_humans = (get_human_teams(gs) - gs.get('_disconnected_ai_teams', set())
                                             - gs.get('_held_teams', set()))
                            if (online_humans and online_humans <= gs.get('_passed_teams', set())
                                    and timer_remaining(room) > 3.0):
                                room['timer_deadline'] = now + 3.0

                            remaining = timer_remaining(room)
                            if remaining <= 0:
                                # 1. server-authoritative expiry: sold to highest bidder, or unsold
                                room['timer_running'] = False
                                room['timer_seconds'] = 0
                                with app.app_context():
                                    fin_resp = _finalize_core()
                                    fin_data = fin_resp.get_json(silent=True) or {}
                                final_tick = timer_snapshot(room)
                                final_tick.update({"timer_seconds": 0, "timer_remaining_ms": 0, "timer_running": False})
                                tick_payloads.append((rid, final_tick))
                                if fin_data.get('status') in ('rtm_pending', 'rtm_ai_pending'):
                                    expired_rooms.append(rid)
                                else:
                                    timer_stop(room)
                                    auto_finalized.append((rid, fin_data))
                                continue

                            # 2. AI franchises respond during the live countdown
                            res = None
                            with app.app_context():
                                res = ai_bidding_step_locked(gs, room, now)
                            if res:
                                bid_rooms.append(rid)
                                remaining = timer_remaining(room)

                            # 3. whole-second ticks (and an immediate resync after any accepted bid)
                            sec = int(math.ceil(remaining))
                            if res or room.get('_last_tick_sec') != sec:
                                room['_last_tick_sec'] = sec
                                room['timer_seconds'] = sec
                                tick_payloads.append((rid, timer_snapshot(room)))
                        except Exception as e:
                            print(f"[room timer error] {rid}: {e}")
                        finally:
                            _current_game_state.reset(token)
        except Exception as e:
            print(f"[room timer loop error] {e}")
            continue

        for rid in pruned_rooms:
            broadcast_room_state(rid)
        for rid in bid_rooms:
            broadcast_room_state(rid)
            emit_auction_sound(rid, 'bid')
        for rid, snap in tick_payloads:
            socketio.emit('timer_tick', snap, to=rid)
        for rid, fin_data in auto_finalized:
            broadcast_room_state(rid)
            if fin_data.get('status') == 'completed' and fin_data.get('result_status') == 'sold':
                emit_auction_sound(rid, 'sold')
        for rid in expired_rooms:
            broadcast_room_state(rid)
            socketio.emit('timer_expired', {"room_id": rid}, to=rid)

AUTO_NEXT_GRACE_S = 7.0   # host's browser normally brings the next lot within ~1s; the server steps in after this


def room_autoadvance_loop():
    """Safety net: if nobody brings the next lot (host tab closed / request failed), the server does it
    through the normal host-only start_player route, so every rule and broadcast stays identical."""
    while True:
        socketio.sleep(1.0)
        todo = []
        try:
            with rooms_lock:
                now = time.monotonic()
                for rid, room in list(rooms.items()):
                    gs = room['game_state']
                    if (room.get('paused') or room.get('_autoadv_busy') or not gs.get('auction_started')
                            or gs.get('current_player') or gs.get('rtm_in_progress')
                            or gs.get('phase', 'auction') != 'auction'
                            or '_last_sale_ts' not in gs
                            or not (gs.get('players_pool') or gs.get('additional_set'))):
                        continue
                    if now - gs['_last_sale_ts'] < AUTO_NEXT_GRACE_S:
                        continue
                    host = room['participants'].get(room['host_sid'])
                    if not host:
                        continue
                    room['_autoadv_busy'] = True
                    todo.append((rid, room['host_sid'], host.get('participant_token') or ''))
        except Exception as e:
            print(f"[autoadvance scan error] {e}")
            continue
        for rid, sid, tok in todo:
            try:
                c = app.test_client()
                c.post('/api/start_player', headers={'X-Room-Id': rid, 'X-Participant-Id': sid, 'X-Participant-Token': tok})
            except Exception as e:
                print(f"[autoadvance error] {rid}: {e}")
            finally:
                with rooms_lock:
                    if rid in rooms:
                        rooms[rid]['_autoadv_busy'] = False


def ensure_timer_thread():
    global _timer_thread_started
    if not _timer_thread_started:
        _timer_thread_started = True
        socketio.start_background_task(room_timer_loop)
        socketio.start_background_task(room_autoadvance_loop)

HOST_ONLY_PATHS = {'/api/start_player', '/api/finalize', '/api/reset', '/api/poll', '/api/set_team', '/api/retention/finish'}
SYNC_PATHS = {'/api/start_player', '/api/place_bid', '/api/user_pass', '/api/finalize', '/api/reset', '/api/poll',
              '/api/rtm_exercise', '/api/rtm_increment', '/api/rtm_final_match', '/api/rtm_ai_decide', '/api/rtm_ai_counter', '/api/rtm_ai_final',
              '/api/retention/limit', '/api/retention/select', '/api/retention/confirm', '/api/retention/finish',
              '/api/trades/create', '/api/trades/respond', '/api/trades/cancel'}

@app.route('/health')
def health_check():
    return jsonify({"status": "ok"}), 200


@app.route('/api/public_rooms')
def api_public_rooms():
    out = []
    with rooms_lock:
        _prune_disconnected_locked()
        for rid, room in rooms.items():
            if not (room.get('is_public') or room.get('public')):
                continue
            gs = room['game_state']
            if is_auction_completed(gs):
                continue
            humans = len(get_human_teams(gs))
            total_teams = len(gs.get('teams', {}))
            out.append({
                "room_id": rid,
                "name": room.get('name') or f"Room {rid}",
                "mode": gs.get('auction_mode', 'legacy'),
                "human_count": humans,
                "ai_count": max(0, total_teams - humans),
                "status": "live" if gs.get('auction_started') else "waiting",
                "has_password": bool(room.get('password_hash')),
                "auto_start_at": room.get('auto_start_at'),
            })
    out.sort(key=lambda r: (-r['human_count'], r['status']))
    return jsonify({"rooms": out})


SET_LABELS = {
    "M": "Marquee", "BA": "Batters", "AL": "All-rounders", "WK": "Wicketkeepers", "FA": "Fast bowlers",
    "SP": "Spinners", "UBA": "Uncapped batters", "UAL": "Uncapped all-rounders", "UWK": "Uncapped keepers",
    "UFA": "Uncapped fast bowlers", "USP": "Uncapped spinners",
}


def _set_label(code):
    m = re.fullmatch(r'([A-Za-z]+)(\d+)', str(code or '').strip())
    if not m:
        return str(code or '')
    return f"{code} \u00b7 {SET_LABELS.get(m.group(1).upper(), m.group(1).upper())} {m.group(2)}"


def _previous_price_map():
    if 'prev_prices' not in _market_cache:
        out = {}
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'previous_rosters.json'), encoding='utf-8') as f:
                for team, players in json.load(f).items():
                    for pl in players:
                        if pl.get('price'):
                            out[_price_key(pl['name'])] = (team, int(pl['price']))
        except Exception:
            pass
        _market_cache['prev_prices'] = out
    return _market_cache['prev_prices']


@app.route('/api/lot_info')
def api_lot_info():
    """Everything the live auction screen shows around the current lot: set progress, price context, leaderboard."""
    gs = game_state
    cp = gs.get('current_player')
    sold_n, unsold_n = gs.get('total_sold', 0), gs.get('total_unsold', 0)
    pool = list(gs.get('players_pool', []))
    history = gs.get('sold_history', [])
    sold = [h for h in history if h.get('status') == 'sold' and h.get('team') and h['team'] != 'UNSOLD']
    top_buys = [{"name": h['name'], "team": h['team'], "price": h['price'], "role": h.get('role')}
                for h in sorted(sold, key=lambda h: -h.get('price', 0))[:8]]
    activity = [{"name": h['name'], "team": h['team'], "price": h['price'], "status": h['status']} for h in history[:14]]
    unsold = [{"name": p['name'], "role": p.get('role'), "base_price": p.get('base_price')}
              for p in gs.get('unsold_players', [])][-40:]
    out = {"lot": None, "top_buys": top_buys, "activity": activity, "unsold": unsold,
           "sold": sold_n, "unsold_count": unsold_n}
    if cp:
        total = gs.setdefault('_lots_total', len(pool) + sold_n + unsold_n + 1)
        same_set = [p for p in pool if p.get('set') == cp.get('set')]
        key = _price_key(cp['name'])
        real = real_prices().get(key)
        fair = anchor_price(cp)
        prev = _previous_price_map().get(key)
        low = max(cp.get('base_price', 0), int(round(fair * 0.65 / 25.0)) * 25)
        high = max(low, int(round(fair * 1.25 / 25.0)) * 25)
        out["lot"] = {
            "lot_no": sold_n + unsold_n + 1,
            "lots_total": max(total, sold_n + unsold_n + 1 + len(pool)),
            "set": cp.get('set'),
            "set_label": _set_label(cp.get('set')),
            "set_left": len(same_set) + 1,
            "set_names": [p['name'] for p in same_set][:30],
            "real_price": real,
            "fair_price": fair,
            "expected_low": low,
            "expected_high": high,
            "prev_team": prev[0] if prev else None,
            "prev_price": prev[1] if prev else None,
        }
    return jsonify(out)


@app.route('/api/quick_match', methods=['POST'])
def api_quick_match():
    data = request.get_json(silent=True) or {}
    mode = data.get('mode', 'mega')
    if mode not in AUCTION_MODES:
        mode = 'mega'
    if mode in RETENTION_MODES:
        mode = 'legacy'          # quick match starts on a clock with no host to close a retention screen
    with rooms_lock:
        candidates = [
            (rid, r) for rid, r in rooms.items()
            if (r.get('is_public') or r.get('public')) and not r.get('password_hash')
            and not r['game_state'].get('auction_started')
            and not is_auction_completed(r['game_state'])
            and len(get_human_teams(r['game_state'])) < len(r['game_state'].get('teams', {}))
        ]
        if candidates:
            candidates.sort(key=lambda item: -len(get_human_teams(item[1]['game_state'])))
            rid, room = candidates[0]
            return jsonify({"status": "joined", "room_id": rid, "auto_start_at": room.get('auto_start_at')})
        rid = ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))
        gs = create_fresh_game_state(mode)
        if mode == 'mega' or mode in INTL_MODES:
            rtm_limit = parse_rtm_limit(data.get('rtm_limit'), default=(0 if mode in INTL_MODES else 4))
            gs['rtm_max_cards'] = rtm_limit
            gs['rtm_cards_available'] = {t: rtm_limit for t in gs['teams']}
        gs['_is_multiplayer_room'] = True
        rooms[rid] = {
            "id": rid,
            "name": f"Quick Match {rid}",
            "public": True,
            "is_public": True,
            "chat": [],
            "created_at": time.time(),
            "password_hash": None,
            "host_sid": None,
            "participants": {},
            "game_state": gs,
            "timer_running": False,
            "timer_seconds": 10,
            "bid_timer_seconds": 10,
            "timer_deadline": 0.0,
            "timer_seq": 0,
            "paused": False,
            "auto_start_at": time.time() + 60,
        }
        return jsonify({"status": "created", "room_id": rid, "auto_start_at": rooms[rid]["auto_start_at"]})


def _rate_xi(xi_players, impact_player=None):
    warnings = []
    os_count = sum(1 for p in xi_players if p.get("is_overseas"))
    if len(xi_players) != 11:
        warnings.append(f"Playing XI must have 11 players (got {len(xi_players)}).")
    os_limit = get_mode_rules(game_state.get("auction_mode")).get("max_xi_overseas", 4)
    if os_count > os_limit:
        warnings.append(f"Max {os_limit} overseas players allowed in Playing XI (got {os_count}).")
    roles = [str(p.get("role", "")).lower() for p in xi_players]
    has_wk = any("wk" in r or "keeper" in r for r in roles)
    bowl_opts = sum(1 for r in roles if "bowl" in r or "all" in r)
    if not has_wk:
        warnings.append("No wicketkeeper selected in Playing XI.")
    if bowl_opts < 5:
        warnings.append(f"Only {bowl_opts} bowling options (recommend at least 5).")

    bat_pts = min(100, 55 + sum(4 for r in roles if "bat" in r or "wk" in r or "all" in r))
    bowl_pts = min(100, 50 + bowl_opts * 8)
    bal_pts = max(40, 100 - len(warnings) * 15)
    order_pts = 85 if len(xi_players) == 11 else 60
    overall = round((bat_pts + bowl_pts + bal_pts + order_pts) / 4, 1)
    strength = "Strong balanced XI" if not warnings else "Needs balance: " + "; ".join(warnings)
    return {
        "valid": len(xi_players) == 11 and os_count <= os_limit,
        "warnings": warnings,
        "breakdown": {
            "batting": bat_pts,
            "bowling": bowl_pts,
            "balance": bal_pts,
            "batting_order": order_pts,
            "overall": overall,
        },
        "explanation": strength,
        "impact_player": impact_player,
    }


def best_xi(squad, os_limit):
    """Pick a sensible XI for a franchise that has not chosen one: a keeper, five bowling options, then price."""
    ranked = sorted(squad, key=lambda p: -(p.get("price") or 0))
    xi, overseas = [], 0

    def take(match, count):
        nonlocal overseas
        for p in ranked:
            if count <= 0 or len(xi) >= 11:
                return
            if p in xi or not match(str(p.get("role", "")).lower()) or (p.get("is_overseas") and overseas >= os_limit):
                continue
            xi.append(p)
            overseas += 1 if p.get("is_overseas") else 0
            count -= 1

    take(lambda r: "wk" in r or "keeper" in r, 1)
    take(lambda r: "bowl" in r or "all" in r, 5)
    take(lambda r: True, 11)
    return xi


def _post_auction_actor():
    """(is_host, team) for the caller. Solo players are always the host."""
    is_host, team, err = _resolve_retention_actor(game_state)
    return is_host, team, err


def _fill_squads():
    """Top every squad up to 18 with unsold players at base price."""
    unsold = game_state.get("unsold_players", [])
    for data in game_state.get("teams", {}).values():
        for p in sorted(list(unsold), key=lambda p: -(p.get("base_price") or 0)):
            if len(data["squad"]) >= 18:
                break
            if p not in unsold or (p.get("is_overseas") and sum(bool(q.get("is_overseas")) for q in data["squad"]) >= 8):
                continue
            unsold.remove(p)
            price = p.get("base_price") or 30
            data["squad"].append(dict(p, price=price))
            data["budget"] = max(0, data.get("budget", 0) - price)
            data["total_players"] = len(data["squad"])
            data["overseas_count"] = sum(bool(q.get("is_overseas")) for q in data["squad"])


def _sheet_ok(team, sheets):
    by = {p["name"]: p for p in game_state["teams"][team]["squad"]}
    os_limit = get_mode_rules(game_state.get("auction_mode")).get("max_xi_overseas", 4)
    for kind, label in (("bat", "Batting first"), ("bowl", "Bowling first")):
        s = (sheets or {}).get(kind) or {}
        xi, subs = s.get("xi") or [], s.get("subs") or []
        names = xi + subs
        if len(xi) != 11 or len(subs) != 5:
            return f"{label}: pick 11 players and 5 impact options"
        if len(set(names)) != 16 or any(n not in by for n in names):
            return f"{label}: use 16 different players from your squad"
        if sum(bool(by[n].get("is_overseas")) for n in xi) > os_limit:
            return f"{label}: maximum {os_limit} overseas in the XI"
        if not any(match_sim.keeps(by[n]) for n in xi):
            return f"{label}: the XI needs a wicketkeeper"
        if sum(match_sim.bowls(by[n]) for n in xi + subs) < 5:
            return f"{label}: pick at least 5 bowling options"
    return ""


def _xi_table():
    saved = game_state.get("post_auction_xi", {})
    table = {}
    for team, data in game_state.get("teams", {}).items():
        squad = data.get("squad", [])
        chosen = team in saved and not _sheet_ok(team, saved[team])
        sheets = saved[team] if chosen else {k: match_sim.auto_sheet(squad, k) for k in ("bat", "bowl")}
        if len(sheets["bat"]["xi"]) == 11 and len(sheets["bowl"]["xi"]) == 11:
            by = {p["name"]: p for p in squad}
            table[team] = dict(sheets, chosen=chosen, rating=_rate_xi([by[n] for n in sheets["bat"]["xi"]]))
    return table


def _waiting_teams():
    humans = get_human_teams(game_state) if request.headers.get('X-Room-Id') else {game_state.get("user_team")}
    table = _xi_table()
    return sorted(t for t in humans if t in game_state["teams"] and not table.get(t, {}).get("chosen"))


def _seed_order(size):
    """Slot order for a knockout of `size` (a power of two): 1 v last, and the top two only meet in the final."""
    order = [1]
    while len(order) < size:
        total = len(order) * 2 + 1
        order = [x for seed in order for x in (seed, total - seed)]
    return order


def _knockout_scores(table):
    """XI rating first, then squad depth and money invested to separate close sides."""
    scores = {}
    for t, d in game_state.get("teams", {}).items():
        sq = d.get("squad", [])
        if t in table:
            scores[t] = round(table[t]["rating"]["breakdown"]["overall"] + len(sq) * 0.4
                              + sum(p.get("price") or 0 for p in sq) / 2000, 1)
    return scores


def draw_bracket(table):
    scores = _knockout_scores(table)
    seeds = sorted(scores, key=lambda t: (-scores[t], t))
    size = 2
    while size < len(seeds):
        size *= 2
    slots = [seeds[n - 1] if n <= len(seeds) else None for n in _seed_order(size)]
    first = []
    for a, b in zip(slots[::2], slots[1::2]):
        a, b = (a, b) if a else (b, a)
        first.append({"a": a, "b": b, "winner": None if b else a, "why": "" if b else f"{a} has a bye."})
    return {"rounds": [first], "champion": None, "seeds": seeds}


def _decide_match(match, table, scores, votes, method):
    a, b = match["a"], match["b"]
    if a not in table or b not in table:            # trades can leave a side unable to field eleven
        winner = a if a in table else b
        return winner, f"{winner} goes through: the other side cannot field eleven."
    tally = {a: 0, b: 0}
    for pick in votes.values():
        if pick in tally:
            tally[pick] += 1
    if method == "vote" and tally[a] != tally[b]:
        winner = max(tally, key=tally.get)
        return winner, f"{winner} won the vote {max(tally.values())}-{min(tally.values())}."
    squads = {t: game_state["teams"][t]["squad"] for t in (a, b)}
    winner, text = match_sim.play(a, b, squads, table)
    return winner, ("Vote level. " if method == "vote" else "") + text


def play_round(bracket, table, method):
    """Decide every open match of the current round, then pair the winners."""
    scores = _knockout_scores(table)
    current = bracket["rounds"][-1]
    votes = game_state.get("knockout_votes", {})
    for i, match in enumerate(current):
        if not match["winner"]:
            match["winner"], match["why"] = _decide_match(match, table, scores, votes.get(str(i), {}), method)
    game_state["knockout_votes"] = {}
    winners = [m["winner"] for m in current]
    if len(winners) == 1:
        bracket["champion"] = winners[0]
        game_state["knockout_result"] = {"winner": winners[0], "why_won": current[0]["why"], "scores": scores}
    else:
        bracket["rounds"].append([{"a": a, "b": b, "winner": None, "why": ""}
                                  for a, b in zip(winners[::2], winners[1::2])])


@app.before_request
def bind_room_context():
    if request.path == '/health' or request.path.startswith('/static/'):
        return
    room_id = request.headers.get('X-Room-Id') or request.args.get('room_id')
    if room_id:
        with rooms_lock:
            room = rooms.get(room_id)
            if not room:
                return jsonify({"status": "fail", "msg": "Room not found"}), 404
            sid = request.headers.get('X-Participant-Id')
            tok = (request.headers.get('X-Participant-Token') or '').strip()
            part = room['participants'].get(sid) if sid else None
            if sid and part:
                expected_tok = part.get('participant_token')
                if expected_tok and (request.method != 'GET' or tok) and tok != expected_tok:
                    return jsonify({"status": "fail", "msg": "Participant authentication failed"}), 403
            if request.path in HOST_ONLY_PATHS and (not part or sid != room['host_sid']):
                return jsonify({"status": "fail", "msg": "Only the host can control the auction"}), 403
            if room.get('paused'):
                if request.path in ('/api/place_bid', '/api/start_player', '/api/user_pass'):
                    return jsonify({"status": "fail", "msg": "Auction is paused by host"}), 409
                if request.path == '/api/poll':
                    return jsonify({"action": "wait", "paused": True})
            g._cg_token = _current_game_state.set(room['game_state'])
    else:
        # Lazy creation: only allocate a solo game on real game API endpoints (not /, /health, static, or initial GET /api/init)
        if not request.path.startswith('/api/'):
            return
        raw_hdr = (request.headers.get('X-Client-Id') or '').strip()
        raw_cookie = (request.cookies.get('ipl_client_id') or '').strip()
        client_id = None
        if raw_hdr and re.fullmatch(r'[A-Za-z0-9_-]{8,64}', raw_hdr):
            client_id = raw_hdr
        elif raw_cookie and re.fullmatch(r'[A-Za-z0-9_-]{8,64}', raw_cookie):
            client_id = raw_cookie

        is_init_get = (request.path == '/api/init' and request.method == 'GET')
        now = time.monotonic()
        with SOLO_LOCK:
            _prune_solo_games_locked(now)
            entry = SOLO_GAMES.get(client_id) if client_id else None
            if entry is None:
                if is_init_get:
                    return
                ip = request.remote_addr or 'unknown'
                times = [t for t in _SOLO_IP_CREATES.get(ip, []) if now - t < SOLO_IP_WINDOW]
                if len(times) >= SOLO_IP_LIMIT:
                    return jsonify({"status": "fail", "msg": "Too many new solo games from this IP; try again later"}), 429
                if len(SOLO_GAMES) >= SOLO_MAX_GAMES:
                    return jsonify({"status": "fail", "msg": "Server solo capacity reached; please try again shortly"}), 503
                if not client_id:
                    client_id = uuid.uuid4().hex
                    g._set_solo_cookie = client_id
                times.append(now)
                _SOLO_IP_CREATES[ip] = times
                entry = {
                    "game_state": create_fresh_game_state(),
                    "holder": _new_solo_holder(),
                    "last_seen": now,
                }
                SOLO_GAMES[client_id] = entry
            else:
                entry["last_seen"] = now
        g._solo_entry = entry
        g._cg_token = _current_game_state.set(entry["game_state"])


@app.teardown_request
def unbind_room_context(exc=None):
    token = getattr(g, '_cg_token', None)
    if token is not None:
        _current_game_state.reset(token)
        g._cg_token = None

@app.after_request
def sync_room_after_request(response):
    solo_cid = getattr(g, '_set_solo_cookie', None)
    if solo_cid:
        response.set_cookie(
            'ipl_client_id',
            solo_cid,
            httponly=True,
            samesite='Lax',
            secure=request.is_secure,
            max_age=86400 * 7,
        )
    room_id = request.headers.get('X-Room-Id') or request.args.get('room_id')
    if room_id and request.path in SYNC_PATHS and response.status_code == 200:
        should_broadcast = True
        sound_type = None
        data = response.get_json(silent=True) or {}
        if request.path == '/api/poll':
            should_broadcast = (data.get('action') == 'bid')
            if should_broadcast:
                sound_type = 'bid'
        elif request.path == '/api/place_bid':
            should_broadcast = (data.get('status') == 'success')
            if should_broadcast:
                sound_type = 'bid'
        elif request.path in {
            '/api/finalize', '/api/rtm_exercise', '/api/rtm_increment',
            '/api/rtm_final_match', '/api/rtm_ai_decide', '/api/rtm_ai_counter', '/api/rtm_ai_final'
        }:
            if data.get('status') == 'completed' and (
                data.get('result_status') == 'sold'
                or (data.get('result_status') is None and data.get('winner'))
            ):
                sound_type = 'sold'
        if should_broadcast:
            with rooms_lock:
                room = rooms.get(room_id)
                if room and request.path in {'/api/finalize', '/api/reset'}:
                    timer_stop(room)          # starting / resetting the clock happens in the handlers
            broadcast_room_state(room_id)
            if sound_type:
                emit_auction_sound(room_id, sound_type)
            if request.path in {'/api/finalize', '/api/rtm_exercise', '/api/rtm_increment',
                                '/api/rtm_final_match', '/api/rtm_ai_decide', '/api/rtm_ai_counter', '/api/rtm_ai_final'}:
                try:
                    emit_rtm_announcement(room_id, data)
                except Exception as _e:
                    logging.getLogger(__name__).warning("rtm announcement failed: %s", _e)
    return response


@socketio.on('connect')
def on_connect():
    ensure_timer_thread()


@socketio.on('list_public_rooms')
def on_list_public_rooms():
    with rooms_lock:
        _prune_disconnected_locked()
        public_list = []

        for r in rooms.values():
            if not r.get('is_public') or is_auction_completed(r['game_state']):
                continue

            available_teams = [
                t for t in r['game_state']['teams']
                if _team_joinable_by_new_player(r, t)
            ]

            open_seats = [
                {"team": p['team'], "seconds_left": _seat_seconds_left(r, p)}
                for p in r['participants'].values()
                if p.get('team') and _seat_phase(r, p) == 'ai'
            ]

            held_seats = [
                {"team": p['team'], "seconds_left": _seat_seconds_left(r, p)}
                for p in r['participants'].values()
                if p.get('team') and _seat_phase(r, p) == 'hold'
            ]

            public_list.append({
                "room_id": r['id'],
                "room_name": r['name'],
                "has_password": bool(r.get('password_hash')),
                "participants_count": len([
                    p for p in r['participants'].values()
                    if p.get('connected', True)
                ]),
                "available_teams": available_teams,
                "available_count": len(available_teams),
                "open_seats": open_seats,
                "held_seats": held_seats,
                "auction_started": r['game_state'].get('auction_started', False),
                "host_name": r['participants'].get(
                    r['host_sid'], {}
                ).get('name', 'Host')
            })

    emit('public_rooms_list', {"rooms": public_list})


REACTION_EMOJIS = ('🔥', '😂', '👏', '😱', '💰', '🏏', '😭', '🤝')
REACTION_MIN_INTERVAL = 0.35


def _room_password_ok(room, supplied):
    """True when the room has no password, or the supplied one matches."""
    h = room.get('password_hash')

    if not h:
        return True

    from werkzeug.security import check_password_hash
    return check_password_hash(h, (supplied or '').strip()[:32])


def _clean_label(raw, fallback, max_len):
    """Strip HTML-unsafe and control characters from user-supplied labels."""
    cleaned = re.sub(r'[<>&"\'`\x00-\x1f]', '', str(raw or '')).strip()
    return (cleaned or fallback)[:max_len]


@socketio.on('create_room')
def on_create_room(data):
    ensure_timer_thread()
    data = data or {}

    display_name = _clean_label(data.get('name'), 'Host', 24)
    room_name = _clean_label(data.get('room_name'), f"{display_name}'s Auction", 36)
    is_public = bool(data.get('is_public', False))
    custom_id = (data.get('room_id') or '').strip().upper()[:12]
    team = data.get('team')

    raw_mode = data.get('mode')
    mode = (
        raw_mode.strip().lower()
        if isinstance(raw_mode, str) and raw_mode.strip()
        else 'legacy'
    )

    if mode not in AUCTION_MODES:
        emit('room_error', {"msg": f"Invalid auction mode: {mode}"})
        return

    bid_timer = normalize_timer_choice(data.get('bid_timer_seconds', 10))
    room_password = (data.get('password') or '').strip()[:32]

    with rooms_lock:
        room_id = (
            custom_id
            if (custom_id and custom_id not in rooms)
            else generate_room_id()
        )

        gs = create_fresh_game_state(mode)
        gs['_is_multiplayer_room'] = True

        rtm_limit = 4

        if mode in ('mega', 'mega_retain') or mode in INTL_MODES:
            rtm_limit = parse_rtm_limit(data.get('rtm_limit'), default=(0 if mode in INTL_MODES else 4))
            gs['rtm_max_cards'] = rtm_limit

        if mode == 'mega' or mode in INTL_MODES:
            gs['rtm_cards_available'] = {
                t: rtm_limit for t in gs['teams']
            }

        gs['bid_timer_seconds'] = bid_timer
        gs['marquee_rules'] = parse_marquee(data.get('marquee'))

        if team:
            gs['user_team'] = team
            gs['_human_teams'].add(team)

        if mode in RETENTION_MODES:
            run_ai_retention(gs)

        host_token = secrets.token_urlsafe(24)

        rooms[room_id] = {
            "id": room_id,
            "name": room_name,
            "is_public": is_public,
            "host_sid": request.sid,
            "original_host_token": host_token,
            "participants": {
                request.sid: {
                    "sid": request.sid,
                    "name": display_name,
                    "team": team,
                    "is_host": True,
                    "connected": True,
                    "participant_token": host_token,
                }
            },
            "game_state": gs,
            "bid_timer_seconds": bid_timer,
            "timer_seconds": bid_timer,
            "timer_running": False,
            "paused": False,
            "created_at": time.time(),
            "chat": [],
        }

        if room_password:
            from werkzeug.security import generate_password_hash
            rooms[room_id]["password_hash"] = generate_password_hash(room_password)

        sid_to_room[request.sid] = room_id
        payload = serialize_room_state(rooms[room_id])

    join_room(room_id)
    emit('room_joined', {**payload, "participant_token": host_token})


def _reclaim_participant_locked(room, room_id, old_sid, new_sid):
    """Move an existing participant seat to a new Socket.IO sid without resetting auction state."""
    old = room['participants'].pop(old_sid)
    sid_to_room.pop(old_sid, None)

    old.update({"sid": new_sid, "connected": True})
    old.pop('disconnected_at', None)
    room['participants'][new_sid] = old

    is_orig_host = (
        room.get('original_host_token')
        and old.get('participant_token') == room.get('original_host_token')
    )

    if room['host_sid'] == old_sid or is_orig_host:
        room['host_sid'] = new_sid

        for s, p in room['participants'].items():
            p['is_host'] = (s == new_sid)

        team = old.get('team')
        if team and team in room['game_state']['teams']:
            room['game_state']['user_team'] = team

    if old.get('team'):
        room['game_state']['_human_teams'].add(old['team'])

        room['game_state'].setdefault(
            '_disconnected_ai_teams', set()
        ).discard(old['team'])

        room['game_state'].setdefault(
            '_held_teams', set()
        ).discard(old['team'])

        _sync_mini_retention_ownership(
            room['game_state'],
            newly_human_team=old['team']
        )

    sid_to_room[new_sid] = room_id
    _ensure_host_locked(room)

    return old


@socketio.on('join_room_event')
def on_join_room(data):
    ensure_timer_thread()
    data = data or {}
    room_id = (data.get('room_id') or '').strip().upper()
    display_name = _clean_label(data.get('name'), 'Player', 24)
    team = (data.get('team') or '').strip().upper() or None
    token = (data.get('token') or data.get('participant_token') or '').strip()

    with rooms_lock:
        _prune_disconnected_locked()
        room = rooms.get(room_id)
        if not room:
            emit('room_error', {"msg": f"Room '{room_id}' not found or has expired."})
            return
        if is_auction_completed(room['game_state']):
            emit('room_error', {"msg": f"Room '{room_id}' auction has already completed."})
            return
        if display_name.lower() in room.get('kicked_names', set()):
            emit('room_error', {"msg": "The host removed you from this room."})
            return
        if team and team not in room['game_state']['teams']:
            emit('room_error', {"msg": f"Franchise '{team}' is not valid for room '{room_id}'."})
            return

        # Token-verified reclaim (handles reconnects / refreshes safely without name-only auth)
        if token:
            reclaim_sid = next(
                (sid for sid, p in room['participants'].items()
                 if p.get('participant_token') == token and (not team or p.get('team') == team)),
                None
            )
            if reclaim_sid:
                old = _reclaim_participant_locked(room, room_id, reclaim_sid, request.sid)
                payload = serialize_room_state(room)
                join_room(room_id)
                emit('room_joined', {**payload, "participant_token": old.get('participant_token')})
                socketio.emit('room_state_update', payload, to=room_id)
                return

        if not _room_password_ok(room, data.get('password')):
            emit('room_error', {"msg": "This room is password protected - enter the correct room password."
                                       if not (data.get('password') or '').strip() else "Wrong room password."})
            return

        owner_entry = next(((sid, p) for sid, p in room['participants'].items() if p.get('team') == team), None)
        if owner_entry:
            owner_sid, owner = owner_entry
            phase = _seat_phase(room, owner)
            left = _seat_seconds_left(room, owner)
            if room.get('is_public') and phase == 'ai':
                # PUBLIC room, owner away > 5 min: the seat is open - this player takes it and the AI steps off the team.
                room['participants'].pop(owner_sid, None)
                sid_to_room.pop(owner_sid, None)
                room['game_state'].setdefault('_held_teams', set()).discard(team)
                room['game_state'].setdefault('_disconnected_ai_teams', set()).discard(team)
            elif phase == 'hold':
                emit('room_error', {"msg": f"{team}'s owner left just now - the seat is reserved for them for "
                                           f"{left // 60}:{left % 60:02d} more (AI is playing meanwhile). Pick another franchise or try again after that."})
                return
            elif phase == 'ai':
                emit('room_error', {"msg": f"Franchise {team} is reserved for its owner ({left // 60}:{left % 60:02d} left). "
                                           f"Owners come back with 'Rejoin Existing Auction' and the Room ID."})
                return
            else:
                emit('room_error', {"msg": f"Franchise {team} is already occupied in this room."})
                return

        new_token = secrets.token_urlsafe(24)
        room['participants'][request.sid] = {
            "sid": request.sid,
            "name": display_name,
            "team": team,
            "is_host": False,
            "connected": True,
            "participant_token": new_token,
        }
        if team:
            room['game_state']['_human_teams'].add(team)
            room['game_state'].setdefault('_disconnected_ai_teams', set()).discard(team)
            _sync_mini_retention_ownership(room['game_state'], newly_human_team=team)
        sid_to_room[request.sid] = room_id
        _ensure_host_locked(room)
        payload = serialize_room_state(room)

    join_room(room_id)
    emit('room_joined', {**payload, "participant_token": new_token})
    socketio.emit('room_state_update', payload, to=room_id)

@socketio.on('rejoin_room_event')
def on_rejoin_room(data):
    """Rejoin an existing auction room with the Room ID + the private session token (franchise is optional)."""
    ensure_timer_thread()
    data = data or {}
    room_id = (data.get('room_id') or '').strip().upper()
    team = (data.get('team') or '').strip().upper()
    token = (data.get('token') or data.get('participant_token') or '').strip()
    typed_name = (data.get('name') or '').strip()[:24]

    if not room_id:
        emit('room_error', {"msg": "Please enter a valid Room ID to rejoin."})
        return

    with rooms_lock:
        _prune_disconnected_locked()
        room = rooms.get(room_id)
        if not room:
            emit('room_error', {"msg": f"Room '{room_id}' not found or has expired."})
            return
        if is_auction_completed(room['game_state']):
            emit('room_error', {"msg": f"Auction in room '{room_id}' has already completed. "
                                       f"You can still download your team PDF from the lobby."})
            return
        if team and team not in room['game_state']['teams']:
            emit('room_error', {"msg": f"Invalid franchise '{team}'."})
            return

        # 1) the private token identifies the seat - the franchise does not have to be typed in again
        seat = None
        if token:
            seat = next(((sid, p) for sid, p in room['participants'].items()
                         if p.get('participant_token') == token and p.get('team')), None)
        if seat:
            owner_sid, owner = seat
            if team and owner.get('team') != team:
                emit('room_error', {"msg": f"Your saved seat in room '{room_id}' is {owner.get('team')}, not {team}."})
                return
        else:
            # 2) no valid token: keep the safe diagnostics (ownership is never granted on a name alone)
            if not team:
                emit('room_error', {"msg": "This browser has no saved seat for that room. Pick your previous franchise - "
                                           "and rejoin from the original browser/session."})
                return
            if not _room_password_ok(room, data.get('password')):
                emit('room_error', {"msg": "Wrong or missing room password."})
                return
            existing = [(sid, p) for sid, p in room['participants'].items() if p.get('team') == team]
            if not existing:
                emit('room_error', {"msg": f"No disconnected seat found for {team} in room '{room_id}'. "
                                           f"It may have been taken by another player or the hold has ended."})
                return
            owner_sid, owner = existing[0]
            if owner.get('connected', True):
                emit('room_error', {"msg": f"Franchise {team} is currently occupied by another participant."})
                return
            # Room ID + previous franchise: the seat is verified by the player name used when joining
            # (the saved browser token is the stronger check and is used first when available).
            if not typed_name or typed_name.casefold() != (owner.get('name') or '').strip().casefold():
                emit('room_error', {"msg": f"To take {team} back, enter the same player name you used when you joined "
                                           f"(or rejoin from the original browser)."})
                return

        restored = _reclaim_participant_locked(room, room_id, owner_sid, request.sid)
        _refresh_seat_control_locked(room)
        payload = serialize_room_state(room)

    join_room(room_id)
    emit('room_joined', {**payload, "participant_token": restored.get('participant_token')})
    socketio.emit('room_state_update', payload, to=room_id)

@socketio.on('select_team')
def on_select_team(data):
    team = ((data or {}).get('team') or '').strip().upper() or None
    room_id = sid_to_room.get(request.sid)
    if not room_id:
        return
    with rooms_lock:
        _prune_disconnected_locked()
        room = rooms.get(room_id)
        if not room or request.sid not in room['participants']:
            return
        if team is not None and team not in room['game_state']['teams']:
            emit('room_error', {"msg": f"Franchise {team} is not valid for this room."})
            return
        taken = {p['team'] for sid, p in room['participants'].items() if sid != request.sid and p.get('team')}
        if team in taken:
            emit('room_error', {"msg": f"Franchise {team} is already taken."})
            return
        old_team = room['participants'][request.sid].get('team')
        if old_team:
            room['game_state']['_human_teams'].discard(old_team)
        room['participants'][request.sid]['team'] = team
        if team:
            room['game_state']['_human_teams'].add(team)
        if room['participants'][request.sid]['is_host'] and team:
            room['game_state']['user_team'] = team
        _sync_mini_retention_ownership(room['game_state'], newly_human_team=team, newly_ai_team=old_team)
        payload = serialize_room_state(room)
    socketio.emit('room_state_update', payload, to=room_id)

@socketio.on('set_bid_timer')
def on_set_bid_timer(data):
    """Host-only, allowed before the auction and while it runs. Applies from the NEXT bid; the running countdown is untouched."""
    room_id = sid_to_room.get(request.sid)
    if not room_id:
        return
    data = data or {}
    raw = data.get('seconds', data.get('bid_timer_seconds'))
    try:
        seconds = int(str(raw).strip())
    except (TypeError, ValueError):
        seconds = None
    if seconds not in TIMER_CHOICES:
        emit('bid_timer_changed', {"ok": False, "msg": "Bid timer must be 5 or 10 seconds."})
        return
    with rooms_lock:
        _prune_disconnected_locked()
        room = rooms.get(room_id)
        if not room or request.sid not in room['participants']:
            return
        if room['host_sid'] != request.sid:
            emit('bid_timer_changed', {"ok": False, "msg": "Only the host can change the bid timer."})
            return
        with AUCTION_LOCK:
            previous = int(room.get('bid_timer_seconds', 10))
            apply_bid_timer_setting(room, seconds)
            running = bool(room.get('timer_running'))
            by_name = (room['participants'].get(request.sid) or {}).get('name', 'Host')
            payload = serialize_room_state(room)
    socketio.emit('room_state_update', payload, to=room_id)
    if seconds != previous:
        socketio.emit('bid_timer_changed', {
            "ok": True, "bid_timer_seconds": seconds, "previous": previous,
            "applies": "next_bid" if running else "now",
            "by": by_name,
        }, to=room_id)

@socketio.on('kick_player')
def on_kick_player(data):
    """Host-only: remove a human player from the room. Their franchise goes back to the AI and they cannot rejoin by name."""
    room_id = sid_to_room.get(request.sid)
    if not room_id:
        return
    team = ((data or {}).get('team') or '').strip().upper()
    target_sid = None
    with rooms_lock:
        room = rooms.get(room_id)
        if not room or room['host_sid'] != request.sid:
            emit('room_error', {"msg": "Only the host can remove players."})
            return
        target_sid = next((sid for sid, p in room['participants'].items() if p.get('team') == team and sid != request.sid), None)
        if not target_sid:
            emit('room_error', {"msg": "That franchise has no other human player."})
            return
        part = room['participants'].pop(target_sid)
        room.setdefault('kicked_names', set()).add((part.get('name') or '').strip().lower())
        gs = room['game_state']
        with AUCTION_LOCK:
            gs['_human_teams'].discard(team)
            gs.get('_passed_teams', set()).discard(team)
            _sync_mini_retention_ownership(gs, newly_ai_team=team)
            _refresh_seat_control_locked(room)
        payload = serialize_room_state(room)
        name = part.get('name') or 'Player'
    socketio.emit('kicked', {"msg": "The host removed you from the room."}, to=target_sid)
    sid_to_room.pop(target_sid, None)
    try:
        socketio.server.leave_room(target_sid, room_id, namespace='/')
    except Exception:
        pass
    socketio.emit('room_state_update', payload, to=room_id)
    socketio.emit('room_toast', {"msg": f"{name} ({team}) was removed by the host. AI now plays {team}."}, to=room_id)

@socketio.on('toggle_pause')
def on_toggle_pause():
    room_id = sid_to_room.get(request.sid)
    if not room_id:
        return
    with rooms_lock:
        _prune_disconnected_locked()
        room = rooms.get(room_id)
        if not room or room['host_sid'] != request.sid:
            return
        with AUCTION_LOCK:
            room['paused'] = not room['paused']
            room['auto_paused'] = False          # a manual toggle by the host always wins over the auto-pause
            if room['paused']:
                timer_pause(room)             # freeze the remaining time
            else:
                timer_resume(room)            # continue from the frozen remaining time
        payload = serialize_room_state(room)
    socketio.emit('room_state_update', payload, to=room_id)

# ─── LIVE ROOM CHAT ───────────────────────────────────────────────────────────
CHAT_MAX_LEN = 200
CHAT_HISTORY_LIMIT = 100
CHAT_MIN_INTERVAL = 0.6   # seconds between messages per participant (anti-spam)

def _chat_history_payload(room):
    return {"messages": list(room.get('chat', []))[-CHAT_HISTORY_LIMIT:]}

@socketio.on('chat_history')
def on_chat_history():
    room_id = sid_to_room.get(request.sid)
    if not room_id:
        return
    with rooms_lock:
        _prune_disconnected_locked()
        room = rooms.get(room_id)
        if not room or request.sid not in room['participants']:
            return
        payload = _chat_history_payload(room)
    emit('chat_history', payload)

@socketio.on('chat_message')
def on_chat_message(data):
    room_id = sid_to_room.get(request.sid)
    if not room_id:
        return
    text = ''
    if isinstance(data, dict):
        text = data.get('text') or ''
    text = ' '.join(str(text).split())[:CHAT_MAX_LEN]   # collapse whitespace, cap length
    if not text:
        return
    with rooms_lock:
        _prune_disconnected_locked()
        room = rooms.get(room_id)
        if not room:
            return
        part = room['participants'].get(request.sid)
        if not part:
            return
        now = time.time()
        if now - part.get('_last_chat', 0) < CHAT_MIN_INTERVAL:
            return
        part['_last_chat'] = now
        room['_chat_seq'] = room.get('_chat_seq', 0) + 1
        msg = {
            "id": room['_chat_seq'],
            "sid": request.sid,
            "name": part.get('name') or 'Player',
            "team": part.get('team'),
            "text": text,
            "ts": int(now * 1000),
        }
        chat = room.setdefault('chat', [])
        chat.append(msg)
        if len(chat) > CHAT_HISTORY_LIMIT:
            del chat[:len(chat) - CHAT_HISTORY_LIMIT]
    socketio.emit('chat_message', msg, to=room_id)

@socketio.on('reaction')
def on_reaction(data):
    """Emoji reaction: broadcast only (not stored in chat). Whitelisted + rate-limited per participant."""
    room_id = sid_to_room.get(request.sid)
    if not room_id:
        return
    emoji = data.get('emoji') if isinstance(data, dict) else None
    if emoji not in REACTION_EMOJIS:
        return
    with rooms_lock:
        room = rooms.get(room_id)
        part = room['participants'].get(request.sid) if room else None
        if not part:
            return
        now = time.time()
        if now - part.get('_last_reaction', 0) < REACTION_MIN_INTERVAL:
            return
        part['_last_reaction'] = now
        name = part.get('name') or 'Player'
        team = part.get('team')
    socketio.emit('reaction', {"emoji": emoji, "name": name, "team": team}, to=room_id)

@socketio.on('disconnect')
def on_disconnect():
    room_id = sid_to_room.pop(request.sid, None)
    if not room_id:
        return
    with rooms_lock:
        _prune_disconnected_locked()
        room = rooms.get(room_id)
        if not room:
            return
        participant = room['participants'].get(request.sid)
        if participant:
            # Keep the seat for its owner. Private: AI plays at once (10-min hold). Public: seat is OPEN for 5 min
            # (no bids from that team), then AI plays for 5 more minutes; owner may return any time before that ends.
            participant['connected'] = False
            participant['disconnected_at'] = time.time()
            _refresh_seat_control_locked(room)
        connected = [sid for sid, p in room['participants'].items() if p.get('connected', True)]
        if not connected:
            # nobody online: keep the room and timer running during grace period; prune loop cleans up later
            _save_game_snapshot(room)
            return
        if room['host_sid'] == request.sid:
            new_host_sid = connected[0]
            room['host_sid'] = new_host_sid
            for sid, p in room['participants'].items():
                p['is_host'] = (sid == new_host_sid)
            new_host_team = room['participants'][new_host_sid].get('team')
            if new_host_team in room['game_state']['teams']:
                room['game_state']['user_team'] = new_host_team
        payload = serialize_room_state(room)
    leave_room(room_id)
    socketio.emit('room_state_update', payload, to=room_id)

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    socketio.run(app, host='0.0.0.0', port=port, debug=False, allow_unsafe_werkzeug=True)
