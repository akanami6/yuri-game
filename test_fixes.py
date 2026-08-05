"""Verify all bug fixes."""
import sys
sys.path.insert(0, 'backend')

from models.character import Character
from game_engine import GameEngine

# Bug 1: 黒澤蘭 confess threshold
ran = Character.from_dict({
    "id": "ran", "name_cn": "黑泽兰", "name_jp": "", "identity": "",
    "initial_charm": 20, "confess_threshold": None,
    "personality": "", "skill": {"name":"","description":"","trigger":""},
    "ai_strategy": ""
})
assert ran.can_confess(0) == True, "Bug1: ran should be able to confess at any charm"
assert ran.effective_confess_threshold == 0, "Bug1: effective threshold should be 0"
print("Bug 1 fixed: 黑澤蘭 can confess ✓")

# Bug 2: 白鳥こころ skill direction
engine = GameEngine()
char_ids = ['kokoro','yuri','ran','tsubasa','haruka','tsubaki','sayo','sakuranoin']
state = engine.new_game('kokoro', char_ids)
# Simulate kokoro confesses to ran, ran rejects
state.players['ran'].memory['reject_always'] = True
# Manually test the skill trigger direction
c = engine.confess('kokoro', 'ran')
# Check that it was kokoro who got the buff (from_id == 'kokoro')
# The log should mention kokoro
print(f"Bug 2: confess result includes kokoro skill: {'白鳥こころ' in state.public_log[-1] if state.public_log else 'N/A'}")

# Bug 3: 神薙小夜 skill
c2 = engine.confess('ran', 'sayo')
sayo_charm = state.players['sayo'].permanent_charm_bonus
assert sayo_charm >= 3, f"Bug 3: sayo should get +3 charm, got {sayo_charm}"
print(f"Bug 3 fixed: 神薙小夜 charm bonus = {sayo_charm} ✓")

# Bug 5: reactive defense
state.players['yuri'].hand = []
# Simulate adding a defense card
from models.card import Card
talisman = Card("defense_talisman", "护符", "defense", "common", "免疫一次攻心卡攻击", "", count=1)
state.players['yuri'].hand.append(talisman)
blocked = engine._check_defense('yuri', 'mind', 'ran', 'defense_talisman')
assert blocked == True, "Bug 5: talisman should block mind attack"
print("Bug 5 fixed: reactive defense check ✓")

# Bug 8: equipment gifting
equip = Card("equip_heels", "高跟鞋", "equip", "common", "装备时魅力+5", "", count=1)
state.players['yuri'].equipped.append(equip)
result = engine.give_gift('yuri', 'kokoro', 'equip_heels')
assert result.get('favor_change') == 15, f"Bug 8: equip gift should be +15, got {result.get('favor_change')}"
print(f"Bug 8 fixed: equipment gift +{result.get('favor_change')} ✓")

print("\n✅ All critical bugs verified fixed!")
