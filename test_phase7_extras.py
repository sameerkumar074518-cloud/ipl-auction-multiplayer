"""Phase 7 tests: room password, emoji reactions, PWA files.  Run: python -m pytest tests/test_phase7_extras.py -v"""
import importlib.util
import os

import pytest

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(PROJECT)
os.environ.pop("API_KEY", None)


@pytest.fixture(scope="module")
def A(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("app_phase7", os.path.join(PROJECT, "app.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.client = None
    mod.SAVED_GAMES_DIR = str(tmp_path_factory.mktemp("saved_games"))
    return mod


def ev(c, name):
    return [e["args"][0] for e in c.get_received() if e["name"] == name]


def make(A, password=None, public=False):
    host = A.socketio.test_client(A.app)
    data = {"name": "Host", "team": "CSK", "is_public": public, "mode": "legacy"}
    if password is not None:
        data["password"] = password
    host.emit("create_room", data)
    joined = ev(host, "room_joined")
    assert joined
    return host, joined[-1]


def join(A, rid, team, password=None):
    c = A.socketio.test_client(A.app)
    d = {"room_id": rid, "name": "Guest", "team": team}
    if password is not None:
        d["password"] = password
    c.emit("join_room_event", d)
    return c


def test_password_never_leaks_and_flag_set(A):
    host, p = make(A, "secret")
    assert p["has_password"] is True
    assert "password" not in str(p).lower().replace("has_password", "")
    host2, p2 = make(A)
    assert p2["has_password"] is False


def test_join_requires_correct_password(A):
    host, p = make(A, "secret")
    rid = p["room_id"]
    c = join(A, rid, "MI")
    assert "password" in ev(c, "room_error")[-1]["msg"].lower()
    c = join(A, rid, "MI", "nope")
    assert "wrong" in ev(c, "room_error")[-1]["msg"].lower()
    c = join(A, rid, "MI", "secret")
    assert ev(c, "room_joined")


def test_no_password_room_joins_freely(A):
    host, p = make(A)
    c = join(A, p["room_id"], "MI")
    assert ev(c, "room_joined")


def test_public_list_shows_lock(A):
    host, p = make(A, "pw", public=True)
    viewer = A.socketio.test_client(A.app)
    viewer.emit("list_public_rooms")
    rooms = ev(viewer, "public_rooms_list")[-1]["rooms"]
    mine = [r for r in rooms if r["room_id"] == p["room_id"]][0]
    assert mine["has_password"] is True


def test_reconnect_with_token_skips_password(A):
    host, p = make(A, "secret")
    rid = p["room_id"]
    g = join(A, rid, "MI", "secret")
    tok = ev(g, "room_joined")[-1]["participant_token"]
    g.disconnect()
    g2 = A.socketio.test_client(A.app)
    g2.emit("join_room_event", {"room_id": rid, "name": "Guest", "team": "MI", "token": tok})
    assert ev(g2, "room_joined")


def test_reaction_broadcast_whitelist_and_ratelimit(A):
    host, p = make(A)
    g = join(A, p["room_id"], "MI")
    host.get_received(); g.get_received()
    host.emit("reaction", {"emoji": "🔥"})
    got = ev(g, "reaction")
    assert got and got[0]["emoji"] == "🔥" and got[0]["name"] == "Host"
    host.emit("reaction", {"emoji": "🔥"})           # immediate repeat: rate limited
    assert not ev(g, "reaction")
    host.emit("reaction", {"emoji": "<script>"})     # not whitelisted
    assert not ev(g, "reaction")


def test_pwa_files_served(A):
    c = A.app.test_client()
    r = c.get("/sw.js")
    assert r.status_code == 200 and r.headers["Service-Worker-Allowed"] == "/"
    r = c.get("/manifest.webmanifest")
    assert r.status_code == 200 and b"standalone" in r.data
    assert c.get("/static/icons/icon-512.png").status_code == 200
    html = c.get("/").get_data(as_text=True)
    assert 'rel="manifest"' in html and "reactBar" in html
