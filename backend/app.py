"""Flask API for the yuri card game (step-driven NPC architecture)."""

from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import os
import uuid

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from game_engine import GameEngine
from models.game_state import load_characters

app = Flask(__name__, static_folder="../frontend", static_url_path="")
# Never let the browser cache the frontend during active development/playtesting.
# Without this, reloading after a rebuild often serves a STALE main.js / ui.js,
# which makes already-fixed bugs look like they're still present.
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
CORS(app)


@app.after_request
def _no_cache(resp):
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["Expires"] = "0"
    return resp


# Store active games
games: dict[str, GameEngine] = {}


def _new_log(engine: GameEngine, before: int) -> list:
    """Return the public-log delta since `before`, filtered for the human viewer."""
    if not engine.state:
        return []
    return engine._log_slice(before, engine.state.human_player_id)


@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.route("/api/health")
def health():
    return jsonify({"status": "ok"})


@app.route("/api/characters", methods=["GET"])
def list_characters():
    """List all available characters (for the setup screen)."""
    chars = load_characters()
    return jsonify({
        cid: {
            "id": c.id,
            "name_cn": c.name_cn,
            "name_jp": c.name_jp,
            "identity": c.identity,
            "initial_charm": c.initial_charm,
            "confess_threshold": c.confess_threshold,
            "personality": c.personality,
            "skill_name": c.skill.name,
            "skill_desc": c.skill.description,
        }
        for cid, c in chars.items()
    })


@app.route("/api/game/new", methods=["POST"])
def new_game():
    """Create a new game. NPCs are NOT auto-run here — the frontend drives them
    one at a time via /api/game/step_npc so each action can be animated."""
    data = request.get_json()
    human_character_id = data.get("human_character_id")
    selected_characters = data.get("character_ids")

    if not human_character_id or not selected_characters:
        return jsonify({"error": "需要 human_character_id 和 character_ids"}), 400
    if not (2 <= len(selected_characters) <= 11):
        return jsonify({"error": f"需要 2-11 个角色,当前{len(selected_characters)}个"}), 400
    if human_character_id not in selected_characters:
        return jsonify({"error": "human_character_id 必须在 character_ids 中"}), 400

    game_id = uuid.uuid4().hex[:8]
    engine = GameEngine()
    try:
        engine.new_game(human_character_id, selected_characters, game_id)
        games[game_id] = engine
        state = engine.get_state_for_player(human_character_id)
        return jsonify({"success": True, "game_id": game_id, "state": state})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/game/state", methods=["GET"])
def get_state():
    game_id = request.args.get("game_id")
    player_id = request.args.get("player_id")
    if not game_id or game_id not in games:
        return jsonify({"error": "Game not found"}), 404
    engine = games[game_id]
    state = engine.get_state_for_player(player_id or engine.state.human_player_id)
    return jsonify(state)


@app.route("/api/game/step_npc", methods=["POST"])
def step_npc():
    """Advance the game by exactly one step (one NPC turn, a turn advance, a
    climax opening, or a signal that it's the human's turn / a reaction is open)."""
    data = request.get_json() or {}
    game_id = data.get("game_id")
    if not game_id or game_id not in games:
        return jsonify({"error": "Game not found"}), 404

    engine = games[game_id]
    try:
        result = engine.step_npc()
        result["state"] = engine.get_state_for_player(engine.state.human_player_id)
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/game/action", methods=["POST"])
def player_action():
    """Submit a human player action. Returns the action result + new_log delta + state."""
    data = request.get_json()
    game_id = data.get("game_id")
    player_id = data.get("player_id")
    action_type = data.get("action_type")
    params = data.get("params", {})

    if not game_id or game_id not in games:
        return jsonify({"error": "Game not found"}), 404

    engine = games[game_id]
    log_before = len(engine.state.public_log) if engine.state else 0
    result = {}

    try:
        if action_type == "give_gift":
            result = engine.give_gift(player_id, params["to_id"], params["card_id"],
                                      params.get("from_action", False))
        elif action_type == "confess":
            result = engine.confess(player_id, params["to_id"], params.get("use_card_id"))
        elif action_type == "date":
            result = engine.date(player_id, params["to_id"])
        elif action_type == "breakup":
            result = engine.breakup(player_id)
        elif action_type == "play_card":
            result = engine.play_card(player_id, params["card_id"],
                                      params.get("target_id"), params.get("secondary_target"))
        elif action_type == "unequip":
            result = engine.unequip(player_id, params["card_id"])
        elif action_type == "pass_turn":
            # Mark this player done and advance the actor pointer; the frontend
            # then steps the remaining NPCs.
            p = engine.state.players.get(player_id)
            if p:
                p.action_points = 0
                p.gift_action_used = True
            st = engine.state
            if st.turn_order and st.current_actor_index < len(st.turn_order) \
                    and st.turn_order[st.current_actor_index] == player_id:
                st.current_actor_index += 1
            result = {"success": True, "message": "结束回合"}
        elif action_type == "sell_info":
            result = engine.sell_info(player_id, params.get("buyer_id"),
                                      params.get("info_target"), params.get("info_type", "crush"),
                                      params.get("price_card_id"), params.get("lie", False))
        elif action_type == "steal_cards":
            result = engine.steal_cards(player_id, params["victim_id"])
        elif action_type == "steal_cards_confirm":
            result = engine.steal_cards_confirm(player_id, params["victim_id"], params.get("card_ids", []))
        elif action_type == "plant_seed":
            result = engine.plant_seed(player_id, params["target_id"], params.get("seed_type", "character"))
        elif action_type == "self_modify":
            result = engine.self_modify_favor(player_id, params["target_id"], params.get("delta", 5))
        elif action_type == "rescue":
            result = engine.rescue_action(player_id, params["target_id"])
        elif action_type == "consult_urara":
            # Pay 乌拉拉 a card to learn a target's activity this turn. No AP cost.
            result = engine.consult_urara(player_id, params["target_id"],
                                          params.get("price_card_id"))
        else:
            return jsonify({"error": f"Unknown action type: {action_type}"}), 400

        result["new_log"] = _new_log(engine, log_before)
        result["state"] = engine.get_state_for_player(player_id)
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/game/react", methods=["POST"])
def resolve_reaction():
    """Resolve a pending reaction window (defense card, confession accept/reject,
    free-confession choice, festival nomination, night-talk accept/reject)."""
    data = request.get_json()
    game_id = data.get("game_id")
    player_id = data.get("player_id")
    use_defense = data.get("use_defense", False)
    defense_card_id = data.get("defense_card_id")
    event_choice = data.get("event_choice")

    if not game_id or game_id not in games:
        return jsonify({"error": "Game not found"}), 404

    engine = games[game_id]
    log_before = len(engine.state.public_log) if engine.state else 0
    try:
        result = engine.resolve_reaction(player_id, use_defense, defense_card_id, event_choice) or {}
        result["new_log"] = _new_log(engine, log_before)
        result["state"] = engine.get_state_for_player(player_id)
        return jsonify(result)
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/game/hint", methods=["GET"])
def hint():
    """Suggest a move for the human player, reusing the NPC heuristic engine."""
    game_id = request.args.get("game_id")
    player_id = request.args.get("player_id")
    if not game_id or game_id not in games:
        return jsonify({"error": "Game not found"}), 404

    engine = games[game_id]
    state = engine.state
    if not state or player_id not in state.players:
        return jsonify({"hint": ""})

    d = engine.ai_agent._heuristic_decide(
        state.characters[player_id], state, player_id, state.players[player_id])
    name = lambda cid: state.characters[cid].name_cn if cid in state.characters else ""

    parts = []
    if d.get("送礼") and d["送礼"].get("对象"):
        parts.append(f"送礼给{name(d['送礼']['对象'])}")
    for key in ("行动1", "行动2"):
        a = d.get(key)
        if a and a.get("类型"):
            parts.append(a["类型"] + (name(a["目标"]) if a.get("目标") else ""))
    return jsonify({"hint": " → ".join(parts)})


@app.route("/api/game/end_summary", methods=["GET"])
def end_summary():
    game_id = request.args.get("game_id")
    if not game_id or game_id not in games:
        return jsonify({"error": "Game not found"}), 404
    engine = games[game_id]
    return jsonify(engine.get_end_summary())


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(debug=debug, host="0.0.0.0", port=port)
