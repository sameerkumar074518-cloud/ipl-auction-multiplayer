from flask import Blueprint, jsonify, request


def create_post_auction_bp(m):
    """Blueprint for post-auction Playing XI, voting, and knockout bracket routes."""
    bp = Blueprint('post_auction', __name__)

    @bp.route('/api/post_auction/state', methods=['GET'])
    def api_post_auction_state():
        is_host, team, err = m._post_auction_actor()
        if err:
            return err
        gs = m.game_state
        if not gs.get("players_pool") and not gs.get("current_player"):
            m._fill_squads()
        votes = gs.get("knockout_votes", {})
        room = bool(request.headers.get('X-Room-Id') or request.args.get('room_id'))
        return jsonify({
            "status": "ok",
            "team": team,
            "is_room": room,
            "is_host": is_host,
            "os_limit": m.get_mode_rules(gs.get("auction_mode")).get("max_xi_overseas", 4),
            "squad": gs["teams"].get(team, {}).get("squad", []),
            "teams": m._xi_table(),
            "waiting": m._waiting_teams(),
            "bracket": gs.get("bracket"),
            "my_votes": {i: v[team] for i, v in votes.items() if team in v},
            "vote_counts": {i: len(v) for i, v in votes.items()},
        })

    @bp.route('/api/post_auction/xi', methods=['POST'])
    def api_post_auction_xi():
        data = request.get_json(silent=True) or {}
        _, actor, err = m._post_auction_actor()
        if err:
            return err
        gs = m.game_state
        team = data.get("team") or actor or "CSK"
        in_room = bool(request.headers.get('X-Room-Id') or request.args.get('room_id'))
        if in_room and team != actor:
            return jsonify({"status": "fail", "msg": "You can only pick your own XI"}), 403
        if team not in gs.get("teams", {}):
            return jsonify({"status": "fail", "msg": "Unknown team"}), 400
        sheets = {k: data.get(k) for k in ("bat", "bowl")}
        error = m._sheet_ok(team, sheets)
        if error:
            return jsonify({"status": "fail", "msg": error}), 400
        gs.setdefault("post_auction_xi", {})[team] = sheets
        return jsonify({"status": "ok", "team": team})

    @bp.route('/api/post_auction/vote', methods=['POST'])
    def api_post_auction_vote():
        _, actor, err = m._post_auction_actor()
        if err:
            return err
        gs = m.game_state
        if gs.get("auction_mode") in getattr(m, "INTL_MODES", ()):
            return jsonify({"status": "fail", "msg": "Knockout simulation is only available for IPL modes."}), 400
        data = request.get_json(silent=True) or {}
        pick = data.get("team")
        if not (request.headers.get('X-Room-Id') or request.args.get('room_id')):
            return jsonify({"status": "fail", "msg": "Voting needs a room with other players"}), 400
        if actor not in m.get_human_teams(gs):
            return jsonify({"status": "fail", "msg": "Only franchise owners can vote"}), 403
        with m.retention_lock:
            bracket = gs.get("bracket")
            if not bracket or bracket["champion"]:
                return jsonify({"status": "fail", "msg": "There is no open knockout round"}), 400
            for i, match in enumerate(bracket["rounds"][-1]):
                if pick in (match["a"], match["b"]) and match["b"] and not match["winner"]:
                    if actor in (match["a"], match["b"]):
                        return jsonify({"status": "fail", "msg": "You cannot vote in your own match"}), 400
                    gs.setdefault("knockout_votes", {}).setdefault(str(i), {})[actor] = pick
                    return jsonify({"status": "ok", "match": i, "pick": pick})
        return jsonify({"status": "fail", "msg": "That team is not playing this round"}), 400

    @bp.route('/api/post_auction/knockout', methods=['POST'])
    def api_post_auction_knockout():
        """action "draw" makes the bracket, "round" plays one round; no action plays it all by analysis."""
        is_host, _, err = m._post_auction_actor()
        if err:
            return err
        if not is_host:
            return jsonify({"status": "fail", "msg": "Only the host can run the knockout"}), 403
        gs = m.game_state
        if gs.get("auction_mode") in getattr(m, "INTL_MODES", ()):
            return jsonify({"status": "fail", "msg": "Knockout simulation is only available for IPL modes."}), 400
        data = request.get_json(silent=True) or {}
        action, method = data.get("action"), data.get("method", "analysis")
        if m._waiting_teams():
            return jsonify({"status": "fail", "msg": "Waiting for XI from: " + ", ".join(m._waiting_teams())}), 400
        with m.retention_lock:
            table = m._xi_table()
            if action in (None, "draw"):
                if len(table) < 2:
                    squads = {t: len(d.get("squad", [])) for t, d in gs.get("teams", {}).items()}
                    winner = max(squads, key=squads.get) if squads else "CSK"
                    if action == "draw":
                        return jsonify({"status": "fail", "msg": "Two teams need a full XI first"}), 400
                    return jsonify({"status": "ok", "winner": winner, "why_won": f"{winner} has the deepest squad.",
                                    "scores": squads})
                gs["bracket"] = m.draw_bracket(table)
                gs["knockout_votes"] = {}
                gs.pop("knockout_result", None)
                while action is None and not gs["bracket"]["champion"]:
                    m.play_round(gs["bracket"], table, "analysis")
            elif action == "round":
                bracket = gs.get("bracket")
                if not bracket or bracket["champion"]:
                    return jsonify({"status": "fail", "msg": "Draw a new knockout first"}), 400
                if data.get("round") != len(bracket["rounds"]):
                    return jsonify({"status": "fail", "msg": "That round has already been played"}), 409
                m.play_round(bracket, table, method)
            else:
                return jsonify({"status": "fail", "msg": "Unknown knockout action"}), 400
            return jsonify({"status": "ok", "bracket": gs["bracket"],
                            **gs.get("knockout_result", {})})

    return bp
