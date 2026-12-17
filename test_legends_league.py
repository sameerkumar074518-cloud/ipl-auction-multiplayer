"""Legends League: real 15-team, all-time player pool with its own squad limits."""
import app as A


def test_legends_state():
    gs = A.create_fresh_game_state("legends")
    assert len(gs["teams"]) == 15
    assert all(t["budget"] == 13000 and not t["squad"] for t in gs["teams"].values())
    names = [p["name"] for p in gs["players_pool"]]
    assert len(names) == len(set(names)) == 320
    assert {"Sachin Tendulkar", "Chris Gayle", "MS Dhoni", "Virat Kohli"} <= set(names)


def test_legends_squad_limits():
    assert A.squad_limits("legends") == (15, 20, 10)
    gs = A.create_fresh_game_state("legends")
    player = {"is_overseas": True}
    team = gs["teams"]["DCH"]
    team["overseas_count"] = 9
    assert A.validate_bid_rules(gs, "DCH", player, 50) is None
    team["overseas_count"] = 10
    assert "10 max" in A.validate_bid_rules(gs, "DCH", player, 50)
    team.update(overseas_count=0, total_players=20)
    assert "20 players max" in A.validate_bid_rules(gs, "DCH", player, 50)


def test_other_modes_keep_ten_teams():
    for mode in ("legacy", "mega", "mini_2027"):
        assert len(A.create_fresh_game_state(mode)["teams"]) == 10
