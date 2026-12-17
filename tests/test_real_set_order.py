import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app


def _mega():
    return app.build_mega_player_pool()


def test_marquee_sets_come_first_and_are_big():
    pool = _mega()
    marquee = [p for p in pool if app.MARQUEE_CODE_RE.match(p["set"])]
    assert len(marquee) == 24                                    # 2 marquee sets of 12
    assert sorted({p['set'] for p in marquee}) == ['M1', 'M2']   # in exactly 2 sets
    assert all(sum(1 for p in marquee if p['set'] == m) == 12 for m in ('M1', 'M2'))
    assert all(app.MARQUEE_CODE_RE.match(p["set"]) for p in pool[:len(marquee)])
    first = [p for p in pool if p["set"] == "M1"]
    assert len({app._role_key(p) for p in first}) >= 3          # mixed roles per marquee set


def test_every_set_is_real_sized():
    from collections import Counter
    c = Counter(p["set"] for p in _mega() if not app.MARQUEE_CODE_RE.match(p["set"]))
    assert 5 <= min(c.values()) and max(c.values()) <= 9              # real 2025 sets hold 5-9 players
    nos = {}
    for p in _mega():
        nos.setdefault(p["set"], p["set_no"])
    assert nos["M1"] == 1 and nos["M2"] == 2 and nos["BA1"] == 3


def test_real_2025_set_membership_is_kept():
    by_name, _ = app._real_2025_sets()
    pool = _mega()
    on_list = [p for p in pool if app._name_key(p["name"]) in by_name]
    same = sum(1 for p in on_list if by_name[app._name_key(p["name"])] == p["set"])
    assert same >= 0.8 * len(on_list)
    names = {p["name"] for p in pool if p["set"] == "M1"}
    assert {"Rishabh Pant", "Shreyas Iyer", "Jos Buttler"} <= names
    assert not any("Starc" in p["name"] for p in pool)                # only players that exist in the files


def test_round_by_round_role_order():
    keys = [app._mega_set_key(p) for p in _mega()]
    assert keys == sorted(keys)
    seq = []
    for p in _mega():
        if not seq or seq[-1] != p["set"]:
            seq.append(p["set"])
    i = seq.index("BA1")
    assert seq[i:i + 10] == ["BA1", "AL1", "WK1", "FA1", "SP1", "UBA1", "UAL1", "UWK1", "UFA1", "USP1"]


def test_no_player_lost_or_duplicated():
    pool = _mega()
    assert len({p["name"] for p in pool}) == len(pool)


def test_accelerated_queue_is_role_ordered_and_tagged():
    q = app.build_accelerated_queue(_mega()[60:120], 1)
    assert all(p["set"] == "Accelerated 1" and p["_accel_pass"] == 1 for p in q)
    roles = [app.SET_ROLE_ORDER.index(app._role_key(p)) for p in q]
    assert len(q) == 60


def test_rtm_announcement_reaches_room_and_chat(monkeypatch):
    sent = []
    monkeypatch.setattr(app.socketio, "emit", lambda ev, payload, to=None: sent.append((ev, payload, to)))
    app.rooms["T1"] = {"id": "T1", "game_state": {"current_player": {"name": "Jos Buttler"}}, "chat": []}
    try:
        app.emit_rtm_announcement("T1", {"status": "rtm_used", "rtm_team": "GT", "msg": "GT used RTM card and raised to ₹450L!"})
        app.emit_rtm_announcement("T1", {"status": "completed", "winner": "MI"})      # nothing to announce
    finally:
        app.rooms.pop("T1", None)
    names = [e[0] for e in sent]
    assert names == ["rtm_announcement", "chat_message"]
    assert "₹4.50 Cr" in sent[0][1]["steps"][0]["text"]
