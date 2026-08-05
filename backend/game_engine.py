"""Core game engine – orchestrates all game logic."""

import random
import uuid
from typing import Optional

from models.character import Character
from models.card import Card
from models.game_state import (
    GameState, PlayerState, Modifier, Relationship,
    SEASONS, SEASON_NAMES_CN, MAX_HAND_SIZE, ACTIONS_PER_TURN,
    load_characters, build_deck, build_event_deck, draw_cards, load_tasks,
    HEARTBREAK_CARDS, draw_heartbreak_card,
)
from ai.npc_agent import NPCAgent
from ai.memory import NPCMemory
from models.relationship import RelationshipManager


class GameEngine:
    """The main game engine managing a single game session."""

    def __init__(self):
        self.state: Optional[GameState] = None
        self.all_characters: dict[str, Character] = {}
        self.ai_agent = NPCAgent()

    # ── Voice line helper ──

    def voice_line(self, char_id: str, category: str) -> str:
        """Pick a random in-character line for the given situation, or '' if none."""
        char = self.state.characters.get(char_id) if self.state else None
        if not char:
            return ""
        lines = (char.voice_lines or {}).get(category, [])
        if not lines:
            return ""
        return random.choice(lines)

    def _voice_for_actions(self, char_id: str, actions: list) -> str:
        """Derive a fitting voice line from a list of executed NPC actions."""
        # Pick the most "dramatic" action to voice
        priority = {
            "confess": ["confess_ok", "confess_no", "confess"],
            "breakup": ["breakup"],
            "play_card": ["attack"],
            "steal_cards": ["skill"],
            "sell_info": ["skill"],
            "self_modify": ["skill"],
            "plant_seed": ["skill"],
            "date": ["date"],
            "gift": ["gift_give"],
        }
        order = ["confess", "breakup", "play_card", "steal_cards", "sell_info",
                 "self_modify", "plant_seed", "date", "gift"]
        for kind in order:
            for a in actions:
                if a.get("type") == kind:
                    cats = priority[kind]
                    if kind == "confess":
                        res = a.get("result", {})
                        if res.get("accepted"):
                            cat = "confess_ok"
                        elif res.get("accepted") is False:
                            cat = "confess_no"
                        else:
                            cat = "confess"
                    elif kind == "play_card":
                        cat = "attack"
                    elif kind in ("steal_cards", "sell_info", "self_modify", "plant_seed"):
                        cat = "skill"
                    else:
                        cat = cats[0]
                    line = self.voice_line(char_id, cat)
                    if line:
                        return line
        return self.voice_line(char_id, "idle")

    # ── Single-step NPC driver (for animated, one-at-a-time turns) ──

    def _all_done(self) -> bool:
        return all(p.action_points <= 0 and p.gift_action_used
                   for p in self.state.players.values())

    def step_npc(self) -> dict:
        """Advance the game by exactly ONE step from the frontend's perspective.

        Returns a status dict:
          - {"status": "pending", ...}        a reaction window is open (human must respond)
          - {"status": "human_turn", ...}     it's the human's turn to act
          - {"status": "npc_acted", ...}      one NPC took its full turn (with actions/log/voice)
          - {"status": "advanced", ...}       all done → advanced to a new turn
          - {"status": "climax", ...}         all done → a climax event opened a window
          - {"status": "game_over", ...}      the game ended
          - {"status": "skip"}                an actor was skipped (no UI needed)
        """
        state = self.state
        if not state:
            return {"status": "error", "error": "No active game"}

        # A pending reaction blocks everything until the human responds.
        if state.pending_reaction:
            return {"status": "pending", "pending_reaction": state.pending_reaction}

        # Everyone finished → advance the turn (may open a climax or end the game).
        if self._all_done():
            log_before = len(state.public_log)
            result = self.advance_turn()
            result["new_log"] = self._log_slice(log_before, state.human_player_id)
            if result.get("game_over"):
                result["status"] = "game_over"
            elif result.get("climax"):
                result["status"] = "climax"
            elif state.pending_reaction:
                result["status"] = "climax"
                result["pending_reaction"] = state.pending_reaction
            else:
                result["status"] = "advanced"
            return result

        # Resolve the current actor.
        if state.current_actor_index >= len(state.turn_order):
            state.current_actor_index = 0
        current_id = state.turn_order[state.current_actor_index]
        cp = state.players.get(current_id)

        if not cp or (cp.action_points <= 0 and cp.gift_action_used):
            state.current_actor_index += 1
            return {"status": "skip"}

        if current_id == state.human_player_id:
            return {"status": "human_turn", "actor": current_id}

        # NPC takes its full turn.
        log_before = len(state.public_log)
        result = self.npc_auto_act(current_id)
        new_log = self._log_slice(log_before, state.human_player_id)

        # If the NPC confessed to the human, a reaction is now pending; keep this
        # NPC as the current actor and let the human respond first.
        pending_after = bool(state.pending_reaction)
        if not pending_after:
            cp.action_points = 0
            cp.gift_action_used = True
            state.current_actor_index += 1

        return {
            "status": "npc_acted",
            "actor": current_id,
            "actor_name": state.characters[current_id].name_cn,
            "actor_identity": state.characters[current_id].identity,
            "actions": result.get("actions", []),
            "new_log": new_log,
            "voice_line": self._voice_for_actions(current_id, result.get("actions", [])),
            "pending_after": pending_after,
            "pending_reaction": state.pending_reaction if pending_after else None,
        }

    def _log_slice(self, start: int, viewer_id: str) -> list:
        """Return new log entries since `start`, filtered for what `viewer_id` may see.

        `private_to` may be a single character_id or a list/tuple/set of ids; the
        entry is shown only to those viewers (None = public).

        乌拉拉「情报霸权」: as the information broker she perceives *everything* —
        every player's actions are visible to her with no redaction."""
        omniscient = (viewer_id == "urara")
        out = []
        for entry in self.state.public_log[start:]:
            if isinstance(entry, dict):
                pt = entry.get("private_to")
                if pt and not omniscient:
                    if isinstance(pt, (list, tuple, set)):
                        if viewer_id not in pt:
                            continue
                    elif pt != viewer_id:
                        continue
            out.append(entry)
        return out

    # ── Confession response (NPC → human) ──

    def process_confession_response(self, human_id: str, accept: bool) -> dict:
        """Resolve a confession that an NPC made toward the human player."""
        state = self.state
        reaction = state.pending_reaction
        if not reaction or reaction.get("type") != "confession":
            return {"error": "No pending confession"}

        confessor = reaction.get("attacker_id")
        use_card_id = reaction.get("use_card_id")
        state.pending_reaction = None

        # Clear any ambiguous flags between the two
        state.players[confessor].memory.pop("ambiguous", None)
        state.players[human_id].memory.pop("ambiguous", None)

        if accept:
            result = self._resolve_confession_success(state, confessor, human_id, use_card_id)
            result["voice_line"] = self.voice_line(confessor, "confess_ok")
        else:
            # Rejection-side skills
            if confessor == "kokoro":
                state.players["kokoro"].permanent_charm_bonus += 5
                state.relationships.modify_favor(human_id, confessor, 8)
                state.log("白鳥こころ表白被拒!但她魅力+5,对方对TA好感+8!", category="growth",
                          private_to=[human_id, confessor])
            if use_card_id == "tool_bloodletter":
                state.relationships.modify_favor(confessor, human_id, 30, allow_overflow=True)
                state.log(f"{state.characters[confessor].name_cn}用血书表白被拒,对TA好感暴增+30!", category="conflict",
                          private_to=[confessor, human_id])
            state.log(f"{state.characters[human_id].name_cn}拒绝了{state.characters[confessor].name_cn}的表白。", category="romance",
                      private_to=[human_id, confessor])
            result = {"success": True, "accepted": False,
                      "message": f"你拒绝了{state.characters[confessor].name_cn}。",
                      "voice_line": self.voice_line(confessor, "confess_no")}

        # Finalize the confessor NPC's turn
        cp = state.players.get(confessor)
        if cp and cp.is_npc:
            cp.action_points = 0
            cp.gift_action_used = True
            if confessor in state.turn_order:
                idx = state.turn_order.index(confessor)
                if idx == state.current_actor_index:
                    state.current_actor_index += 1
        return result

    # ── Game Initialization ──

    def new_game(self, human_character_id: str, selected_character_ids: list[str],
                 game_id: str = None) -> GameState:
        """Create and initialize a new game.

        Args:
            human_character_id: The character the human player controls
            selected_character_ids: All 8 characters in this game
            game_id: Optional game ID (auto-generated if not provided)
        """
        self.all_characters = load_characters()

        # Validate characters
        for cid in selected_character_ids:
            if cid not in self.all_characters:
                raise ValueError(f"Unknown character: {cid}")

        state = GameState()
        state.game_id = game_id or uuid.uuid4().hex[:8]
        state.human_player_id = human_character_id
        state.characters = {cid: self.all_characters[cid] for cid in selected_character_ids}

        # Initialize players
        for cid in selected_character_ids:
            char = self.all_characters[cid]
            is_npc = (cid != human_character_id)
            player = PlayerState(
                character_id=cid,
                is_npc=is_npc,
                charm=char.initial_charm,
                base_charm=char.initial_charm,
            )
            player.action_points = getattr(char, "initial_ap", 2)
            # 黄金院麗華 special init
            if cid == "reika":
                player.favor_self = 60
            # Initialize NPC memory
            if is_npc:
                player.memory = NPCMemory.init_memory(cid)
            state.players[cid] = player

        # Build and shuffle decks
        state.deck = build_deck()
        state.event_deck = build_event_deck()

        # Initialize relationship manager
        rel_mgr = RelationshipManager()
        for cid in selected_character_ids:
            targets = [t for t in selected_character_ids if t != cid]
            rel_mgr.init_player(cid, targets)
        state.relationships = rel_mgr

        # Assign initial favors
        self._assign_initial_favors(state, selected_character_ids)

        # Assign favorites/dislikes per character
        self._assign_preferences(state, selected_character_ids)

        # Draw initial hands (5 cards per player)
        for cid in selected_character_ids:
            player = state.players[cid]
            drawn, state.deck = draw_cards(state.deck, 5)
            limit = player.gift_limit
            for card in drawn:
                if card.type == "gift":
                    if len(player.gifts_held) < limit:
                        player.gifts_held.append(card)
                    else:
                        player.hand.append(card)  # overflow → hand
                else:
                    player.hand.append(card)

        # Assign hidden tasks (3 per player)
        all_tasks = load_tasks()
        for cid in selected_character_ids:
            player = state.players[cid]
            player.tasks = random.sample(all_tasks, min(3, len(all_tasks)))
            player.task_progress = {}

        # Log startup
        state.log(f"游戏开始! {len(selected_character_ids)}名少女的恋爱博弈拉开序幕。")
        state.phase = "action_phase"

        # Set turn order for first turn
        state.turn_order = list(selected_character_ids)
        random.shuffle(state.turn_order)
        state.current_actor_index = 0

        self.state = state
        return state

    def _assign_initial_favors(self, state: GameState, character_ids: list[str]):
        """Assign initial favor values per the game rules."""
        for cid in character_ids:
            player = state.players[cid]
            others = [t for t in character_ids if t != cid]

            if cid == "reika":
                # 黄金院麗華: self-love 60, others -20
                player.favor_self = 60
                for t in others:
                    state.relationships.set_favor(cid, t, -20)
                state.relationships.set_favor(cid, cid, 60)
            else:
                # Pick one +30 target and one -20 target
                high_target = random.choice(others)
                remaining = [t for t in others if t != high_target]
                low_target = random.choice(remaining)

                for t in others:
                    if t == high_target:
                        state.relationships.set_favor(cid, t, 30)
                    elif t == low_target:
                        state.relationships.set_favor(cid, t, -20)
                    else:
                        state.relationships.set_favor(cid, t, random.randint(0, 15))

            # Save initial favors for 朱砂痣 card
            state.relationships.save_initial_favors(cid)

    def _assign_preferences(self, state: GameState, character_ids: list[str]):
        """Secretly assign favorite and disliked gift types per character."""
        gift_types = ["巧克力", "玫瑰花束", "香水", "情书", "手作便当",
                      "围巾", "相册", "CD", "绘本", "护身符",
                      "星空望远镜", "咖啡", "戒指", "布偶", "笔记本"]
        for cid in character_ids:
            picked = random.sample(gift_types, 2)
            state.favorites[cid] = picked[0]
            state.dislikes[cid] = picked[1]

    # ── Turn Management ──

    def start_new_turn(self) -> dict:
        """Start a new turn: shuffle order, draw event, draw cards."""
        state = self.state
        if not state:
            return {"error": "No active game"}

        # Advance season
        season_idx = SEASONS.index(state.season)
        if season_idx >= len(SEASONS) - 1:
            # New year
            state.year += 1
            state.season = SEASONS[0]
            self._on_new_year(state)
        else:
            state.season = SEASONS[season_idx + 1]

        state.turn_index += 1
        state.phase = "gift_phase"

        # Shuffle turn order
        cids = list(state.players.keys())
        random.shuffle(cids)
        state.turn_order = cids
        state.current_actor_index = 0

        # Draw event
        if state.event_deck:
            event = state.event_deck.pop(0)
            self._resolve_event(state, event)
            state.event_discard.append(event)

        # Draw 1 card per player
        for cid in cids:
            player = state.players[cid]
            drawn, state.deck = draw_cards(state.deck, 1)
            for card in drawn:
                if card.type == "gift":
                    player.gifts_held.append(card)
                else:
                    player.hand.append(card)
            # 凤条院茉莉: extra gift draw
            if cid == "mari":
                extra_drawn, state.deck = draw_cards(state.deck, 1)
                for card in extra_drawn:
                    if card.type == "gift":
                        player.gifts_held.append(card)
                    else:
                        player.hand.append(card)
            # Reset action points
            # Reset action points (plus any carried-over bonus, e.g. 巴士事故)
            player.action_points = state.characters[cid].initial_ap + player.pending_bonus_ap
            player.pending_bonus_ap = 0
            player.gift_action_used = False
            # Clear per-turn transient flags from the previous turn / climax
            player.memory.pop("free_card_play", None)
            player.memory.pop("bus_accident", None)
            player.memory.pop("free_confess", None)
            # 黄金院麗華: self-love +5 per turn
            if cid == "reika":
                player.favor_self = min(150, player.favor_self + 5)
                state.relationships.set_favor(cid, cid, player.favor_self)
            # 相册 hold effect: +2 favor to crush per turn
            for gift in player.gifts_held:
                if "crush_favor_tick" in gift.mechanics.get("flags", []):
                    crush = state.relationships.get_max_favor_target(cid)
                    if crush and crush != cid:
                        state.relationships.modify_favor(cid, crush, 2)

        # Tick down temp modifiers
        for cid in cids:
            player = state.players[cid]
            player.temp_charm_modifiers = [
                m for m in player.temp_charm_modifiers
                if m.duration_turns > 1
            ]
            for m in player.temp_charm_modifiers:
                m.duration_turns -= 1
            # Heartbreak tick
            if player.heartbreak:
                player.heartbreak_turns -= 1
                if player.heartbreak_turns <= 0:
                    player.heartbreak = False

        state.log(f"第{state.year}学年 {SEASON_NAMES_CN[state.season]} 开始。")

        return {"success": True, "turn": state.turn_index,
                "year": state.year, "season": state.season}

    def _on_new_year(self, state: GameState):
        """Handle year-start events."""
        cids = list(state.players.keys())

        # Year-start card draw (5 per player)
        for cid in cids:
            player = state.players[cid]
            drawn, state.deck = draw_cards(state.deck, 5)
            for card in drawn:
                if card.type == "gift":
                    player.gifts_held.append(card)
                else:
                    player.hand.append(card)
            # Reset yearly skill counters
            player.year_skill_uses = {}
            player.info_sells_this_year = 0
            player.steal_count_this_year = 0

        # 七海翼 year 3: charm copy
        if state.year == 3:
            for cid in cids:
                player = state.players[cid]
                if cid == "tsubasa" and player.secret_target:
                    target = state.players[player.secret_target]
                    player.base_charm = target.effective_charm
                    player.charm = player.base_charm
                    state.log(f"七海翼的潜伏期结束,魅力变为{player.base_charm}!")

        # 乌拉拉: learn everyone's crush
        urara = state.players.get("urara")
        if urara:
            # Store as memory
            urara.memory["year_start_crushes"] = {}
            for cid in cids:
                if cid != "urara":
                    crush = state.relationships.get_max_favor_target(cid)
                    urara.memory["year_start_crushes"][cid] = crush

        state.log(f"第{state.year}学年开始!每人抽5张牌。")

    # ── Event Resolution ──

    def _resolve_event(self, state: GameState, event: dict):
        """Resolve a public event."""
        effect = event.get("effect", "")
        params = event.get("params", {})
        cids = list(state.players.keys())

        state.log(f"📋 公共事件: {event['name']} — {event['description']}")

        if effect == "random_pair_friendship":
            if len(cids) >= 2:
                a, b = random.sample(cids, 2)
                val = params.get("value", 5)
                state.relationships.modify_favor(a, b, val)
                state.relationships.modify_favor(b, a, val)
                state.log(f"{state.characters[a].name_cn}和{state.characters[b].name_cn}互生好感+{val}",
                          category="romance", private_to=[a, b])
                self._trigger_sakuranoin_event(state)

        elif effect == "random_target_charm_down":
            target = random.choice(cids)
            val = params.get("value", -3)
            state.players[target].temp_charm_modifiers.append(Modifier(
                name=event["name"], value=val, duration_turns=1, source="event"
            ))
            state.log(f"{state.characters[target].name_cn}魅力{val}")

        elif effect == "random_target_favor_change":
            target = random.choice(cids)
            val = params.get("value", -5)
            others = [c for c in cids if c != target]
            if others:
                source = random.choice(others)
                state.relationships.modify_favor(source, target, val)
                state.log(f"气氛微妙……")

        elif effect == "random_pair_rumor":
            if len(cids) >= 2:
                a, b = random.sample(cids, 2)
                state.log(f"{state.characters[a].name_cn}和{state.characters[b].name_cn}被流言缠身")
                state.relationships.modify_favor(a, b, -3)
                state.relationships.modify_favor(b, a, -3)

        elif effect == "reveal_interest_target":
            # 暗中观察被发现: reveal who someone is watching
            target = random.choice(cids)
            crush = state.relationships.get_max_favor_target(target)
            if crush and crush != target:
                state.log(f"🔍 {state.characters[target].name_cn}被发现在暗中关注{state.characters[crush].name_cn}!")
            else:
                state.log(f"{state.characters[target].name_cn}似乎没有特别关注的人……")

        elif effect == "most_charming_bonus":
            best_cid = max(cids, key=lambda c: state.players[c].effective_charm)
            val = params.get("value", 2)
            state.players[best_cid].permanent_charm_bonus += val
            state.log(f"{state.characters[best_cid].name_cn}被选为最有魅力者!魅力永久+{val}")

        elif effect == "reveal_random_favor":
            # 心理测试周: reveal random favor values
            a = random.choice(cids)
            b = random.choice([c for c in cids if c != a])
            favor = state.relationships.get_favor(a, b)
            state.log(f"📊 心理测试揭示:{state.characters[a].name_cn}对{state.characters[b].name_cn}的好感度为……{favor}!")

        elif effect == "reveal_crush_public":
            # 校刊采访: publicly reveal someone's crush
            target = random.choice(cids)
            crush = state.relationships.get_max_favor_target(target)
            if crush and crush != target:
                state.log(f"📰 校刊采访!{state.characters[target].name_cn}被问及最爱的人,答案是「{state.characters[crush].name_cn}」!")
            else:
                state.log(f"📰 {state.characters[target].name_cn}巧妙回避了校刊的提问……")

        elif effect == "boost_sakuranoin":
            # 学生大会: 樱花院魅力+3, 全员获buff
            if "sakuranoin" in state.players:
                state.players["sakuranoin"].permanent_charm_bonus += 3
                state.log(f"学生会长{state.characters['sakuranoin'].name_cn}主持大会,魅力+3!")
            self._trigger_sakuranoin_event(state)

        elif effect == "all_draw_cards":
            count = params.get("count", 2)
            for cid in cids:
                drawn, state.deck = draw_cards(state.deck, count)
                state.players[cid].hand.extend(drawn)
            state.log(f"全员抽{count}张牌!")

        elif effect == "all_draw_gift":
            count = params.get("count", 1)
            for cid in cids:
                drawn, state.deck = draw_cards(state.deck, count)
                for card in drawn:
                    if card.type == "gift":
                        state.players[cid].gifts_held.append(card)
                    else:
                        state.players[cid].hand.append(card)
            state.log(f"商店街大促销!全员抽{count}张礼物!")

        elif effect == "all_discard":
            count = params.get("count", 2)
            for cid in cids:
                player = state.players[cid]
                for _ in range(count):
                    if player.hand:
                        discarded = player.hand.pop()
                        state.discard_pile.append(discarded)
            state.log(f"期末考试压力大,全员弃{count}张牌!")

        elif effect == "player_choice_charm_or_draw":
            # 兼职机会: NPCs randomly choose, human via UI
            for cid in cids:
                player = state.players[cid]
                if player.is_npc:
                    if random.random() < 0.5:
                        player.permanent_charm_bonus += params.get("charm", 3)
                    else:
                        drawn, state.deck = draw_cards(state.deck, params.get("draw", 2))
                        player.hand.extend(drawn)
            state.log(f"兼职机会!每人选择魅力+{params.get('charm',3)}或抽{params.get('draw',2)}张牌")
            # Human choice handled via pending_event_choice
            state.pending_reaction = {
                "attacker_id": "system", "attacker_name": "系统",
                "card_id": "event_choice", "card_name": "兼职机会",
                "card_type": "event", "card_effect": f"选择:魅力+{params.get('charm',3)} 或 抽{params.get('draw',2)}张牌",
                "target_id": state.human_player_id, "secondary_target": None,
                "expires_at": 999, "event_effect": effect,
            }

        elif effect == "player_choice_skip_or_draw":
            for cid in cids:
                player = state.players[cid]
                if player.is_npc:
                    if random.random() < 0.4:
                        player.action_points = 0
                    else:
                        drawn, state.deck = draw_cards(state.deck, params.get("draw", 2))
                        player.hand.extend(drawn)
            state.log(f"家长会!可选择逃课抽牌或乖乖参加")
            state.pending_reaction = {
                "attacker_id": "system", "attacker_name": "系统",
                "card_id": "event_choice", "card_name": "家长会",
                "card_type": "event", "card_effect": "选择:逃课抽2张牌 或 跳过本回合",
                "target_id": state.human_player_id, "secondary_target": None,
                "expires_at": 999, "event_effect": effect,
            }

        elif effect == "random_target_all_favor_up":
            target = random.choice(cids)
            val = params.get("value", 3)
            for cid in cids:
                if cid != target:
                    state.relationships.modify_favor(cid, target, val)
            state.log(f"今天是{state.characters[target].name_cn}的生日!大家对TA好感+{val}")

        elif effect == "high_charm_bonus":
            val = params.get("value", 1)
            for cid in cids:
                if state.players[cid].effective_charm >= 30:
                    state.players[cid].permanent_charm_bonus += val
                    state.log(f"{state.characters[cid].name_cn}获得奖学金,魅力+{val}")

        elif effect in ("boost_haruka", "boost_sakuranoin", "boost_urara",
                        "boost_ran", "boost_tsubasa", "boost_mari"):
            self._resolve_character_boost(state, effect)

    def _resolve_character_boost(self, state: GameState, boost_type: str):
        """Resolve character-specific event boosts."""
        char_map = {
            "boost_haruka": "haruka", "boost_sakuranoin": "sakuranoin",
            "boost_urara": "urara", "boost_ran": "ran",
            "boost_tsubasa": "tsubasa", "boost_mari": "mari",
        }
        char_id = char_map.get(boost_type)
        if not char_id or char_id not in state.players:
            return

        player = state.players[char_id]

        if boost_type == "boost_haruka":
            # 文学奖征文: 月見遥技能本时段+5
            player.permanent_charm_bonus += 5
            state.log(f"✍️ {state.characters[char_id].name_cn}获得文学奖!魅力+5!")
        elif boost_type == "boost_urara":
            # 占卜大会: 乌拉拉技能本年限制取消
            player.info_sells_this_year = 0  # reset, unlimited this year
            player.memory["divination_boost"] = True
            state.log(f"🔮 占卜大会!{state.characters[char_id].name_cn}本年度可无限出售情报!")
        elif boost_type == "boost_ran":
            # 不良斗殴: 黒澤蘭技能本时段免费
            player.steal_count_this_year = max(0, player.steal_count_this_year - 1)  # refund one use
            state.log(f"💢 {state.characters[char_id].name_cn}在斗殴中展现了实力!可多抢一次!")
        elif boost_type == "boost_tsubasa":
            # 转校生欢迎会: 七海翼可立即看一人手牌
            if player.is_npc:
                others = [c for c in state.players if c != char_id]
                if others:
                    target = random.choice(others)
                    target_player = state.players[target]
                    cards = [c.name for c in target_player.hand]
                    player.memory["spied_hand"] = {"target": target, "cards": cards}
            state.log(f"🎉 转校生欢迎会!{state.characters[char_id].name_cn}观察了某人的手牌……")
        elif boost_type == "boost_mari":
            # 贵族沙龙: 凤条院茉莉本时段抽+2礼物
            drawn, state.deck = draw_cards(state.deck, 2)
            for card in drawn:
                if card.type == "gift":
                    player.gifts_held.append(card)
                else:
                    player.hand.append(card)
            state.log(f"💎 贵族沙龙!{state.characters[char_id].name_cn}额外获得2张礼物!")
        else:
            player.permanent_charm_bonus += 3
            state.log(f"{state.characters[char_id].name_cn}获得技能强化!魅力+3")

    def _trigger_sakuranoin_event(self, state: GameState):
        """樱花院 skill: event completion bonus."""
        for cid, player in state.players.items():
            if cid == "sakuranoin":
                player.permanent_charm_bonus += 3
            # 校园偶像应援棒: 完成事件额外+1魅力
            for equip in player.equipped:
                if "event_charm_bonus" in equip.mechanics.get("flags", []):
                    player.permanent_charm_bonus += 1
                    state.log(f"{state.characters[cid].name_cn}的应援棒闪光!魅力+1")

    # ── Player Actions ──

    def give_gift(self, from_id: str, to_id: str, card_id: str, from_action: bool = False) -> dict:
        """Give a gift card to another player.
        If from_action=True: costs 1 AP, bypasses gift_action_used check.
        If from_action=False (gift phase): free, sets gift_action_used."""
        state = self.state
        if not state:
            return {"error": "No active game"}

        giver = state.players.get(from_id)
        receiver = state.players.get(to_id)
        if not giver or not receiver:
            return {"error": "Player not found"}

        # Find the gift card (check gifts_held first, then equipped)
        gift = None
        is_equip_gift = False
        for c in giver.gifts_held:
            if c.id == card_id:
                gift = c
                break
        if not gift:
            for c in giver.equipped:
                if c.id == card_id:
                    gift = c
                    is_equip_gift = True
                    break
        if not gift:
            return {"error": "Card not found in gifts or equipment"}

        # AP check for action-phase gifting (must happen BEFORE card removal)
        if from_action:
            if giver.action_points < 1:
                return {"error": "行动点不足"}
            giver.action_points -= 1

        # Remove from giver
        if is_equip_gift:
            giver.equipped.remove(gift)
        else:
            giver.gifts_held.remove(gift)

        # Calculate favor change
        gift_name = gift.name
        base_favor = 15 if is_equip_gift else gift.mechanics.get("give_base", 5)

        # Check if it's the receiver's favorite or disliked gift
        if state.favorites.get(to_id) == gift_name:
            base_favor += 5  # 心头好: +5 extra (5→10, 6→11, 8→13)
        elif state.dislikes.get(to_id) == gift_name:
            base_favor = max(1, base_favor - 4)  # 雷区: base-4 (5→1, 6→2, 8→4)

        # Apply gift buffs (香水 hold effect / 香氛精油 equip)
        for g in giver.gifts_held:
            base_favor += g.mechanics.get("give_effect_bonus", 0)
        for e in giver.equipped:
            base_favor += e.mechanics.get("gift_effect_bonus", 0)

        # Apply favor change
        state.relationships.modify_favor(to_id, from_id, base_favor)

        if not from_action:
            giver.gift_action_used = True

        state.log(f"{state.characters[from_id].name_cn}送给了{state.characters[to_id].name_cn}{gift_name}。",
                  category="romance", private_to=[from_id, to_id])

        # Update task progress
        self._update_task_progress(giver, "gifts_given", 1)

        return {
            "success": True,
            "gift": gift.name,
            "favor_change": base_favor,
            "new_favor": state.relationships.get_favor(to_id, from_id),
        }

    def confess(self, from_id: str, to_id: str, use_card_id: str = None) -> dict:
        """Handle a confession from one player to another."""
        state = self.state
        if not state:
            return {"error": "No active game"}

        confessor = state.players.get(from_id)
        target = state.players.get(to_id)
        if not confessor or not target:
            return {"error": "Player not found"}

        char = state.characters[from_id]
        # Free confession (from climax events) skips charm check AND costs no AP
        is_free = confessor.memory.pop("free_confess", False)
        if not is_free and not char.can_confess(confessor.effective_charm):
            return {"error": f"魅力不足,需要≥{char.confess_threshold}",
                    "your_charm": confessor.effective_charm,
                    "required": char.confess_threshold}

        # Confession costs 1 action point (except free fireworks/graduation confessions)
        if not is_free:
            if confessor.action_points < 1:
                return {"error": "行动点不足", "your_ap": confessor.action_points}
            confessor.action_points -= 1

        # 神薙小夜 passive: when legally confessed to (any outcome), charm +3 & confessor favors her +5
        if to_id == "sayo":
            state.players["sayo"].permanent_charm_bonus += 3
            state.relationships.modify_favor(from_id, "sayo", 5)
            state.log("神薙小夜被人表白,魅力+3,对方对TA好感+5!", category="growth",
                      private_to=[from_id, "sayo"])

        # Check coercion
        is_coerced = (target.memory.get("coerced_by") == from_id and
                      target.memory.get("coerced_turn", -1) == state.turn_index)

        if to_id == "reika":
            return {"success": False, "accepted": False,
                    "reason": "黄金院麗華拒绝所有表白,她要独立胜利。",
                    "voice_line": self.voice_line("reika", "confess_no"),
                    "message": f"{state.characters[to_id].name_cn}高傲地拒绝了。"}

        if to_id == "tsubasa" and state.year < 3:
            return {"success": False, "accepted": False,
                    "reason": "七海翼前两年不交往。",
                    "voice_line": self.voice_line("tsubasa", "confess_no"),
                    "message": f"{state.characters[to_id].name_cn}婉拒了,说还不是时候。"}

        current_partner = state.relationships.get_partner(to_id)
        if current_partner and use_card_id != "relation_coerce" and not is_coerced:
            return {"success": False, "accepted": False,
                    "reason": f"{state.characters[to_id].name_cn}已有伴侣。",
                    "message": "TA已经有交往对象了。"}

        # 胁迫: forced acceptance
        if is_coerced:
            target.memory.pop("coerced_by", None)
            target.memory.pop("coerced_turn", None)
            result = self._resolve_confession_success(state, from_id, to_id)
            # 斯德哥尔摩综合征: +15 favor from coerced to coercer
            state.relationships.modify_favor(to_id, from_id, 15)
            state.log(f"🔗 斯德哥尔摩综合征:{state.characters[to_id].name_cn}对被胁迫的恋情产生了好感+15!", category="romance",
                      private_to=[to_id, from_id])
            return result

        # 暧昧 bonus (from 文化祭 mutual nomination)
        amb_bonus = 0
        if confessor.memory.get("ambiguous") == to_id:
            amb_bonus = 20

        # ── Human target: open a confession reaction window and wait for their choice ──
        if not target.is_npc:
            state.pending_reaction = {
                "type": "confession",
                "attacker_id": from_id,
                "attacker_name": char.name_cn,
                "attacker_identity": char.identity,
                "card_id": use_card_id or "confess",
                "card_name": "表白",
                "card_type": "confession",
                "card_effect": f"{char.name_cn}向你表白了!要接受吗?",
                "target_id": to_id,
                "secondary_target": None,
                "use_card_id": use_card_id,
                "expires_at": 999,
            }
            return {"pending": True, "confession": True, "from": from_id, "to": to_id,
                    "from_name": char.name_cn,
                    "voice_line": self.voice_line(from_id, "confess")}

        # ── NPC target: resolve immediately ──
        if amb_bonus:
            confessor.memory.pop("ambiguous", None)
            target.memory.pop("ambiguous", None)
        favor_for_check = state.relationships.get_favor(to_id, from_id) + amb_bonus

        # 告白书: guaranteed success if both favors >= 50
        if use_card_id == "tool_confessletter":
            favor_to = state.relationships.get_favor(from_id, to_id)
            favor_from = state.relationships.get_favor(to_id, from_id)
            if favor_to >= 50 and favor_from >= 50:
                return self._resolve_confession_success(state, from_id, to_id)

        accepted = self._npc_accept_confession(state, from_id, to_id,
                                               favor_override=favor_for_check)

        if accepted:
            return self._resolve_confession_success(state, from_id, to_id, use_card_id)
        else:
            # 白鳥こころ skill: when SHE confesses and is rejected, her charm +5, target favors her +8
            if from_id == "kokoro":
                state.players["kokoro"].permanent_charm_bonus += 5
                state.relationships.modify_favor(to_id, from_id, 8)
                state.log("白鳥こころ表白被拒!但她魅力+5,对方对TA好感+8!", category="growth",
                          private_to=[to_id, from_id])

            # 血书: if rejected, confessor gains +30 favor toward target
            if use_card_id == "tool_bloodletter":
                state.relationships.modify_favor(from_id, to_id, 30, allow_overflow=True)
                state.log(f"{state.characters[from_id].name_cn}用血书表白被拒,对TA好感暴增+30!", category="conflict",
                          private_to=[from_id, to_id])

            state.log(f"{state.characters[to_id].name_cn}拒绝了{state.characters[from_id].name_cn}的表白。", category="romance",
                      private_to=[to_id, from_id])
            return {"success": False, "accepted": False,
                    "voice_line": self.voice_line(to_id, "confess_no"),
                    "message": f"{state.characters[to_id].name_cn}拒绝了表白。"}

    def _npc_accept_confession(self, state: GameState, from_id: str, to_id: str,
                                favor_override: int = None) -> bool:
        """NPC confession acceptance — fast rules + AI hybrid."""
        favor = favor_override if favor_override is not None else state.relationships.get_favor(to_id, from_id)
        attacker_charm = state.players[from_id].effective_charm

        if favor >= 80:
            return True
        if favor < 20:
            return False
        score = favor + attacker_charm * 0.5
        if score >= 70:
            return True

        # Middle ground: use AI if available
        target_char = state.characters.get(to_id)
        target_player = state.players.get(to_id)
        confessor_player = state.players.get(from_id)
        if target_char and target_player and self.ai_agent.enabled:
            return self.ai_agent.decide_confession(
                target_char, state, to_id, target_player, from_id, confessor_player
            )

        return random.random() < 0.5

    def _resolve_confession_success(self, state: GameState, from_id: str, to_id: str,
                                     use_card_id: str = None) -> dict:
        """Handle successful confession."""
        # Mutual favor gain
        state.relationships.modify_favor(from_id, to_id, 10)
        state.relationships.modify_favor(to_id, from_id, 10)

        # Create relationship
        state.relationships.add_couple(
            from_id, to_id, state.year, state.season, state.turn_index
        )
        state.players[from_id].partner = to_id
        state.players[from_id].partner_since_turn = state.turn_index
        state.players[to_id].partner = from_id
        state.players[to_id].partner_since_turn = state.turn_index

        state.log(f"💕 {state.characters[from_id].name_cn}和{state.characters[to_id].name_cn}开始交往!", category="romance")

        # 尤莉 skill: all favors +8
        if "yuri" in state.players:
            yuri = state.players["yuri"]
            for cid in state.players:
                if cid != "yuri":
                    state.relationships.modify_favor("yuri", cid, 8)
            state.log("尤莉为这对新人感到幸福,对所有人好感+8!", category="growth",
                      private_to=["yuri"])

        # 戒指 extra bonus
        if use_card_id == "gift_ring":
            state.relationships.modify_favor(from_id, to_id, 5)
            state.relationships.modify_favor(to_id, from_id, 5)

        # Update task progress
        self._update_task_progress(state.players[from_id], "confessions_succeeded", 1)

        return {
            "success": True,
            "accepted": True,
            "message": f"{state.characters[to_id].name_cn}接受了!两人开始交往!",
            "couple": [from_id, to_id],
            "voice_line": self.voice_line(to_id, "confess_ok"),
        }

    def date(self, from_id: str, to_id: str) -> dict:
        """Handle a date request."""
        state = self.state
        if not state:
            return {"error": "No active game"}

        dater = state.players.get(from_id)
        target = state.players.get(to_id)
        if not dater or not target:
            return {"error": "Player not found"}

        if dater.action_points < 1:
            return {"error": "Not enough action points"}

        dater.action_points -= 1

        # Target can reject (NPC simplified)
        if target.is_npc:
            favor = state.relationships.get_favor(to_id, from_id)
            if favor < 10:
                return {"success": False, "accepted": False,
                        "reason": "对方拒绝了约会。",
                        "hint": f"TA对你很可能好感不足10",
                        "message": f"{state.characters[to_id].name_cn}拒绝了约会。"}

        # Accept
        state.relationships.modify_favor(from_id, to_id, 5)
        state.relationships.modify_favor(to_id, from_id, 5)

        # Check for 手作便当 hold effect
        for gift in dater.gifts_held:
            if "date_favor_bonus" in gift.mechanics.get("flags", []):
                state.relationships.modify_favor(from_id, to_id, 2)
                state.relationships.modify_favor(to_id, from_id, 2)

        # Check for 丝绸长袜 equip
        for equip in dater.equipped:
            bonus = equip.mechanics.get("date_favor_bonus", 0)
            if bonus:
                state.relationships.modify_favor(from_id, to_id, bonus)
                state.relationships.modify_favor(to_id, from_id, bonus)

        state.log(f"{state.characters[from_id].name_cn}和{state.characters[to_id].name_cn}约会了。",
                  category="romance", private_to=[from_id, to_id])

        self._update_task_progress(dater, "dates_done", 1)
        if to_id == "haruka":
            self._update_task_progress(dater, "date_count", 1)

        return {"success": True, "accepted": True,
                "message": f"和{state.characters[to_id].name_cn}约会了!"}

    def breakup(self, from_id: str) -> dict:
        """Handle a breakup."""
        state = self.state
        if not state:
            return {"error": "No active game"}

        player = state.players.get(from_id)
        if not player or not player.partner:
            return {"error": "Not in a relationship"}

        # Check cannot break up on same turn as getting together
        if player.partner_since_turn == state.turn_index:
            return {"error": "刚交往不能分手(需等至少一回合)"}

        if player.action_points < 2:
            return {"error": "Not enough action points (need 2)"}

        partner_id = player.partner
        partner = state.players.get(partner_id)

        player.action_points -= 2

        # Remove relationship
        state.relationships.remove_couple(from_id, partner_id)
        player.partner = None
        if partner:
            partner.partner = None

        # Both enter heartbreak
        player.heartbreak = True
        player.heartbreak_turns = 1
        if partner:
            partner.heartbreak = True
            partner.heartbreak_turns = 1

        # Heartbreak: -5 temp charm
        player.temp_charm_modifiers.append(Modifier(
            name="心碎", value=-5, duration_turns=1, source="breakup"
        ))
        if partner:
            partner.temp_charm_modifiers.append(Modifier(
                name="心碎", value=-5, duration_turns=1, source="breakup"
            ))

        # Draw heartbreak cards
        hb_card = draw_heartbreak_card()
        player.memory["heartbreak_card"] = hb_card
        state.log(f"{state.characters[from_id].name_cn}获得心碎卡:「{hb_card['name']}」— {hb_card['description']}")
        if partner:
            hb_card2 = draw_heartbreak_card()
            partner.memory["heartbreak_card"] = hb_card2
            state.log(f"{state.characters[partner_id].name_cn}获得心碎卡:「{hb_card2['name']}」— {hb_card2['description']}")

        state.log(f"💔 {state.characters[from_id].name_cn}和{state.characters[partner_id].name_cn}分手了。")

        # 緋宮椿 skill trigger
        self._trigger_tsubaki_breakup(state, from_id, partner_id)

        self._update_task_progress(player, "couples_broken", 1)

        return {"success": True,
                "message": f"和{state.characters[partner_id].name_cn}分手了。双方进入心碎状态。"}

    def _track_tsubaki_contribution(self, player_id: str, a: str, b: str):
        """Track that a player contributed to attacking a couple (for 緋宮椿 skill)."""
        if player_id != "tsubaki":
            return
        tsubaki = self.state.players.get("tsubaki")
        if tsubaki:
            couple_key = str(tuple(sorted([a, b])))
            tsubaki.memory.setdefault("couple_attacks", {})[couple_key] = True

    def _trigger_tsubaki_breakup(self, state: GameState, a: str, b: str):
        """緋宮椿 skill: favor boost when couples break up.
        Only triggers if tsubaki actively contributed to lowering the couple's favor."""
        if "tsubaki" not in state.players:
            return
        tsubaki = state.players["tsubaki"]
        # Check if tsubaki contributed to breaking this couple
        contributed = tsubaki.memory.get("couple_attacks", {})
        couple_key = tuple(sorted([a, b]))
        if not contributed.get(str(couple_key)):
            return  # Tsubaki didn't contribute — no skill trigger

        contributed.pop(str(couple_key), None)
        crush = state.relationships.get_max_favor_target("tsubaki")
        if crush:
            state.relationships.modify_favor("tsubaki", crush, 20, allow_overflow=True)
            tsubaki.permanent_charm_bonus -= 5
            tsubaki.couple_breakup_contributions.append(f"{a}+{b}")
            state.log(f"緋宮椿因拆散情侣触发技能:对{state.characters[crush].name_cn}好感+20(可突破100),魅力-5",
                      category="conflict", private_to=["tsubaki", crush])

    def play_card(self, player_id: str, card_id: str, target_id: str = None,
                  secondary_target: str = None) -> dict:
        """Play a non-gift card from hand."""
        state = self.state
        if not state:
            return {"error": "No active game"}

        player = state.players.get(player_id)
        if not player:
            return {"error": "Player not found"}

        # Find the card in hand
        card = None
        for c in player.hand:
            if c.id == card_id:
                card = c
                break
        if not card:
            for c in player.gifts_held:
                if c.id == card_id:
                    card = c
                    player.gifts_held.remove(c)
                    break
            for c in player.equipped:
                if c.id == card_id:
                    card = c
                    player.equipped.remove(c)
                    break
        if not card:
            return {"error": "Card not found"}

        # If target is NPC and card is attack-type, trigger AI reaction
        is_attack = card.type in ("mind", "relation") and card.name not in ("月下定情",)
        human_id = state.human_player_id
        if is_attack and target_id and target_id != human_id:
            target_player = state.players.get(target_id)
            target_char = state.characters.get(target_id)
            if target_player and target_player.is_npc and target_char:
                attack_info = {
                    "attacker_name": state.characters[player_id].name_cn,
                    "card_name": card.name, "card_effect": card.effect,
                }
                reaction = self.ai_agent.decide_reaction(
                    target_char, state, target_id, target_player, attack_info
                )
                if reaction.get("use_defense") and reaction.get("card_id"):
                    def_card = None
                    for c in target_player.hand:
                        if c.id == reaction["card_id"] and c.type == "defense":
                            def_card = c
                            break
                    if def_card:
                        attack_type = ("relation" if card.type == "relation" else
                            "transfer" if card.name == "移情别恋" else
                            "charm_down" if card.name in ("流言蜚语","抹黑","泼脏水","跟踪曝光") else "mind")
                        blocked = self._check_defense(target_id, attack_type, player_id, def_card.id)
                        if blocked:
                            target_player.hand.remove(def_card)
                            state.discard_pile.append(def_card)
                            state.discard_pile.append(card)
                            if not player.memory.get("free_card_play"):
                                player.action_points = max(0, player.action_points - 1)
                            state.log(f"{target_char.name_cn}用{def_card.name}防御了{card.name}!",
                                      category="conflict", private_to=[player_id, target_id])
                            return {"message": f"攻击被{target_char.name_cn}防御了"}

        if is_attack and target_id == human_id and player.is_npc:
            state.pending_reaction = {
                "attacker_id": player_id,
                "attacker_name": state.characters[player_id].name_cn,
                "card_id": card.id,
                "card_name": card.name,
                "card_type": card.type,
                "card_effect": card.effect,
                "target_id": target_id,
                "secondary_target": secondary_target,
                "expires_at": state.turn_index * 100 + 10,  # 10 second window
            }
            # Remove card but don't resolve yet
            if card in player.hand:
                player.hand.remove(card)
            state.discard_pile.append(card)
            # Deduct attacker AP (unless free_card_play, e.g. school trip last night)
            if not player.memory.get("free_card_play"):
                player.action_points = max(0, player.action_points - 1)
            return {"pending_reaction": True, "reaction": state.pending_reaction}

        # Remove card from hand
        if card in player.hand:
            player.hand.remove(card)
        elif card in player.gifts_held:
            player.gifts_held.remove(card)

        # Handle by card type
        result = {"success": True, "card_played": card.name}

        if card.type == "equip":
            result.update(self._resolve_equip(state, player, card))

        elif card.type == "mind":
            result.update(self._resolve_mind_card(state, player, card, player_id,
                                                   target_id, secondary_target))

        elif card.type == "relation":
            result.update(self._resolve_relation_card(state, player, card, player_id,
                                                       target_id, secondary_target))

        elif card.type == "tool":
            result.update(self._resolve_tool_card(state, player, card, player_id,
                                                   target_id, secondary_target))

        elif card.type == "defense":
            result.update(self._resolve_defense_card(state, player, card, player_id,
                                                      target_id, secondary_target))

        state.discard_pile.append(card)

        # Deduct AP unless free card play (修学旅行 last night)
        if not player.memory.get("free_card_play"):
            player.action_points = max(0, player.action_points - 1)

        # Defend result? Still deduct attacker AP (bug fix: attacker should always pay AP)
        # Already handled above — AP deduction happens regardless of defense outcome.

        return result

    def _resolve_equip(self, state: GameState, player: PlayerState, card: Card) -> dict:
        """Equip an equipment card."""
        if len(player.equipped) >= 2:
            return {"success": False, "error": "装备已满(最多2件),需卸下一件"}
        player.equipped.append(card)
        state.log(f"{state.characters[player.character_id].name_cn}装备了{card.name}")
        return {"message": f"装备了{card.name}!"}

    def unequip(self, player_id: str, card_id: str) -> dict:
        """Remove an equipped item back into the hand (no AP cost)."""
        state = self.state
        if not state:
            return {"error": "No active game"}
        player = state.players.get(player_id)
        if not player:
            return {"error": "Player not found"}
        for c in list(player.equipped):
            if c.id == card_id:
                player.equipped.remove(c)
                player.hand.append(c)
                state.log(f"{state.characters[player_id].name_cn}卸下了{c.name}", category="system")
                return {"success": True, "message": f"卸下了{c.name}"}
        return {"error": "未找到该装备"}

    # ── Defense & Heartbreak Helpers ──

    def _check_defense(self, target_id: str, attack_type: str, attacker_id: str,
                       defense_card_id: str = None) -> bool:
        """Check if target has active defense against this attack.
        If defense_card_id is given (reactive play), check that specific card.
        Otherwise check proactive memory flags.
        Returns True if attack is blocked."""
        state = self.state
        target = state.players.get(target_id)
        if not target:
            return False

        memory = target.memory

        # If a specific defense card was played reactively, check it directly
        if defense_card_id:
            return self._check_reactive_defense(target_id, defense_card_id, attack_type, attacker_id)

        # Equipment: 限定口红 (auto-consume)
        if attack_type == "charm_down":
            for i, equip in enumerate(target.equipped):
                if "block_charm_down_consume" in equip.mechanics.get("flags", []):
                    state.log(f"{state.characters[target_id].name_cn}的限定口红挡住了诋毁!")
                    state.discard_pile.append(equip)
                    target.equipped.pop(i)
                    return True

        # Gift: 护身符 hold effect (auto-consume)
        if attack_type == "charm_down":
            for i, gift in enumerate(target.gifts_held):
                if "block_charm_down_consume" in gift.mechanics.get("flags", []):
                    state.log(f"护身符保护了{state.characters[target_id].name_cn}!")
                    state.discard_pile.append(gift)
                    target.gifts_held.pop(i)
                    return True

        # Proactive defense flags (set by playing defense cards in advance)
        if memory.get("has_talisman") and attack_type in ("mind", "charm_down"):
            memory.pop("has_talisman", None)
            state.log(f"{state.characters[target_id].name_cn}的护符(主动)抵挡了攻击!")
            return True

        if memory.get("has_stillwater") and attack_type == "transfer":
            memory.pop("has_stillwater", None)
            state.log(f"{state.characters[target_id].name_cn}心如止水,免疫了移情别恋!")
            return True

        if memory.get("has_endure") and attack_type == "charm_down":
            memory.pop("has_endure", None)
            state.log(f"{state.characters[target_id].name_cn}默默忍受了诋毁!")
            return True

        if memory.get("has_advocate") and attack_type == "relation":
            memory.pop("has_advocate", None)
            state.log(f"{state.characters[target_id].name_cn}的闺蜜辩护挡下了关系攻击!")
            return True

        # 死心眼: proactive declaration
        stub_target = memory.get("stubborn_for")
        stub_year = memory.get("stubborn_until_year", 0)
        if stub_target and stub_year >= state.year and attack_type == "mind":
            char_name = state.characters.get(stub_target)
            name_str = char_name.name_cn if char_name else stub_target
            state.log(f"{state.characters[target_id].name_cn}死心眼,免疫了对{name_str}的攻心!")
            return True

        return False

    def _check_reactive_defense(self, target_id: str, card_id: str,
                                 attack_type: str, attacker_id: str) -> bool:
        """Check if a specific defense card played reactively can block this attack."""
        state = self.state

        # Map defense cards to what they block
        defense_blocks = {
            "defense_talisman": ["mind", "charm_down"],      # 护符: mind & charm attacks
            "defense_stillwater": ["transfer"],               # 心如止水: 移情别恋
            "defense_endure": ["charm_down"],                 # 默默忍受: charm down
            "defense_advocate": ["relation"],                 # 闺蜜辩护: relation attacks
            "defense_bff": ["mind", "relation", "charm_down"],  # 闺蜜挡刀: all attacks (redirects)
            "defense_reflect": ["mind"],                      # 谣言反弹: reflect rumors
            "defense_amnesia": ["confession"],                # 失忆: cancel confession
            "defense_stubborn": ["mind"],                     # 死心眼: mind immunity
        }

        allowed = defense_blocks.get(card_id, [])
        if attack_type not in allowed:
            state.log(f"{state.characters[target_id].name_cn}的防御卡无法应对此类攻击!",
                      category="conflict", private_to=[target_id, attacker_id])
            return False

        state.log(f"{state.characters[target_id].name_cn}反应式打出防御卡,成功抵挡!",
                  category="conflict", private_to=[target_id, attacker_id])
        return True

    def _get_heartbreak_multiplier(self, player_id: str) -> int:
        """Check if player has 黑化 heartbreak card active."""
        player = self.state.players.get(player_id)
        if player and player.heartbreak and player.memory.get("heartbreak_card", {}).get("id") == "heartbreak_dark":
            return 2
        return 1

    def _has_revenge_blade(self, player_id: str) -> bool:
        """Check if player has 复仇之刃 active, ignoring target defense."""
        player = self.state.players.get(player_id)
        if player and player.heartbreak and player.memory.get("heartbreak_card", {}).get("id") == "heartbreak_revenge":
            return True
        return False

    def _resolve_mind_card(self, state: GameState, player: PlayerState, card: Card,
                           player_id: str, target_id: str, secondary_target: str) -> dict:
        """Resolve mind/heart attack cards."""
        if not target_id:
            return {"success": False, "error": "需要指定目标"}

        target = state.players.get(target_id)
        if not target:
            return {"error": "Target not found"}

        card_name = card.name
        mult = self._get_heartbreak_multiplier(player_id)
        ignore_def = self._has_revenge_blade(player_id)

        # Determine attack type for defense check
        attack_type = "charm_down" if card_name in ("流言蜚语", "抹黑", "泼脏水", "跟踪曝光") else "mind"
        if card_name == "移情别恋":
            attack_type = "transfer"

        # Check target defense (unless attacker has 复仇之刃)
        if not ignore_def and self._check_defense(target_id, attack_type, player_id):
            return {"message": f"{card_name}被防御了!"}

        if card_name == "月下定情":
            if secondary_target:
                val = 20 * mult
                state.relationships.modify_favor(target_id, secondary_target, val)
                state.log(f"{state.characters[target_id].name_cn}对{state.characters[secondary_target].name_cn}使用了月下定情",
                          category="romance", private_to=[player_id, target_id, secondary_target])
            return {"message": f"月下定情:好感+{20*mult}"}

        elif card_name == "谣言中伤":
            if secondary_target:
                val = -15 * mult
                state.relationships.modify_favor(target_id, secondary_target, val)
                state.log(f"{state.characters[target_id].name_cn}对{state.characters[secondary_target].name_cn}使用了谣言中伤",
                          category="conflict", private_to=[player_id, target_id, secondary_target])
            return {"message": f"谣言中伤:好感{15*mult}"}

        elif card_name == "移情别恋":
            if target_id == "reika":
                return {"success": False, "error": "黄金院麗華免疫移情别恋"}
            val = 30 * mult
            state.relationships.modify_favor(target_id, player_id, val)
            state.log(f"{state.characters[target_id].name_cn}对{state.characters[player_id].name_cn}用了移情别恋,心动了",
                      category="romance", private_to=[target_id, player_id])
            return {"message": f"移情别恋:TA对你+{val}好感"}

        elif card_name == "朱砂痣":
            if secondary_target:
                state.relationships.reset_to_initial(target_id, secondary_target)
                state.log(f"{state.characters[target_id].name_cn}对{state.characters[secondary_target].name_cn}的记忆被擦去")
            return {"message": f"朱砂痣:好感重置为初始值"}

        elif card_name == "流言蜚语":
            val = -5 * mult
            target.temp_charm_modifiers.append(Modifier(
                name="流言蜚语", value=val, duration_turns=4, source=player_id
            ))
            state.log(f"🗡 {state.characters[player_id].name_cn}对{state.characters[target_id].name_cn}散布流言蜚语,{state.characters[target_id].name_cn}魅力{val}(持续1学年)",
                      category="conflict", private_to=[player_id, target_id])
            return {"message": f"流言蜚语:目标{val}魅力"}

        elif card_name == "抹黑":
            tval = -10 * mult
            sval = -3
            target.temp_charm_modifiers.append(Modifier(
                name="抹黑", value=tval, duration_turns=1, source=player_id
            ))
            player.temp_charm_modifiers.append(Modifier(
                name="抹黑反噬", value=sval, duration_turns=1, source="self"
            ))
            state.log(f"🗡 {state.characters[player_id].name_cn}对{state.characters[target_id].name_cn}泼了脏水抹黑,{state.characters[target_id].name_cn}魅力{tval}(攻击者自身魅力{sval})",
                      category="conflict", private_to=[player_id, target_id])
            return {"message": f"抹黑:目标{tval}魅力,自身{sval}"}

        elif card_name == "泼脏水":
            val = -8 * mult
            remaining = (4 - SEASONS.index(state.season)) or 4
            target.temp_charm_modifiers.append(Modifier(
                name="泼脏水", value=val, duration_turns=remaining, source=player_id
            ))
            state.log(f"🗡 {state.characters[player_id].name_cn}对{state.characters[target_id].name_cn}泼脏水,{state.characters[target_id].name_cn}魅力{val}(直到学年末)",
                      category="conflict", private_to=[player_id, target_id])
            return {"message": f"泼脏水:目标{val}魅力直到学年末"}

        elif card_name == "跟踪曝光":
            val = -10 * mult
            target.temp_charm_modifiers.append(Modifier(
                name="跟踪曝光", value=val, duration_turns=1, source=player_id
            ))
            state.log(f"🗡 {state.characters[player_id].name_cn}跟踪曝光了{state.characters[target_id].name_cn},{state.characters[target_id].name_cn}魅力{val}(本时段)",
                      category="conflict", private_to=[player_id, target_id])
            return {"message": f"跟踪曝光:目标当前时段{val}魅力"}

        return {"message": f"使用了{card_name}"}

    def _resolve_relation_card(self, state: GameState, player: PlayerState, card: Card,
                                player_id: str, target_id: str, secondary_target: str) -> dict:
        """Resolve relationship attack cards."""
        card_name = card.name

        # Check target defense for attack-type relation cards
        if target_id and card_name in ("夺爱", "信任崩塌", "胁迫", "绯闻发酵", "道德沦丧"):
            ignore_def = self._has_revenge_blade(player_id)
            if not ignore_def and self._check_defense(target_id, "relation", player_id):
                return {"message": f"{card_name}被防御了!"}

        if card_name == "夺爱":
            if player.effective_charm < 40:
                return {"success": False, "error": "魅力需≥40才能使用夺爱"}
            if not target_id:
                return {"success": False, "error": "需要指定目标情侣中的一方"}
            target = state.players.get(target_id)
            if not target or not target.partner:
                return {"success": False, "error": "目标没有伴侣"}
            partner_id = target.partner
            my_favor = state.relationships.get_favor(player_id, target_id)
            partner_favor = state.relationships.get_favor(partner_id, target_id)
            if my_favor <= partner_favor:
                return {"success": False,
                        "error": f"你对TA的好感({my_favor})不超过现任({partner_favor})"}
            # Break couple and form new
            state.relationships.remove_couple(target_id, partner_id)
            state.relationships.add_couple(player_id, target_id, state.year, state.season, state.turn_index)
            player.partner = target_id
            player.partner_since_turn = state.turn_index
            target.partner = player_id
            target.partner_since_turn = state.turn_index
            state.players[partner_id].partner = None
            # Heartbreak for the jilted partner
            state.players[partner_id].heartbreak = True
            state.players[partner_id].heartbreak_turns = 1
            state.log(f"⚡ {state.characters[player_id].name_cn}用夺爱抢走了{state.characters[target_id].name_cn}!")
            self._track_tsubaki_contribution(player_id, target_id, partner_id)
            self._trigger_tsubaki_breakup(state, target_id, partner_id)
            return {"message": f"夺爱成功!和{state.characters[target_id].name_cn}交往了"}

        elif card_name == "信任崩塌":
            if not target_id:
                return {"success": False, "error": "需要指定情侣中的一方"}
            target = state.players.get(target_id)
            if not target or not target.partner:
                return {"success": False, "error": "目标没有伴侣"}
            partner_id = target.partner
            state.relationships.modify_favor(target_id, partner_id, -15)
            state.relationships.modify_favor(partner_id, target_id, -15)
            self._track_tsubaki_contribution(player_id, target_id, partner_id)
            state.log(f"{state.characters[target_id].name_cn}和{state.characters[partner_id].name_cn}信任崩塌",
                      category="conflict", private_to=[target_id, partner_id])
            return {"message": f"信任崩塌:双方互-15好感"}

        elif card_name == "修罗场":
            for couple in list(state.relationships.couples):
                state.relationships.modify_favor(couple.a, couple.b, -10)
                state.relationships.modify_favor(couple.b, couple.a, -10)
                self._track_tsubaki_contribution(player_id, couple.a, couple.b)
            state.log("修罗场降临!所有情侣好感互-10!")
            return {"message": "修罗场:全场情侣互-10好感"}

        elif card_name == "胁迫":
            if not target_id:
                return {"success": False, "error": "需要指定目标"}
            # Mark target as coerced for next turn
            target = state.players.get(target_id)
            if not target:
                return {"error": "Target not found"}
            target.memory["coerced_by"] = player_id
            target.memory["coerced_turn"] = state.turn_index
            state.log(f"{state.characters[target_id].name_cn}被胁迫!",
                      category="conflict", private_to=[player_id, target_id])
            return {"message": f"胁迫:{state.characters[target_id].name_cn}下回合须接受你的表白"}

        elif card_name == "绯闻发酵":
            if not target_id:
                return {"success": False, "error": "需要指定目标"}
            target = state.players.get(target_id)
            if not target:
                return {"error": "Target not found"}
            target.temp_charm_modifiers.append(Modifier(
                name="绯闻", value=-5, duration_turns=1, source=player_id
            ))
            crush = state.relationships.get_max_favor_target(target_id)
            if crush and crush != target_id:
                state.relationships.modify_favor(target_id, crush, -5)
            return {"message": f"绯闻发酵:目标-5魅力且其最爱对其-5好感"}

        elif card_name == "道德沦丧":
            if not target_id:
                return {"success": False, "error": "需要指定目标"}
            target = state.players.get(target_id)
            if not target:
                return {"error": "Target not found"}
            # Target can discard a gift to halve
            halved = False
            if target.gifts_held:
                discarded = target.gifts_held.pop()
                state.discard_pile.append(discarded)
                halved = True
            reduction = -6 if halved else -12
            target.temp_charm_modifiers.append(Modifier(
                name="道德沦丧", value=reduction, duration_turns=1, source=player_id
            ))
            return {"message": f"道德沦丧:目标{reduction}魅力(已{'减半' if halved else '全额'})"}

        return {"message": f"使用了{card_name}"}

    def _resolve_tool_card(self, state: GameState, player: PlayerState, card: Card,
                           player_id: str, target_id: str, secondary_target: str) -> dict:
        """Resolve tool cards."""
        card_name = card.name

        if card_name == "偷窥日记":
            if not target_id:
                return {"success": False, "error": "需要指定玩家"}
            if not secondary_target:
                return {"success": False, "error": "需要指定角色"}
            favor = state.relationships.get_favor(target_id, secondary_target)
            state.log(f"🔍 偷窥日记:{state.characters[target_id].name_cn}对{state.characters[secondary_target].name_cn}的好感是{favor}",
                      category="system", private_to=player_id)
            return {"message": f"偷窥:{state.characters[target_id].name_cn}对{state.characters[secondary_target].name_cn}好感={favor}",
                    "revealed_favor": favor}

        elif card_name == "共享心事":
            if not target_id:
                return {"success": False, "error": "需要指定玩家"}
            if not secondary_target:
                return {"success": False, "error": "需要指定角色"}
            my_favor = state.relationships.get_favor(player_id, secondary_target)
            their_favor = state.relationships.get_favor(target_id, secondary_target)
            state.log(f"🔍 共享心事:你对{state.characters[secondary_target].name_cn}好感{my_favor},{state.characters[target_id].name_cn}对TA好感{their_favor}",
                      category="system", private_to=player_id)
            return {"message": "共享心事:双方互相展示了好感度",
                    "your_favor": my_favor, "their_favor": their_favor}

        elif card_name == "灵光乍现":
            drawn, state.deck = draw_cards(state.deck, 3)
            player.hand.extend(drawn)
            return {"message": f"灵光乍现:抽了{len(drawn)}张牌"}

        elif card_name == "嫉妒之火":
            if not target_id:
                return {"success": False, "error": "需要指定目标"}
            crush = state.relationships.get_max_favor_target(target_id)
            if crush:
                state.log(f"{state.characters[target_id].name_cn}公开声明最爱的人是{state.characters[crush].name_cn}")
                return {"message": f"{state.characters[target_id].name_cn}最爱{state.characters[crush].name_cn}"}
            return {"message": f"{state.characters[target_id].name_cn}当前没有最爱的人"}

        elif card_name == "形象改造":
            player.permanent_charm_bonus += 5
            return {"message": "形象改造:魅力永久+5!"}

        elif card_name == "健身房特训":
            player.permanent_charm_bonus += 3
            drawn, state.deck = draw_cards(state.deck, 1)
            player.hand.extend(drawn)
            return {"message": "健身房特训:魅力+3,额外抽1张"}

        elif card_name == "名媛课程":
            player.permanent_charm_bonus += 6
            player.action_points = max(0, player.action_points - 1)  # -1 next turn
            return {"message": "名媛课程:魅力+6,下回合行动点-1"}

        elif card_name == "突破自我":
            max_charm = max(p.effective_charm for p in state.players.values())
            if player.effective_charm >= max_charm - 15:
                return {"success": False,
                        "error": f"需要魅力低于场上最高15点。你的魅力:{player.effective_charm},场上最高:{max_charm}"}
            player.permanent_charm_bonus += 10
            return {"message": "突破自我:魅力+10!"}

        elif card_name == "偷衣贼":
            if not target_id:
                return {"success": False, "error": "需要指定目标"}
            target = state.players.get(target_id)
            if not target or not target.equipped:
                return {"error": "目标没有装备"}
            discarded = target.equipped.pop()
            state.discard_pile.append(discarded)
            return {"message": f"偷走了{state.characters[target_id].name_cn}的{discarded.name}"}

        elif card_name == "时尚审判":
            if not target_id:
                return {"success": False, "error": "需要指定目标"}
            target = state.players.get(target_id)
            if not target:
                return {"error": "Target not found"}
            equip_names = [e.name for e in target.equipped]
            if equip_names:
                # Auto-remove the first one (simplified; UI can let player choose)
                removed = target.equipped.pop(0)
                state.discard_pile.append(removed)
                return {"message": f"时尚审判:弃置了{removed.name}",
                        "revealed_equips": equip_names}
            return {"message": f"时尚审判:{state.characters[target_id].name_cn}没有装备",
                    "revealed_equips": []}

        elif card_name == "告白书":
            return {"message": "告白书:请在进行表白时使用此卡,若双方好感≥50强制成功",
                    "card_stored": True}

        elif card_name == "血书":
            return {"message": "血书:请在进行表白时使用此卡,被拒后自己对TA好感+30",
                    "card_stored": True}

        return {"message": f"使用了{card_name}"}

    def _resolve_defense_card(self, state: GameState, player: PlayerState, card: Card,
                               player_id: str, target_id: str, secondary_target: str) -> dict:
        """Resolve defense cards. Most are reactive - stored for later use."""
        card_name = card.name

        if card_name == "死心眼":
            if not target_id:
                return {"success": False, "error": "需要指定角色"}
            player.memory["stubborn_for"] = target_id
            player.memory["stubborn_until_year"] = state.year
            return {"message": f"死心眼:本学年对{state.characters[target_id].name_cn}好感免疫攻心卡"}

        elif card_name == "护符":
            player.memory["has_talisman"] = True
            return {"message": "护符已激活:免疫下一次攻心攻击"}

        elif card_name == "心如止水":
            player.memory["has_stillwater"] = True
            return {"message": "心如止水已激活:免疫下一次移情别恋"}

        elif card_name == "默默忍受":
            player.memory["has_endure"] = True
            return {"message": "默默忍受已激活:免疫下一次诋毁"}

        elif card_name == "闺蜜辩护":
            player.memory["has_advocate"] = True
            return {"message": "闺蜜辩护已激活:免疫下一次关系攻击"}

        # Other reactive cards are stored for reaction phase
        return {"message": f"防御卡{card_name}已准备"}

    # ── NPC Simple Actions (Phase 1, no LLM) ──

    def npc_auto_act(self, npc_id: str) -> dict:
        """AI-driven NPC action. Uses DeepSeek; falls back to heuristics."""
        state = self.state
        if not state:
            return {"error": "No active game"}

        player = state.players.get(npc_id)
        char = state.characters.get(npc_id)
        if not player or not player.is_npc or not char:
            return {"error": "Not an NPC"}

        # Get AI decision
        decision = self.ai_agent.decide_main_action(char, state, npc_id, player)
        actions_taken = []

        # Execute gift
        gift_decision = decision.get("送礼")
        if gift_decision and isinstance(gift_decision, dict):
            target = gift_decision.get("对象")
            if target and target in state.players and target != npc_id and player.gifts_held:
                # Pick random gift (not always first)
                gift = random.choice(player.gifts_held)
                result = self.give_gift(npc_id, target, gift.id)
                actions_taken.append({"type": "gift", "target": target, "result": result})
                NPCMemory.increment_counter(player.memory, "gifts_given")

        # Execute action 1
        self._execute_ai_action(npc_id, player, char, decision.get("行动1"), actions_taken)

        # Execute action 2
        self._execute_ai_action(npc_id, player, char, decision.get("行动2"), actions_taken)

        # Declaration
        declaration = decision.get("声明", "")
        if declaration:
            state.log(f"💬 {char.name_cn}: 「{declaration}」")

        # Mark done
        player.action_points = max(0, player.action_points)
        if not actions_taken:
            player.action_points = 0
            player.gift_action_used = True
            actions_taken.append({"type": "pass"})

        return {"success": True, "npc": npc_id, "actions": actions_taken,
                "ai_driven": self.ai_agent.enabled}

    def _execute_ai_action(self, npc_id: str, player: PlayerState, char: Character,
                           action: dict, actions_taken: list):
        """Execute a single AI-decided action."""
        state = self.state
        if not action or not isinstance(action, dict):
            return

        # If a reaction window just opened (e.g. NPC confessed to / attacked the
        # human), halt this NPC's remaining actions until the human responds.
        if state.pending_reaction:
            return

        action_type = action.get("类型", "不行动")
        target = action.get("目标")
        card_name = action.get("卡名")
        reason = action.get("理由", "")

        if action_type == "不行动" or player.action_points <= 0:
            return

        if action_type == "约会" and target and target in state.players:
            result = self.date(npc_id, target)
            actions_taken.append({"type": "date", "target": target, "reason": reason, "result": result})
            NPCMemory.increment_counter(player.memory, "dates_done")

        elif action_type == "表白" and target and target in state.players:
            result = self.confess(npc_id, target)
            actions_taken.append({"type": "confess", "target": target, "reason": reason, "result": result})
            NPCMemory.increment_counter(player.memory, "confessions_made")

        elif action_type == "分手" and player.partner:
            result = self.breakup(npc_id)
            actions_taken.append({"type": "breakup", "reason": reason, "result": result})

        elif action_type == "出卡" and card_name:
            card = None
            for c in player.hand:
                if c.id == card_name or c.name == card_name:
                    card = c
                    break
            if card:
                tgt = target if target in state.players else None
                result = self.play_card(npc_id, card.id, tgt)
                actions_taken.append({"type": "play_card", "card": card.id, "reason": reason, "result": result})

        elif action_type == "技能":
            # Character-specific skills
            if npc_id == "urara" and player.info_sells_this_year < 3:
                cids = list(state.players.keys())
                buyers = [c for c in cids if c != npc_id]
                if buyers:
                    buyer = random.choice(buyers)
                    info_target = random.choice([c for c in cids if c != npc_id and c != buyer])
                    self.sell_info(npc_id, buyer, info_target, "crush", None, random.random() < 0.3)
                    actions_taken.append({"type": "sell_info", "target": buyer, "reason": reason})
            elif npc_id == "ran" and player.steal_count_this_year < 3:
                cids = list(state.players.keys())
                victims = [c for c in cids if c != npc_id and state.players[c].hand]
                if victims:
                    victim = random.choice(victims)
                    self.steal_cards(npc_id, victim)
                    actions_taken.append({"type": "steal_cards", "target": victim, "reason": reason})
            elif npc_id == "haruka":
                crush = state.relationships.get_max_favor_target(npc_id)
                if crush and crush != npc_id:
                    self.self_modify_favor(npc_id, crush, 5)
                    actions_taken.append({"type": "self_modify", "target": crush})
            elif npc_id == "tsubasa" and state.year < 3 and player.seeds_placed < 4:
                cids = list(state.players.keys())
                tgt = random.choice([c for c in cids if c != npc_id])
                self.plant_seed(npc_id, tgt, random.choice(["character", "couple"]))
                actions_taken.append({"type": "plant_seed", "target": tgt})

    # ── Turn Advancement ──

    def advance_turn(self) -> dict:
        """Check if all players are done and advance to next turn if so."""
        state = self.state
        if not state:
            return {"error": "No active game"}

        # Check if all players have used their action points
        all_done = all(p.action_points <= 0 for p in state.players.values())

        if not all_done:
            waiting = [cid for cid, p in state.players.items() if p.action_points > 0]
            return {"can_advance": False, "waiting_players": waiting}

        # Discard excess cards
        for cid, player in state.players.items():
            while len(player.hand) > MAX_HAND_SIZE:
                discarded = player.hand.pop()
                state.discard_pile.append(discarded)
            if cid != "mari":
                while len(player.gifts_held) > player.gift_limit:
                    discarded = player.gifts_held.pop()
                    state.discard_pile.append(discarded)
            self.check_state_tasks(cid)

        # Check for climax events before game-over
        prev_year, prev_season = state.year, state.season

        # Year 1 autumn → 文化祭
        if prev_year == 1 and prev_season == "autumn" and "festival" not in state.climax_done:
            climax = self._trigger_cultural_festival(state)
            if climax.get("pending"):
                return {"can_advance": True, "climax": climax}

        # Year 2 autumn → 修学旅行
        if prev_year == 2 and prev_season == "autumn" and "school_trip" not in state.climax_done:
            climax = self._trigger_school_trip(state)
            if climax.get("pending"):
                return {"can_advance": True, "climax": climax}

        # Check if game is over (after year 3 winter)
        if state.is_final_turn:
            # 毕业典礼
            grad = self._trigger_graduation(state)
            if grad.get("pending") or state.pending_reaction:
                return {"can_advance": True, "climax": {"event": "graduation", "pending": True},
                        "graduation_pending": True}
            state.phase = "game_over"
            return {"can_advance": True, "game_over": True,
                    "summary": self.get_end_summary()}

        # Start new turn
        result = self.start_new_turn()
        result["can_advance"] = True
        return result

    # ── Climax Events ──

    def _trigger_cultural_festival(self, state: GameState) -> dict:
        """一年级末·文化祭. Two phases: nomination + fireworks confession."""
        state.log("🌸 ══════ 文化祭 开始! ══════")
        state.log("文化祭提名阶段:秘密提交想一起逛文化祭的人……")

        cids = list(state.players.keys())
        nominations = {}

        # NPC auto-nominate
        for cid in cids:
            player = state.players[cid]
            if player.is_npc:
                crush = state.relationships.get_max_favor_target(cid)
                if crush and crush != cid:
                    nominations[cid] = crush
                else:
                    nominations[cid] = random.choice([c for c in cids if c != cid])

        # Store for human to nominate
        state.pending_reaction = {
            "attacker_id": "system", "attacker_name": "文化祭",
            "card_id": "climax_festival", "card_name": "文化祭提名",
            "card_type": "event", "card_effect": "秘密提名一位想共游文化祭的人。互相提名→好感+15+暧昧。单向→提名者对该人好感-5。",
            "target_id": state.human_player_id, "secondary_target": None,
            "expires_at": 999, "event_effect": "climax_festival_nominate",
            "npc_nominations": nominations,
        }

        return {"pending": True, "event": "cultural_festival", "phase": "nomination",
                "npc_nominations": nominations}

    def process_festival_nomination(self, human_id: str, nominee_id: str) -> dict:
        """Process the human's festival nomination, then run the fireworks confession."""
        state = self.state
        if not state or not state.pending_reaction:
            return {"error": "No pending festival nomination"}

        noms = state.pending_reaction.get("npc_nominations", {})
        noms[human_id] = nominee_id
        state.pending_reaction = None

        cids = list(state.players.keys())
        nom_count = {}  # count nominations per character

        # Resolve all nominations
        for nominator, nominee in noms.items():
            nom_count[nominee] = nom_count.get(nominee, 0) + 1
            # Check mutual nomination
            if noms.get(nominee) == nominator:
                state.relationships.modify_favor(nominator, nominee, 15)
                state.relationships.modify_favor(nominee, nominator, 15)
                state.players[nominator].memory["ambiguous"] = nominee
                state.players[nominee].memory["ambiguous"] = nominator
                state.log(f"💕 {state.characters[nominator].name_cn}和{state.characters[nominee].name_cn}互相提名!好感+15,进入暧昧状态!", category="romance",
                          private_to=[nominator, nominee])
            else:
                # Unrequited nomination — favor change is silent (private to nominator)
                state.relationships.modify_favor(nominator, nominee, -5)

        # Announce who got nominated (NOT who nominated them — preserves the bluff)
        for cid, count in nom_count.items():
            if count > 0:
                state.log(f"📢 {state.characters[cid].name_cn}被{count}人提名为最想共游的人!", category="romance")

        # Fireworks confession phase
        state.log("🎆 后夜祭烟花表白窗口:零行动点表白机会!", category="romance")
        for cid in cids:
            state.players[cid].memory["free_confess"] = True
        # NPCs take their free confessions now
        self._resolve_npc_free_confessions(state)
        self._trigger_sakuranoin_event(state)
        state.climax_done.add("festival")

        # Offer the human their own free confession (if eligible), else advance
        if self._open_human_free_confession(state, "festival"):
            return {"success": True, "phase": "festival_fireworks",
                    "awaiting_human_confession": True,
                    "message": "后夜祭:轮到你了,要向谁表白吗?"}
        self.start_new_turn()
        return {"success": True, "phase": "festival_fireworks",
                "nominations": nom_count,
                "message": "文化祭结束,二年级开始!"}

    def _resolve_npc_free_confessions(self, state: GameState):
        """During fireworks / graduation, eligible single NPCs confess to their crush."""
        for cid in list(state.players.keys()):
            p = state.players[cid]
            if not p.is_npc or not p.memory.get("free_confess"):
                continue
            p.memory.pop("free_confess", None)
            if p.partner:
                continue
            crush = state.relationships.get_max_favor_target(cid)
            if not crush or crush == cid:
                continue
            tgt = state.players.get(crush)
            if not tgt or tgt.partner:
                continue
            if crush == "reika":
                continue
            if crush == "tsubasa" and state.year < 3:
                continue
            if crush == state.human_player_id:
                # Confessing to the human would open a nested window; skip in batch
                continue
            p.memory["free_confess"] = True  # confess() consumes this as a free confession
            self.confess(cid, crush)

    def _open_human_free_confession(self, state: GameState, phase: str) -> bool:
        """Open a zero-AP confession window for the human if they have eligible targets."""
        human = state.players[state.human_player_id]
        if human.partner:
            return False
        targets = []
        for cid, p in state.players.items():
            if cid == human.character_id or p.partner:
                continue
            if cid == "reika":
                continue
            if cid == "tsubasa" and state.year < 3:
                continue
            targets.append(cid)
        if not targets:
            return False
        human.memory["free_confess"] = True
        state.pending_reaction = {
            "type": "free_confess_window",
            "phase": phase,
            "card_name": "后夜祭表白" if phase == "festival" else "毕业表白",
            "card_type": "event",
            "card_effect": "零行动点表白:选择一人表白,或放弃。",
            "target_id": state.human_player_id,
            "eligible_targets": targets,
            "expires_at": 999,
        }
        return True

    def process_free_confession(self, human_id: str, target_id: str) -> dict:
        """Resolve the human's zero-AP fireworks / graduation confession choice."""
        state = self.state
        reaction = state.pending_reaction
        if not reaction or reaction.get("type") != "free_confess_window":
            return {"error": "No pending free confession window"}
        phase = reaction.get("phase")
        state.pending_reaction = None
        human = state.players[human_id]

        result = {"success": True}
        if target_id and target_id != "skip" and target_id in state.players:
            human.memory["free_confess"] = True
            result = self.confess(human_id, target_id)
        else:
            human.memory.pop("free_confess", None)
            state.log(f"{state.characters[human_id].name_cn}望着烟花,没有说出口。", category="romance")

        if phase == "graduation":
            self._finalize_graduation(state)
            result["game_over"] = True
            result["summary"] = self.get_end_summary()
        else:
            self.start_new_turn()
        return result

    def _apply_night_talk(self, state: GameState, a: str, b: str, night: int):
        """Apply the effects of a night talk (both sides accept)."""
        state.log(f"🌙 第{night+1}晚夜话:{state.characters[a].name_cn}和{state.characters[b].name_cn}深夜长谈……", category="romance")
        state.relationships.modify_favor(a, b, 12)
        state.relationships.modify_favor(b, a, 12)
        # Partner jealousy (both sides, every night)
        for participant, other in [(a, b), (b, a)]:
            partner_id = state.players[participant].partner
            if partner_id and partner_id != other:
                state.relationships.modify_favor(partner_id, participant, -10)
                state.log(f"{state.characters[partner_id].name_cn}对{state.characters[participant].name_cn}的夜话感到猜忌,好感-10", category="conflict",
                          private_to=[partner_id, participant])

    def _finish_school_trip_post_nights(self, state: GameState):
        """Bus accident + last-night chaos — called after all 3 nights."""
        cids = list(state.players.keys())
        state.log("🚌 巴士事故!惊魂一夜让大家更想抓紧身边的人——下个时段每人额外+1行动点!", category="system")
        for cid in cids:
            state.players[cid].pending_bonus_ap += 1
        state.log("⚔️ 修学旅行的余波:下个时段将是出牌与表白的修罗场!", category="conflict")

        self._trigger_sakuranoin_event(state)
        state.climax_done.add("school_trip")

        # Advance turn so school trip won't re-trigger on next advance_turn
        self.start_new_turn()

    def _trigger_school_trip(self, state: GameState) -> dict:
        """二年级末·修学旅行. Night chats + bus accident + last-night free-for-all."""
        state.log("🏨 ══════ 修学旅行 开始! ══════")
        cids = list(state.players.keys())
        human_id = state.human_player_id

        # Resumable: start from the night stored in memory
        start_night = state.players[human_id].memory.pop("school_trip_night", 0)

        # Three nights of random pairings with jealousy
        for night in range(start_night, 3):
            if len(cids) < 2:
                break
            a, b = random.sample(cids, 2)

            # If human is involved, ask them to accept/reject
            if a == human_id or b == human_id:
                other = b if a == human_id else a
                state.players[human_id].memory["school_trip_night"] = night
                state.pending_reaction = {
                    "attacker_id": other,
                    "attacker_name": state.characters[other].name_cn,
                    "card_id": "school_trip_night",
                    "card_name": f"第{night+1}晚夜话",
                    "card_type": "event",
                    "card_effect": f"和{state.characters[other].name_cn}深夜长谈(+12好感,可能引发猜忌)",
                    "target_id": human_id,
                    "secondary_target": None,
                    "expires_at": 999,
                    "event_effect": "school_trip_night_talk",
                    "night": night,
                    "other_id": other,
                }
                return {"pending": True, "event": "school_trip", "phase": "active"}

            # Both NPCs: 30% reject chance each
            can_reject_a = state.players[a].is_npc and random.random() < 0.3
            can_reject_b = state.players[b].is_npc and random.random() < 0.3
            if can_reject_a or can_reject_b:
                rejecter = a if can_reject_a else b
                state.log(f"🌙 第{night+1}晚夜话:{state.characters[rejecter].name_cn}婉拒了夜话……")
                continue

            self._apply_night_talk(state, a, b, night)

        # All 3 nights done — run post-night events
        self._finish_school_trip_post_nights(state)
        return {"pending": True, "event": "school_trip", "phase": "active"}

    def process_school_trip_night(self, human_id: str, accepted: bool) -> dict:
        """Resolve human's choice to accept or reject a night talk."""
        state = self.state
        reaction = state.pending_reaction
        if not reaction or reaction.get("event_effect") != "school_trip_night_talk":
            return {"error": "No pending school trip night talk"}

        night = reaction.get("night", 0)
        other_id = reaction.get("other_id")
        state.pending_reaction = None

        if accepted:
            self._apply_night_talk(state, human_id, other_id, night)
        else:
            state.log(f"🌙 第{night+1}晚夜话:{state.characters[human_id].name_cn}婉拒了夜话……")

        # Continue with remaining nights + post-night events
        return self._trigger_school_trip(state)

    def _trigger_graduation(self, state: GameState) -> dict:
        """三年级末·毕业典礼. Sakura confession → (human window) → second button + scoring."""
        state.log("🎓 ══════ 毕业典礼 ══════", category="system")
        state.log("🌸 樱花告白阶段:最后的零行动点表白!", category="romance")
        for cid in list(state.players.keys()):
            state.players[cid].memory["free_confess"] = True
        # NPCs take their final confessions
        self._resolve_npc_free_confessions(state)

        # Offer the human a final confession; if opened, scoring waits for their choice
        if self._open_human_free_confession(state, "graduation"):
            return {"pending": True, "phase": "graduation_confess"}

        self._finalize_graduation(state)
        return {"done": True}

    def _finalize_graduation(self, state: GameState):
        """Second button + queen declaration + final scoring."""
        # Second button: existing couples can gift +20 favor
        for couple in list(state.relationships.couples):
            state.relationships.modify_favor(couple.a, couple.b, 20)
            state.relationships.modify_favor(couple.b, couple.a, 20)
            state.log(f"🎀 {state.characters[couple.a].name_cn}把第二纽扣送给{state.characters[couple.b].name_cn}!好感+20", category="romance",
                      private_to=[couple.a, couple.b])

        # Queen declaration: 麗華 +15 if still single
        if "reika" in state.players and not state.players["reika"].partner:
            state.players["reika"].permanent_charm_bonus += 15
            state.log(f"👑 女王宣言!{state.characters['reika'].name_cn}保持单身,独立胜利!魅力+15!", category="growth")

        state.log("📊 终局结算……", category="system")
        state.phase = "game_over"

    # ── End Game ──

    # ── Reaction Resolution ──

    def resolve_reaction(self, target_id: str, use_defense: bool, defense_card_id: str = None,
                         event_choice: str = None) -> dict:
        """Resolve a pending reaction. Called by human player after attack or event."""
        state = self.state
        if not state or not state.pending_reaction:
            return {"error": "No pending reaction"}

        reaction = state.pending_reaction

        # Route dedicated reaction types (set by confess / free-confession windows)
        if reaction.get("type") == "confession":
            return self.process_confession_response(target_id, event_choice == "accept")
        if reaction.get("type") == "free_confess_window":
            return self.process_free_confession(target_id, event_choice or "skip")

        # Handle climax event reactions
        event_effect = reaction.get("event_effect", "")
        if event_effect == "school_trip_night_talk" and event_choice:
            return self.process_school_trip_night(target_id, event_choice == "accept")

        if event_effect == "climax_festival_nominate" and event_choice:
            # process_festival_nomination reads npc_nominations off the pending
            # reaction and clears it itself — do NOT null it here.
            return self.process_festival_nomination(target_id, event_choice)

        if event_effect in ("player_choice_charm_or_draw", "player_choice_skip_or_draw"):
            state.pending_reaction = None
            player = state.players.get(target_id)
            if event_effect == "player_choice_charm_or_draw":
                if event_choice == "charm":
                    player.permanent_charm_bonus += 3
                    state.log(f"{state.characters[target_id].name_cn}选择了魅力+3!")
                else:
                    drawn, state.deck = draw_cards(state.deck, 2)
                    player.hand.extend(drawn)
                    state.log(f"{state.characters[target_id].name_cn}选择了抽2张牌")
            elif event_effect == "player_choice_skip_or_draw":
                if event_choice == "draw":
                    drawn, state.deck = draw_cards(state.deck, 2)
                    player.hand.extend(drawn)
                    state.log(f"{state.characters[target_id].name_cn}选择逃课抽牌!")
                else:
                    player.action_points = 0
                    state.log(f"{state.characters[target_id].name_cn}选择参加家长会")
            return {"success": True}

        state.pending_reaction = None

        if not use_defense:
            result = self._execute_pending_attack(reaction)
            result["defended"] = False
            return result

        # Use defense card
        target = state.players.get(target_id)
        if not target:
            return {"error": "Player not found"}

        # Find and remove defense card
        defense_card = None
        for c in target.hand:
            if c.id == defense_card_id:
                defense_card = c
                break
        if not defense_card:
            return {"error": "Defense card not found"}
        target.hand.remove(defense_card)
        state.discard_pile.append(defense_card)

        attack_type = "relation" if reaction["card_type"] == "relation" else (
            "charm_down" if reaction["card_name"] in ("流言蜚语","抹黑","泼脏水","跟踪曝光","绯闻发酵","道德沦丧") else "mind"
        )
        if reaction["card_name"] == "移情别恋":
            attack_type = "transfer"

        blocked = self._check_defense(target_id, attack_type, reaction["attacker_id"], defense_card_id)

        if blocked:
            state.log(f"{state.characters[target_id].name_cn}用{defense_card.name}防御了{reaction['attacker_name']}的{reaction['card_name']}!",
                      category="conflict", private_to=[target_id, reaction["attacker_id"]])
            self._update_task_progress(target, "attacks_defended", 1)
            return {"defended": True, "card_used": defense_card.name,
                    "message": f"用{defense_card.name}成功防御!"}
        else:
            # Defense card couldn't block, attack still goes through
            result = self._execute_pending_attack(reaction)
            result["defended"] = False
            result["message"] = "防御失败," + result.get("message", "攻击生效")
            return result

    def _execute_pending_attack(self, reaction: dict) -> dict:
        """Execute a pending attack after reaction window closes."""
        state = self.state
        card_id = reaction["card_id"]
        attacker_id = reaction["attacker_id"]
        target_id = reaction["target_id"]
        secondary = reaction.get("secondary_target")

        # Reconstruct card (it was already discarded)
        # Use a simple resolution based on card type and name
        card_name = reaction["card_name"]
        card_type = reaction["card_type"]

        if card_type == "mind":
            return self._resolve_mind_attack_direct(card_name, attacker_id, target_id, secondary)
        elif card_type == "relation":
            return self._resolve_relation_attack_direct(card_name, attacker_id, target_id, secondary)
        return {"message": f"受到{card_name}攻击"}

    def _resolve_mind_attack_direct(self, card_name: str, attacker_id: str, target_id: str, secondary: str) -> dict:
        """Directly resolve a mind attack (for pending reactions)."""
        state = self.state
        target = state.players.get(target_id)

        if card_name == "移情别恋":
            if target_id == "reika":
                return {"message": "黄金院麗華免疫移情别恋"}
            state.relationships.modify_favor(target_id, attacker_id, 30)
            state.log(f"{state.characters[target_id].name_cn}被移情别恋影响,对{state.characters[attacker_id].name_cn}好感+30!",
                      category="romance", private_to=[target_id, attacker_id])
            return {"message": f"移情别恋:你对{state.characters[attacker_id].name_cn}+30好感"}

        if card_name == "流言蜚语":
            target.temp_charm_modifiers.append(Modifier(name="流言蜚语", value=-5, duration_turns=4, source=attacker_id))
            state.log(f"{state.characters[target_id].name_cn}被流言蜚语,魅力-5")
            return {"message": "流言蜚语:-5魅力持续1学年"}

        if card_name == "抹黑":
            target.temp_charm_modifiers.append(Modifier(name="抹黑", value=-10, duration_turns=1, source=attacker_id))
            attacker = state.players.get(attacker_id)
            if attacker:
                attacker.temp_charm_modifiers.append(Modifier(name="抹黑反噬", value=-3, duration_turns=1, source="self"))
            state.log(f"{state.characters[target_id].name_cn}被抹黑,魅力-10")
            return {"message": "抹黑:你-10魅力"}

        if card_name == "泼脏水":
            target.temp_charm_modifiers.append(Modifier(name="泼脏水", value=-8, duration_turns=4, source=attacker_id))
            return {"message": "泼脏水:-8魅力直到学年末"}

        if card_name == "跟踪曝光":
            target.temp_charm_modifiers.append(Modifier(name="跟踪曝光", value=-10, duration_turns=1, source=attacker_id))
            return {"message": "跟踪曝光:本时段-10魅力"}

        if card_name == "谣言中伤" and secondary:
            state.relationships.modify_favor(target_id, secondary, -15)
            return {"message": f"谣言中伤:你对{state.characters[secondary].name_cn}好感-15"}

        return {"message": f"受到{card_name}"}

    def _resolve_relation_attack_direct(self, card_name: str, attacker_id: str, target_id: str, secondary: str) -> dict:
        """Directly resolve a relation attack."""
        state = self.state
        target = state.players.get(target_id)

        if card_name == "信任崩塌" and target and target.partner:
            partner_id = target.partner
            state.relationships.modify_favor(target_id, partner_id, -15)
            state.relationships.modify_favor(partner_id, target_id, -15)
            state.log(f"信任崩塌:{state.characters[target_id].name_cn}和伴侣互相猜忌",
                      category="conflict", private_to=[target_id, partner_id])
            return {"message": "信任崩塌:你和伴侣互-15好感"}

        if card_name == "胁迫":
            target.memory["coerced_by"] = attacker_id
            target.memory["coerced_turn"] = state.turn_index
            state.log(f"{state.characters[target_id].name_cn}被胁迫!",
                      category="conflict", private_to=[attacker_id, target_id])
            return {"message": f"胁迫:你必须接受{state.characters[attacker_id].name_cn}下次表白"}

        if card_name == "绯闻发酵":
            target.temp_charm_modifiers.append(Modifier(name="绯闻", value=-5, duration_turns=1, source=attacker_id))
            crush = state.relationships.get_max_favor_target(target_id)
            if crush and crush != target_id:
                state.relationships.modify_favor(target_id, crush, -5)
            return {"message": "绯闻发酵:-5魅力,最爱对你的好感-5"}

        if card_name == "道德沦丧":
            halved = False
            if target.gifts_held:
                target.gifts_held.pop()
                halved = True
            val = -6 if halved else -12
            target.temp_charm_modifiers.append(Modifier(name="道德沦丧", value=val, duration_turns=1, source=attacker_id))
            return {"message": f"道德沦丧:{val}魅力"}

        return {"message": f"受到{card_name}"}

    def get_end_summary(self) -> dict:
        """Calculate final scores and return game summary."""
        state = self.state
        if not state:
            return {"error": "No active game"}

        scores = {}
        for cid, player in state.players.items():
            partner = player.partner
            if partner and cid != "reika":
                # Score = favor toward partner + partner's charm
                favor = state.relationships.get_favor(cid, partner)
                partner_charm = state.players[partner].effective_charm
                score = favor + partner_charm
            elif cid == "reika":
                # 独立胜利: self-love + own charm + 15 bonus
                score = player.favor_self + player.effective_charm + 15
            else:
                # Single: own charm only
                score = player.effective_charm

            scores[cid] = {
                "name": state.characters[cid].name_cn,
                "score": score,
                "charm": player.effective_charm,
                "partner": state.characters[partner].name_cn if partner and partner in state.characters else None,
                "completed_tasks": len(player.completed_tasks),
            }

        # Sort by score descending
        ranking = sorted(scores.items(), key=lambda x: x[1]["score"], reverse=True)

        ranking_rows = []
        for i, (cid, info) in enumerate(ranking):
            player = state.players[cid]
            partner = player.partner
            favor = (state.relationships.get_favor(cid, partner)
                     if (partner and cid != "reika") else None)
            partner_charm = (state.players[partner].effective_charm
                             if (partner and partner in state.players) else None)
            ranking_rows.append({
                "rank": i + 1,
                "id": cid,
                "name": info["name"],
                "score": info["score"],
                "charm": info["charm"],
                "partner": info["partner"],        # partner display name (or None)
                "partner_name": info["partner"],    # alias for the frontend
                "favor": favor,                     # this player's favor toward partner
                "partner_charm": partner_charm,     # partner's charm
            })

        return {
            "scores": dict(ranking),
            "winner": ranking[0][0] if ranking else None,
            "winner_name": state.characters[ranking[0][0]].name_cn if ranking else None,
            "ranking": ranking_rows,
            "log": state.public_log,
        }

    # ── Helpers ──

    def _update_task_progress(self, player: PlayerState, track: str, increment: int = 1):
        """Update hidden task progress."""
        if not player.tasks:
            return
        current = player.task_progress.get(track, 0)
        player.task_progress[track] = current + increment

        # Check for completion
        for task in player.tasks:
            tid = task["id"]
            if tid in player.completed_tasks:
                continue
            tracked_field = task.get("track", "")
            target = task.get("target_count", 1)
            if tracked_field == track:
                if player.task_progress.get(track, 0) >= target:
                    self._complete_task(player, tid)

    def _complete_task(self, player: PlayerState, task_id: str):
        """Mark a task as completed and grant rewards."""
        if task_id in player.completed_tasks:
            return
        player.completed_tasks.append(task_id)
        bonus = 5
        if player.character_id == "sakuranoin":
            bonus = 8  # 樱花院额外+3
        player.permanent_charm_bonus += bonus
        drawn, self.state.deck = draw_cards(self.state.deck, 2)
        player.hand.extend(drawn)
        # 钢笔 equip bonus: extra draw
        for equip in player.equipped:
            if "task_extra_draw" in equip.mechanics.get("flags", []):
                extra, self.state.deck = draw_cards(self.state.deck, 1)
                player.hand.extend(extra)

        task_name = next((t["name"] for t in (player.tasks or []) if t["id"] == task_id), task_id)
        # A hidden task is private intel — only the player who completed it sees the detail;
        # everyone else just perceives the resulting (public) charm change.
        self.state.log(
            f"✨ 你完成了隐藏任务「{task_name}」!魅力+{bonus},抽2张牌!",
            category="growth", private_to=[player.character_id])

    def check_state_tasks(self, player_id: str):
        """Check state-based tasks at end of turn. Called during settlement."""
        state = self.state
        player = state.players.get(player_id)
        if not player or not player.tasks:
            return

        cids = list(state.players.keys())
        for task in player.tasks:
            tid = task["id"]
            if tid in player.completed_tasks:
                continue
            track = task.get("track", "")
            target = task.get("target_count", 1)

            if track == "current_equips":
                if len(player.equipped) >= target:
                    self._complete_task(player, tid)
            elif track == "same_gift_count":
                gift_names = [g.name for g in player.gifts_held]
                for name in set(gift_names):
                    if gift_names.count(name) >= target:
                        self._complete_task(player, tid)
                        break
            elif track == "max_favor":
                for t in cids:
                    if t != player_id and state.relationships.get_favor(player_id, t) >= target:
                        self._complete_task(player, tid)
                        break
            elif track == "current_charm":
                if player.effective_charm >= target:
                    self._complete_task(player, tid)
            elif track == "is_highest_charm":
                max_charm = max(p.effective_charm for p in state.players.values())
                if player.effective_charm >= max_charm:
                    self._complete_task(player, tid)
            elif track == "admirers_count":
                count = 0
                for cid in cids:
                    if cid != player_id and state.relationships.get_favor(cid, player_id) >= 40:
                        count += 1
                if count >= target:
                    self._complete_task(player, tid)
            elif track == "same_partner_turns":
                if player.partner and (state.turn_index - player.partner_since_turn) >= target:
                    self._complete_task(player, tid)
            elif track == "partner_exists":
                if player.partner:
                    self._complete_task(player, tid)
            elif track == "specific_favor":
                target_id = task.get("target_id")
                if target_id and state.relationships.get_favor(target_id, player_id) >= target:
                    self._complete_task(player, tid)

    # ── Character Skill Actions ──

    def sell_info(self, seller_id: str, buyer_id: str, info_target: str,
                  info_type: str, price_card_id: str = None, lie: bool = False) -> dict:
        """乌拉拉 情报霸权: sell information to another player."""
        state = self.state
        seller = state.players.get(seller_id)
        buyer = state.players.get(buyer_id)

        if not seller or seller.character_id != "urara":
            return {"error": "只有乌拉拉可以出售情报"}
        if seller.info_sells_this_year >= 3 and not seller.memory.get("divination_boost"):
            return {"error": "本年度出售次数已用完(3次)"}

        # Determine the info
        actual_crush = state.relationships.get_max_favor_target(info_target)
        if lie:
            others = [c for c in state.players if c != info_target and c != actual_crush]
            reported = random.choice(others) if others else actual_crush
        else:
            reported = actual_crush

        # Transfer payment
        if price_card_id and buyer:
            card_found = None
            for c in buyer.hand + buyer.gifts_held:
                if c.id == price_card_id:
                    card_found = c
                    break
            if card_found:
                if card_found in buyer.hand:
                    buyer.hand.remove(card_found)
                elif card_found in buyer.gifts_held:
                    buyer.gifts_held.remove(card_found)
                seller.hand.append(card_found)
                state.log(f"{state.characters[buyer_id].name_cn}用{card_found.name}购买了情报!",
                          category="system", private_to=[seller_id, buyer_id])

        seller.info_sells_this_year += 1
        seller.memory.setdefault("info_sales", []).append({
            "buyer": buyer_id, "target": info_target,
            "told": reported, "actual": actual_crush, "truth": not lie,
        })

        target_name = state.characters[info_target].name_cn
        actual_name = state.characters[actual_crush].name_cn if actual_crush in state.characters else "没有特别心动的人"
        told_name = state.characters[reported].name_cn if reported in state.characters else "没有特别心动的人"

        # Public maneuver stays between the two parties only.
        state.log(f"🔮 {state.characters[seller_id].name_cn}向{state.characters[buyer_id].name_cn}出售了情报……",
                  category="system", private_to=[seller_id, buyer_id])
        # The seller (you) learns the *truth* — keep it in your private event log to review.
        intel = f"🔍 情报到手:{target_name}最心动的人是 {actual_name}。"
        if lie:
            intel += f"(你向{state.characters[buyer_id].name_cn}谎称是 {told_name})"
        state.log(intel, category="system", private_to=[seller_id])

        return {"success": True,
                "reported_crush": reported if reported in state.characters else None,
                "reported_name": told_name,
                "actual_crush": actual_crush if actual_crush in state.characters else None,
                "actual_name": actual_name,
                "info_target": info_target,
                "info_target_name": target_name,
                "lied": lie,
                "message": f"情报到手:{target_name}最心动的是 {actual_name}"
                           + (f",而你告诉买家的是 {told_name}。" if lie else "。")}

    def consult_urara(self, asker_id: str, target_id: str,
                      price_card_id: str = None) -> dict:
        """与乌拉拉沟通: pay 乌拉拉 one card to learn everything `target_id` did
        THIS turn (this season). No usage cap. If the target hasn't acted yet
        this turn there is nothing to report and no card is spent."""
        state = self.state
        if "urara" not in state.players:
            return {"success": False, "error": "本局没有乌拉拉,无处打听情报。"}
        asker = state.players.get(asker_id)
        if not asker:
            return {"success": False, "error": "玩家不存在"}
        if asker_id == "urara":
            return {"success": False, "error": "你本就洞悉一切,无需向自己打听。"}
        target = state.players.get(target_id)
        if not target or target_id == asker_id:
            return {"success": False, "error": "请选择另一名少女打听。"}

        target_name = state.characters[target_id].name_cn

        def _strip_prefix(t: str) -> str:
            # entries look like "[Y2 春] ……" — drop that leading tag
            if t.startswith("[") and "] " in t:
                return t.split("] ", 1)[1]
            return t

        # Everything the target was involved in THIS turn that the asker can't
        # already see (i.e. private entries that don't already include the asker).
        cur = state.turn_index
        revealed = []
        for e in state.public_log:
            if e.get("turn") != cur:
                continue
            pt = e.get("private_to")
            if not pt:
                continue  # public — asker already sees it, no need to sell it
            if isinstance(pt, str):
                pt = [pt]
            if target_id in pt and asker_id not in pt:
                revealed.append(_strip_prefix(e["text"]))

        if not revealed:
            # Target hasn't done anything hidden this turn → nothing to sell, no charge.
            return {"success": False,
                    "error": f"{target_name} 本回合还没有任何可打听的动向。",
                    "no_charge": True}

        # Pay 乌拉拉 one card.
        urara = state.players["urara"]
        paid_name = None
        if price_card_id:
            card = next((c for c in asker.hand + asker.gifts_held
                         if c.id == price_card_id), None)
            if card:
                (asker.hand if card in asker.hand else asker.gifts_held).remove(card)
                urara.hand.append(card)
                paid_name = card.name
        if not paid_name:
            return {"success": False, "error": "需要支付乌拉拉一张牌才能打听。"}

        # Transaction is private between the asker and 乌拉拉 (she always sees it).
        state.log(f"🕵 {state.characters[asker_id].name_cn}向乌拉拉打听了{target_name}的动向(支付「{paid_name}」)",
                  category="system", private_to=[asker_id, "urara"])
        # Persist the intel in the asker's own feed so it can be reviewed later.
        for txt in revealed:
            state.log(f"🔍 [{target_name}] {txt}", category="system", private_to=[asker_id])

        return {"success": True,
                "target_id": target_id,
                "target_name": target_name,
                "paid": paid_name,
                "activities": revealed,
                "message": f"乌拉拉透露了 {target_name} 本回合的 {len(revealed)} 条动向。"}

    def steal_cards(self, thief_id: str, victim_id: str) -> dict:
        """黒澤蘭 强取豪夺: look at target's hand and steal 2 cards."""
        state = self.state
        thief = state.players.get(thief_id)
        victim = state.players.get(victim_id)

        if not thief or thief.character_id != "ran":
            return {"error": "只有黒澤蘭可以使用强取豪夺"}
        if thief.steal_count_this_year >= 3:
            return {"error": "本年度抢牌次数已用完(3次)"}

        victim_hand = [{"id": c.id, "name": c.name, "type": c.type} for c in victim.hand]
        thief.steal_count_this_year += 1
        thief.temp_charm_modifiers.append(Modifier(
            name="强取豪夺", value=-2, duration_turns=1, source="self"
        ))
        state.log(f"💢 {state.characters[thief_id].name_cn}强取了{state.characters[victim_id].name_cn}的手牌!魅力-2")

        return {"success": True, "victim_hand": victim_hand, "victim_id": victim_id}

    def steal_cards_confirm(self, thief_id: str, victim_id: str, card_ids: list[str]) -> dict:
        """Confirm which cards to steal."""
        state = self.state
        thief = state.players.get(thief_id)
        victim = state.players.get(victim_id)

        stolen = []
        for cid in card_ids[:2]:  # max 2
            for c in list(victim.hand):
                if c.id == cid:
                    victim.hand.remove(c)
                    thief.hand.append(c)
                    stolen.append(c.name)
                    break

        state.log(f"{state.characters[thief_id].name_cn}抢走了{', '.join(stolen)}!")
        return {"success": True, "stolen": stolen}

    def plant_seed(self, planter_id: str, target_id: str, seed_type: str) -> dict:
        """七海翼 潜伏者: plant a seed on a couple or character."""
        state = self.state
        planter = state.players.get(planter_id)

        if not planter or planter.character_id != "tsubasa":
            return {"error": "只有七海翼可以播种"}
        if state.year >= 3:
            return {"error": "第三年不能再播种"}
        if planter.seeds_placed >= 4:
            return {"error": "种子已用完(最多4个)"}
        if state.year == 1 and planter.seeds_placed >= 2:
            return {"error": "本学年播种已达上限(2个)"}
        if state.year == 2 and (planter.seeds_placed - 2) >= 2:
            return {"error": "本学年播种已达上限(2个)"}

        planter.seeds_placed += 1
        planter.memory.setdefault("seeds", []).append({
            "target": target_id, "type": seed_type, "planted_turn": state.turn_index,
        })
        state.log(f"🌱 {state.characters[planter_id].name_cn}在{state.characters[target_id].name_cn}身上埋下了种子……")
        return {"success": True, "seeds_left": 4 - planter.seeds_placed}

    def self_modify_favor(self, player_id: str, target_id: str, delta: int) -> dict:
        """月見遥 自我守心: adjust own favor ±5 per turn."""
        state = self.state
        player = state.players.get(player_id)

        if not player or player.character_id != "haruka":
            return {"error": "只有月見遥可以使用自我守心"}
        if abs(delta) > 5:
            return {"error": "每次只能调整±5"}

        state.relationships.modify_favor(player_id, target_id, delta)
        direction = "+" if delta > 0 else ""
        state.log(f"📖 {state.characters[player_id].name_cn}调整了对{state.characters[target_id].name_cn}的好感({direction}{delta})",
                  category="growth", private_to=[player_id, target_id])
        return {"success": True, "new_favor": state.relationships.get_favor(player_id, target_id)}

    def rescue_action(self, rescuer_id: str, target_id: str) -> dict:
        """修学旅行巴士事故: rescue someone."""
        state = self.state
        rescuer = state.players.get(rescuer_id)

        if not rescuer or not rescuer.memory.get("bus_accident"):
            return {"error": "现在没有巴士事故"}
        if rescuer.action_points < 1:
            return {"error": "行动点不足"}

        rescuer.action_points -= 1
        state.relationships.modify_favor(target_id, rescuer_id, 20)
        state.log(f"🚑 {state.characters[rescuer_id].name_cn}在巴士事故中救了{state.characters[target_id].name_cn}!被救者好感+20!",
                  category="romance", private_to=[rescuer_id, target_id])
        rescuer.memory.pop("bus_accident", None)
        return {"success": True, "message": f"救了{state.characters[target_id].name_cn}"}

    def get_state_for_player(self, player_id: str) -> dict:
        """Get the game state filtered for a specific player (information isolation)."""
        state = self.state
        if not state:
            return {"error": "No active game"}

        cids = list(state.players.keys())
        player = state.players.get(player_id)

        return {
            "game_id": state.game_id,
            "year": state.year,
            "season": state.season,
            "season_cn": SEASON_NAMES_CN.get(state.season, state.season),
            "turn_index": state.turn_index,
            "phase": state.phase,
            "is_final_turn": state.is_final_turn,
            "human_player_id": state.human_player_id,

            # My info
            "my_character": {
                "id": player.character_id,
                "name": state.characters[player.character_id].name_cn,
                "identity": state.characters[player.character_id].identity,
                "charm": player.effective_charm,
                "base_charm": player.base_charm,
                "confess_threshold": state.characters[player.character_id].confess_threshold,
                "skill": state.characters[player.character_id].skill,
                "personality": state.characters[player.character_id].personality,
            },
            "my_hand": [{"id": c.id, "name": c.name, "type": c.type, "effect": c.effect,
                         "hold_effect": c.hold_effect, "give_effect": c.give_effect,
                         "rarity": c.rarity, "image": c.image}
                        for c in player.hand],
            "my_gifts": [{"id": c.id, "name": c.name, "type": c.type, "effect": c.effect,
                          "hold_effect": c.hold_effect, "give_effect": c.give_effect,
                          "rarity": c.rarity, "image": c.image}
                         for c in player.gifts_held],
            "my_equipped": [{"id": c.id, "name": c.name, "effect": c.effect, "image": c.image}
                            for c in player.equipped],
            "my_favor_book": {t: state.relationships.get_favor(player_id, t)
                              for t in cids if t != player_id},
            "my_favor_self": player.favor_self if player.character_id == "reika" else None,
            "my_action_points": player.action_points,
            "my_gift_used": player.gift_action_used,
            "my_partner": player.partner,
            "my_tasks": [
                {"id": t["id"], "name": t["name"], "condition": t["condition"],
                 "completed": t["id"] in player.completed_tasks}
                for t in (player.tasks or [])
            ],
            "my_heartbreak": player.heartbreak,

            # Public info
            "all_characters": {
                cid: {
                    "name": state.characters[cid].name_cn,
                    "identity": state.characters[cid].identity,
                    "charm": p.effective_charm,
                    "is_npc": p.is_npc,
                    "has_partner": p.partner is not None,
                    "heartbreak": p.heartbreak,
                }
                for cid, p in state.players.items()
            },
            "couples": [
                {"a": c.a, "b": c.b,
                 "a_name": state.characters[c.a].name_cn,
                 "b_name": state.characters[c.b].name_cn}
                for c in state.relationships.couples
            ],
            "turn_order": state.turn_order,
            "current_actor": state.turn_order[state.current_actor_index] if state.turn_order and state.current_actor_index < len(state.turn_order) else None,
            "current_actor_name": (
                state.characters[state.turn_order[state.current_actor_index]].name_cn
                if state.turn_order and state.current_actor_index < len(state.turn_order)
                and state.turn_order[state.current_actor_index] in state.characters
                else None
            ),
            "other_hand_counts": {cid: len(p.hand) for cid, p in state.players.items() if cid != player_id},
            "other_gift_counts": {cid: len(p.gifts_held) for cid, p in state.players.items() if cid != player_id},
            "deck_remaining": len(state.deck),
            "log": self._log_slice(0, player_id)[-25:],  # last 25 entries visible to this player
            "pending_reaction": state.pending_reaction,
        }
