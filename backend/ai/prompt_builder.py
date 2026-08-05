"""Prompt assembly utilities for NPC AI decisions.

Separates prompt construction from API calls for testability.
"""

import json
from models.character import Character
from models.game_state import GameState, PlayerState


class PromptBuilder:
    """Build structured prompts for different NPC decision types."""

    @staticmethod
    def build_main_decision(character: Character, state: GameState,
                            player_id: str, player_state: PlayerState) -> str:
        """Build the main turn decision prompt per spec §6.2 template."""
        cids = list(state.players.keys())

        # Favor book (private)
        favor_book = {}
        for t in cids:
            if t != player_id:
                favor_book[t] = state.relationships.get_favor(player_id, t)
            elif character.id == "reika":
                favor_book["自己"] = player_state.favor_self

        # Public couples
        couples = []
        for c in state.relationships.couples:
            a_name = state.characters[c.a].name_cn if c.a in state.characters else c.a
            b_name = state.characters[c.b].name_cn if c.b in state.characters else c.b
            couples.append(f"{a_name}×{b_name}")

        # Charm table
        charm_table = {}
        for cid, p in state.players.items():
            name = state.characters[cid].name_cn if cid in state.characters else cid
            charm_table[name] = p.effective_charm

        # Hand summary
        gifts = [g.name for g in player_state.gifts_held]
        equips = [e.name for e in player_state.equipped]
        cards = [f"{c.name}[{c.type}]" for c in player_state.hand]

        # Memory
        memory_str = json.dumps(player_state.memory, ensure_ascii=False, indent=2)

        # Character-specific info
        char_info = ""
        if character.id == "urara" and "year_start_crushes" in player_state.memory:
            crushes = player_state.memory["year_start_crushes"]
            char_info = f"已知最爱对象:{json.dumps(crushes, ensure_ascii=False)}"

        prompt = f"""你正在扮演百合恋爱桌游中的角色:【{character.name_cn}】

═══ 角色固定信息 ═══
身份:{character.identity}
性格:{character.personality}
技能:{character.skill.description}
策略原型:{character.ai_strategy}

═══ 当前游戏状态 ═══
学年:{state.year} / 时段:{state.season}
我的魅力:{player_state.effective_charm} (基础{player_state.base_charm})
我的表白阈值:{character.confess_threshold}
我的行动点:{player_state.action_points}

═══ 我的手牌 ═══
礼物:{gifts if gifts else '无'}
装备:{equips if equips else '无'}
功能卡:{cards if cards else '无'}

═══ 我的好感账本(私密) ═══
{json.dumps(favor_book, ensure_ascii=False)}

═══ 公开信息 ═══
场上情侣:{couples if couples else '无'}
各角色当前魅力:{json.dumps(charm_table, ensure_ascii=False)}
我的伴侣:{player_state.partner or '无'}

═══ 技能赋予的特殊情报(若有) ═══
{char_info or '无'}

═══ 角色记忆 ═══
{memory_str}

═══ 决策要求 ═══
根据你的策略原型决定本时段全部行动。注意:
- 你不是计算器,扮演性格中带~15%的非最优决策概率
- 偶尔做"虽然不是最优但符合人设"的选择

输出严格的JSON,无任何其他文本:
{{
  "送礼": {{"对象": "角色ID", "卡名": "卡名", "理由": "30字内"}} 或 null,
  "行动1": {{"类型": "约会|出卡|表白|分手|完成任务|出售情报|技能|不行动", "目标": "角色ID或null", "卡名": "卡名或null", "理由": "30字内"}},
  "行动2": {{"类型": "约会|出卡|表白|分手|完成任务|出售情报|技能|不行动", "目标": "角色ID或null", "卡名": "卡名或null", "理由": "30字内"}} 或 null,
  "声明": "可选 — 例如愿意出售情报给某人,或留言30字内"
}}"""
        return prompt

    @staticmethod
    def build_reaction_decision(character: Character, state: GameState,
                                 player_state: PlayerState,
                                 attack_info: dict) -> str:
        """Build reaction decision prompt per spec §6.3."""
        defenses = [f"{c.name}({c.effect})" for c in player_state.hand
                    if c.type == "defense"]

        season_idx = ["spring","summer","autumn","winter"].index(state.season)
        remaining = (3 - state.year) * 4 + (4 - season_idx)

        key_rels = {}
        crush = state.relationships.get_max_favor_target(character.id) if hasattr(state, 'relationships') else None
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
{{"use_defense": true/false, "card_id": "卡ID或null", "target": "若闺蜜挡刀,转移目标"}}"""
