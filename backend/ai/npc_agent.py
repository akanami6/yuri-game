"""NPC decision engine with DeepSeek API integration."""

import json
import time
import os
import random
from typing import Optional

from models.character import Character
from models.game_state import GameState, PlayerState


# DeepSeek config
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")


class NPCAgent:
    """AI-driven NPC decision maker with DeepSeek API."""

    def __init__(self, api_key: str = None):
        self.api_key = api_key or DEEPSEEK_API_KEY
        self.enabled = bool(self.api_key and "sk-" in self.api_key)

    # ── Main Decision ──

    def decide_main_action(self, character: Character, state: GameState,
                           player_id: str, player_state: PlayerState) -> dict:
        """Decide the NPC's full set of actions for a turn.

        Returns a dict with: gift, action1, action2, declaration
        Falls back to heuristic if API unavailable.
        """
        if not self.enabled:
            return self._heuristic_decide(character, state, player_id, player_state)

        try:
            prompt = self._build_main_prompt(character, state, player_id, player_state)
            raw = self._call_api(prompt)
            result = self._parse_json(raw)
            return self._validate_decision(result, character, state, player_id, player_state)
        except Exception as e:
            print(f"[NPCAgent] DeepSeek API failed for {character.name_cn}: {e}")
            return self._heuristic_decide(character, state, player_id, player_state)

    # ── Reaction Decision ──

    def decide_reaction(self, character: Character, state: GameState,
                        player_id: str, player_state: PlayerState,
                        attack_info: dict) -> dict:
        """Decide whether to use a defense card when attacked.

        Returns: {"use_defense": bool, "card_id": str|None, "target": str|None}
        """
        if not self.enabled:
            return self._heuristic_reaction(character, state, player_state, attack_info)

        try:
            prompt = self._build_reaction_prompt(character, state, player_id,
                                                  player_state, attack_info)
            raw = self._call_api(prompt)
            result = self._parse_json(raw)
            return result
        except Exception as e:
            print(f"[NPCAgent] Reaction API failed for {character.name_cn}: {e}")
            return self._heuristic_reaction(character, state, player_state, attack_info)

    # ── Confession Decision ──

    def decide_confession(self, character: Character, state: GameState,
                          target_id: str, target_state: PlayerState,
                          confessor_id: str, confessor_state: PlayerState) -> bool:
        """Decide whether to accept a confession (middle-ground cases only).

        Returns True if accepted, False if rejected.
        """
        if not self.enabled:
            favor = state.relationships.get_favor(target_id, confessor_id)
            return favor >= 50 or random.random() < 0.4

        try:
            prompt = f"""你是{character.name_cn}（{character.identity}），性格{character.personality}。

{confessor_state.character_id}向你表白了。
你对TA的好感度：{state.relationships.get_favor(target_id, confessor_id)}
TA的魅力值：{confessor_state.effective_charm}
你当前有伴侣：{target_state.partner is not None}

请决定是否接受表白。只输出JSON：
{{"accept": true/false, "reason": "15字内"}}"""
            raw = self._call_api(prompt)
            result = self._parse_json(raw)
            return result.get("accept", False)
        except Exception:
            favor = state.relationships.get_favor(target_id, confessor_id)
            return favor >= 50 or random.random() < 0.4

    # ── API Call ──

    def _call_api(self, prompt: str, max_retries: int = 2) -> str:
        """Call DeepSeek API with retry logic."""
        for attempt in range(max_retries + 1):
            try:
                from openai import OpenAI
                client = OpenAI(
                    api_key=self.api_key,
                    base_url=DEEPSEEK_BASE_URL,
                    timeout=25,
                )
                resp = client.chat.completions.create(
                    model=DEEPSEEK_MODEL,
                    messages=[
                        {"role": "system", "content": "你是一个百合恋爱桌游的NPC角色。你必须只输出JSON，无任何前言、后缀或解释。"},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.7,
                    max_tokens=600,
                    response_format={"type": "json_object"},
                )
                return resp.choices[0].message.content
            except Exception as e:
                if attempt < max_retries:
                    time.sleep(2 ** attempt)
                else:
                    raise

    # ── JSON Parsing ──

    def _parse_json(self, raw: str) -> dict:
        """Parse JSON from API response, handling markdown fences."""
        text = raw.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines)
        return json.loads(text)

    # ── Prompt Building ──

    def _build_main_prompt(self, character: Character, state: GameState,
                           player_id: str, player_state: PlayerState) -> str:
        """Build the main decision prompt per spec §6.2."""
        cids = list(state.players.keys())
        favor_book = {t: state.relationships.get_favor(player_id, t)
                      for t in cids if t != player_id}

        couples = [(c.a, state.characters[c.a].name_cn, c.b, state.characters[c.b].name_cn)
                   for c in state.relationships.couples]

        charm_table = {cid: p.effective_charm for cid, p in state.players.items()}

        gifts = [f"{g.name}({g.give_effect or g.hold_effect or ''})"
                 for g in player_state.gifts_held]
        equips = [e.name for e in player_state.equipped]
        cards = [f"{c.name}[{c.type}]({c.effect})" for c in player_state.hand]

        hand_counts = {cid: len(p.hand) for cid, p in state.players.items()
                       if cid != player_id}

        tasks = [(t["name"], t["condition"],
                  t["id"] in player_state.completed_tasks)
                 for t in (player_state.tasks or [])]

        memory_str = json.dumps(player_state.memory, ensure_ascii=False, indent=2)

        return f"""你正在扮演百合恋爱桌游中的角色:【{character.name_cn}】

═══ 角色固定信息 ═══
身份:{character.identity}
性格:{character.personality}
技能:{character.skill.description}
策略原型:{character.ai_strategy}

═══ 当前游戏状态 ═══
学年:{state.year} / 时段:{state.season}
我的ID:{player_id}
我的魅力:{player_state.effective_charm} (基础{player_state.base_charm})
我的表白阈值:{character.confess_threshold}
我的行动点:{player_state.action_points}
我已送过礼:{player_state.gift_action_used}
我的伴侣:{player_state.partner or '无'}
我心碎状态:{player_state.heartbreak}

═══ 我的手牌 ═══
礼物:{gifts if gifts else '无'}
装备:{equips if equips else '无'}
功能卡:{cards if cards else '无'}

═══ 我的好感账本(私密) ═══
{json.dumps(favor_book, ensure_ascii=False)}

═══ 公开信息 ═══
场上情侣:{couples if couples else '无'}
各角色当前魅力:{json.dumps(charm_table, ensure_ascii=False)}
其他人手牌数量:{json.dumps(hand_counts, ensure_ascii=False)}

═══ 我的隐藏任务 ═══
{json.dumps(tasks, ensure_ascii=False)}

═══ 角色记忆 ═══
{memory_str}

═══ 决策要求 ═══
根据你的策略原型决定本时段全部行动。注意:
- 你不是计算器,扮演性格中带~15%的非最优决策概率
- 偶尔做"虽然不是最优但符合人设"的选择
- 优先目标是最大化终局分数

输出严格的JSON,无任何其他文本:
{{
  "送礼": {{"对象": "角色ID或null", "理由": "30字内"}} 或 null,
  "行动1": {{"类型": "约会|出卡|表白|分手|完成任务|出售情报|技能|不行动", "目标": "角色ID或null", "卡名": "卡名或null", "理由": "30字内"}},
  "行动2": {{"类型": "约会|出卡|表白|分手|完成任务|出售情报|技能|不行动", "目标": "角色ID或null", "卡名": "卡名或null", "理由": "30字内"}} 或 null,
  "声明": "可选留言30字内"
}}"""

    def _build_reaction_prompt(self, character: Character, state: GameState,
                                player_id: str, player_state: PlayerState,
                                attack_info: dict) -> str:
        """Build the reaction decision prompt."""
        defenses = [f"{c.name}({c.effect})" for c in player_state.hand
                    if c.type == "defense"]
        remaining = (3 - state.year) * 4 + (4 - ["spring","summer","autumn","winter"].index(state.season))

        key_rels = {}
        crush = state.relationships.get_max_favor_target(player_id)
        if crush:
            key_rels["最爱"] = crush
        if player_state.partner:
            key_rels["伴侣"] = player_state.partner

        return f"""你是{character.name_cn}。
现在你被【{attack_info.get('attacker_name', '?')}】用【{attack_info.get('card_name', '?')}】攻击。
攻击效果:{attack_info.get('card_effect', '?')}

你手中可用的防御卡:
{defenses if defenses else '无'}

本年还剩{remaining}时段。
你的关键关系:{json.dumps(key_rels, ensure_ascii=False)}

评估利弊:
- 防御卡用了就没了
- 攻击造成的损失能否承受
- 你的人设倾向(参考策略原型)

输出JSON:
{{"use_defense": true/false, "card_id": "卡ID或null", "target": "若闺蜜挡刀需转移目标,否则null"}}"""

    # ── Heuristic Fallbacks ──

    def _heuristic_decide(self, character: Character, state: GameState,
                          player_id: str, player_state: PlayerState) -> dict:
        """Simple heuristic decision when AI is unavailable."""
        cids = list(state.players.keys())
        others = [c for c in cids if c != player_id]
        crush = state.relationships.get_max_favor_target(player_id)

        decision = {"送礼": None, "行动1": None, "行动2": None, "声明": ""}

        # Gift
        if not player_state.gift_action_used and player_state.gifts_held and crush:
            decision["送礼"] = {"对象": crush, "理由": "对TA有好感"}

        # Action 1: date crush
        if player_state.action_points >= 1 and crush:
            decision["行动1"] = {"类型": "约会", "目标": crush, "理由": "增进感情"}

        # Action 2: play card or confess
        if player_state.action_points >= 1:
            favor_from_crush = state.relationships.get_favor(crush, player_id)
            if favor_from_crush >= 40 and not state.relationships.get_partner(player_id):
                decision["行动2"] = {"类型": "表白", "目标": crush, "理由": "时机成熟"}
            elif player_state.hand:
                usable = [c for c in player_state.hand if c.type in ("tool", "equip")]
                if usable:
                    target = random.choice(others)
                    decision["行动2"] = {"类型": "出卡", "目标": target,
                                         "卡名": usable[0].id, "理由": "合理利用"}

        return decision

    def _heuristic_reaction(self, character: Character, state: GameState,
                            player_state: PlayerState, attack_info: dict) -> dict:
        """Simple heuristic reaction."""
        defenses = [c for c in player_state.hand if c.type == "defense"]
        if not defenses:
            return {"use_defense": False, "card_id": None, "target": None}
        # Use defense 60% of the time if available
        if random.random() < 0.6:
            d = random.choice(defenses)
            return {"use_defense": True, "card_id": d.id, "target": None}
        return {"use_defense": False, "card_id": None, "target": None}

    # ── Decision Validation ──

    def _validate_decision(self, decision: dict, character: Character,
                           state: GameState, player_id: str,
                           player_state: PlayerState) -> dict:
        """Validate and sanitize AI output."""
        if not isinstance(decision, dict):
            return self._heuristic_decide(character, state, player_id, player_state)

        cids = list(state.players.keys())
        valid_ids = set(cids)

        # Validate gift target
        gift = decision.get("送礼")
        if gift and isinstance(gift, dict):
            if gift.get("对象") not in valid_ids:
                gift["对象"] = None

        # Validate actions
        for key in ("行动1", "行动2"):
            action = decision.get(key)
            if action and isinstance(action, dict):
                if action.get("目标") not in valid_ids:
                    action["目标"] = None

        return decision
