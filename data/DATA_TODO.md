# IPL 2027 Mini Auction Data — Sources & Conflicts

**Auction Date & Venue**: 16 Dec 2026, ITC Grand Goa, India  
**Published Totals**: 282 shortlisted players (208 Indian, 74 overseas), 66 open slots (25 overseas), ₹297.95 Cr combined purse.

## Team Purses & Open Slots (Verified 2026-12-13)
Source: `iplt20.com` / `abplive.com` (2026-12-13)
- LSG: ₹47.45 Cr | 7 slots (3 overseas)
- KKR: ₹41.65 Cr | 8 slots (3 overseas)
- SRH: ₹40.15 Cr | 7 slots (3 overseas)
- DC: ₹39.50 Cr | 9 slots (4 overseas)
- MI: ₹32.60 Cr | 9 slots (2 overseas)
- CSK: ₹28.05 Cr | 6 slots (2 overseas)
- RR: ₹27.05 Cr | 6 slots (3 overseas)
- PBKS: ₹18.60 Cr | 6 slots (2 overseas)
- RCB: ₹14.15 Cr | 5 slots (1 overseas)
- GT: ₹8.75 Cr | 3 slots (2 overseas)

## Recorded Conflicts / TODO
1. **PBKS Purse Conflict**:
   - `₹18.60 Cr` (reported by `abplive.com` on 2026-12-13, matching the official ₹297.95 Cr combined purse when summed with the other 9 teams).
   - `₹25.60 Cr` (reported in earlier pre-trade/retention articles). Using `₹18.60 Cr` as the more recent figure.
2. **282-Player Shortlist & Retained Squads**: Full 282-player BCCI shortlist (name, role, country, capped/uncapped, base price, set number) and exact retained rosters per franchise are pending official BCCI PDF import.

## Retained Squads (Not Officially Verified — News Sources)
- **Sources**:
  - CricketWinner (`https://www.cricketwinner.com/cricket-news/ipl-2027-retention-list-all-10-teams-retained-released-players/`, published 2026-11-17, updated 2026-11-18)
  - Oneindia (`https://www.oneindia.com/sports/cricket/ipl-2027-retained-players-list-full-squads-of-all-10-teams-and-remaining-purse-8262435.html`, published 2026-11-17)
- **Resolutions**:
  - **DC (15 vs 16)**: Oneindia lists 16 (including Kyle Jamieson, price `0` placeholder); CricketWinner lists 15 + 9 open slots. Included Kyle Jamieson (16).
  - **SRH (Shivam Mavi)**: CricketWinner lists Mavi in both retained and released; Oneindia lists Smaran Ravichandran (price `0` placeholder) instead. Used Smaran Ravichandran.
  - **LSG (Arshin Kulkarni)**: CricketWinner lists Kulkarni in both retained and released; Oneindia lists him retained. Kept Arshin Kulkarni.
  - **GT (Harshal Patel vs Prithvi Raj)**: Oneindia + CricketWinner trades table list Harshal Patel (₹4 Cr) traded from SRH to GT; used Harshal Patel.

## Legends League player pool (data/legends_players.csv)
- 320 players, IPL seasons 2008-2026. Rebuild with data/build_legends.py.
- Match data: Cricsheet (https://cricsheet.org), Open Data Commons Attribution License. Keep this credit.
- Names, countries, capped status and roles: github.com/souhridm/cricKGet (MIT; draws on Wikipedia/Wikidata).
- Franchise per season and totals: github.com/lucifer0096/IPL-Analytics.
- base_price_lakh, set_no and rating are game values made from those stats, not official figures.
- Third-party data: spot-check players you care about.

## Real sale prices (data/real_prices.csv)
- Auction and retention amounts 2022-2026 from github.com/souhridm/cricKGet (data/auctions.json).
- Rebuild with data/build_prices.py. The AI uses these to judge what a player is worth.
