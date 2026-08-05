"""Core game state model for the yuri card game."""

from dataclasses import dataclass, field
from typing import Optional
from .character import Character
from .card import Card
from .relationship import Modifier, Relationship, RelationshipManager
import random
import json
import os


# ── constants ──
SEASONS = ["spring", "summer", "autumn", "winter"]
SEASON_NAMES_CN = {"spring": "春", "summer": "夏", "autumn": "秋", "winter": "冬"}
MAX_HAND_SIZE = 7
MAX_GIFT_HOLD = 3
MAX_EQUIP = 2
TOTAL_YEARS = 3
TURNS_PER_YEAR = 4  # 4 seasons
ACTIONS_PER_TURN = 2


@dataclass
class PlayerState:
    """Per-player state within a game."""
    character_id: str
    is_npc: bool
    charm: int
    base_charm: int
    permanent_charm_bonus: int = 0
    temp_charm_modifiers: list[Modifier] = field(default_factory=list)

    hand: list[Card] = field(default_factory=list)
    gifts_held: list[Card] = field(default_factory=list)
    equipped: list[Card] = field(default_factory=list)

    action_points: int = ACTIONS_PER_TURN
    gift_action_used: bool = False
    extra_gift_available: bool = False  # for 凤条院茉莉
    pending_bonus_ap: int = 0  # extra AP applied to the next turn (e.g. 修学旅行 巴士事故)

    partner: Optional[str] = None
    partner_since_turn: int = -1

    tasks: list[dict] = field(default_factory=list)
    completed_tasks: list[str] = field(default_factory=list)
    task_progress: dict[str, int] = field(default_factory=dict)

    skill_uses: dict[str, int] = field(default_factory=dict)
    heartbreak: bool = False
    heartbreak_turns: int = 0
    memory: dict = field(default_factory=dict)

    # Skill-specific tracking
    seeds_placed: int = 0  # 七海翼
    secret_target: Optional[str] = None  # 七海翼's target
    year_skill_uses: dict[str, int] = field(default_factory=dict)  # per-year skill use count
    info_sells_this_year: int = 0  # 乌拉拉
    steal_count_this_year: int = 0  # 黒澤蘭
    couple_breakup_contributions: list[str] = field(default_factory=list)  # 緋宮椿
    favor_self: int = 0  # 黄金院麗華 self-love

    @property
    def effective_charm(self) -> int:
        """Calculate current effective charm including all modifiers."""
        total = self.base_charm + self.permanent_charm_bonus
        # Add equipment bonuses
        for equip in self.equipped:
            total += self._get_equip_charm_bonus(equip)
        # Apply temp modifiers
        for mod in self.temp_charm_modifiers:
            total += mod.value
        # Apply gift hold effects
        for gift in self.gifts_held:
            total += self._get_gift_charm_bonus(gift)
        return max(0, total)

    def _get_equip_charm_bonus(self, card: Card) -> int:
        """Extract charm bonus from an equipment card's mechanics."""
        return card.mechanics.get("charm_bonus", 0)

    def _get_gift_charm_bonus(self, card: Card) -> int:
        """Extract charm bonus from a gift's hold mechanics."""
        return card.mechanics.get("hold_charm_bonus", 0)

    @property
    def gift_limit(self) -> int:
        """Get this player's gift holding limit. 凤条院茉莉 has no limit."""
        if self.character_id == "mari":
            return 999
        bonus = sum(eq.mechanics.get("gift_limit_bonus", 0) for eq in self.equipped)
        return MAX_GIFT_HOLD + bonus

    @property
    def hand_size(self) -> int:
        return len(self.hand)


@dataclass
class GameState:
    """Top-level game state."""
    year: int = 1
    season: str = "spring"
    turn_index: int = 0  # absolute turn counter (0-11)
    phase: str = "setup"  # setup, gift_phase, action_phase, reaction_phase, settlement, game_over

    players: dict[str, PlayerState] = field(default_factory=dict)
    characters: dict[str, Character] = field(default_factory=dict)
    turn_order: list[str] = field(default_factory=list)
    current_actor_index: int = 0

    deck: list[Card] = field(default_factory=list)
    discard_pile: list[Card] = field(default_factory=list)
    event_deck: list[dict] = field(default_factory=list)
    event_discard: list[dict] = field(default_factory=list)

    relationships: RelationshipManager = field(default_factory=RelationshipManager)
    public_log: list[str] = field(default_factory=list)

    # Secret assignments per character
    favorites: dict[str, str] = field(default_factory=dict)  # char_id -> favorite gift type
    dislikes: dict[str, str] = field(default_factory=dict)   # char_id -> disliked gift type

    # Pending reactive windows
    pending_reaction: Optional[dict] = None
    reaction_timeout: int = 10

    game_id: str = ""
    human_player_id: str = ""

    # Climax events already resolved this game (defensive against re-trigger)
    climax_done: set = field(default_factory=set)

    def log(self, message: str, category: str = "system", private_to: str | None = None):
        """Add a structured public log entry.

        category: 'romance' | 'conflict' | 'growth' | 'system'
        private_to: a character_id if this entry should only be visible to that player
                    (e.g. peeked favor values), otherwise None for public.
        """
        prefix = f"[Y{self.year} {SEASON_NAMES_CN.get(self.season, self.season)}]"
        self.public_log.append({
            "text": f"{prefix} {message}",
            "category": category,
            "private_to": private_to,
            "turn": self.turn_index,
        })

    @property
    def current_turn_name(self) -> str:
        return f"Y{self.year} {SEASON_NAMES_CN.get(self.season, self.season)}"

    @property
    def is_final_turn(self) -> bool:
        return self.year == TOTAL_YEARS and self.season == "winter"

    def get_player_hand(self, player_id: str) -> list[Card]:
        """Get a player's non-gift, non-equip hand cards (for display)."""
        player = self.players.get(player_id)
        if not player:
            return []
        return [c for c in player.hand if c.type not in ("gift", "equip")]

    def can_player_act(self, player_id: str) -> bool:
        """Check if a player still has action points."""
        player = self.players.get(player_id)
        return player is not None and player.action_points > 0


# ── Data loading utilities ──

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")


def load_characters() -> dict[str, Character]:
    """Load all characters from JSON."""
    path = os.path.join(DATA_DIR, "characters.json")
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return {c["id"]: Character.from_dict(c) for c in data}


def load_cards() -> list[Card]:
    """Load all cards from JSON and expand by count."""
    path = os.path.join(DATA_DIR, "cards.json")
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    cards = []
    for item in data:
        count = item.get("count", 1)
        for _ in range(count):
            cards.append(Card.from_dict(item))
    return cards


def load_events() -> list[dict]:
    """Load all events from JSON."""
    path = os.path.join(DATA_DIR, "events.json")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_tasks() -> list[dict]:
    """Load all tasks from JSON."""
    path = os.path.join(DATA_DIR, "tasks.json")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_deck() -> list[Card]:
    """Build and shuffle a fresh deck of all cards."""
    cards = load_cards()
    random.shuffle(cards)
    return cards


def build_event_deck() -> list[dict]:
    """Build and shuffle a fresh event deck."""
    events = load_events()
    random.shuffle(events)
    return events


# ── Heartbreak cards ──

HEARTBREAK_CARDS = [
    {"id": "heartbreak_dark", "name": "黑化", "effect": "本时段所有攻击卡效果翻倍",
     "description": "本时段你的所有攻击卡数值效果×2"},
    {"id": "heartbreak_revenge", "name": "复仇之刃", "effect": "无视目标的防御卡一次",
     "description": "你下一张攻击卡无视目标的防御卡"},
    {"id": "heartbreak_despair", "name": "自暴自弃", "effect": "抽5张牌,自身魅力-3(永久)",
     "description": "抽5张牌,永久魅力-3"},
]


def draw_heartbreak_card() -> dict:
    """Draw a random heartbreak card."""
    import random
    return random.choice(HEARTBREAK_CARDS)


def draw_cards(deck: list[Card], count: int) -> tuple[list[Card], list[Card]]:
    """Draw `count` cards from the deck. Returns (drawn_cards, remaining_deck).

    The deck is only 59 cards while a full game draws several hundred, so it is
    topped up with a freshly shuffled deck whenever it can't cover the request.
    """
    while count > len(deck):
        deck = deck + build_deck()
    drawn = deck[:count]
    deck = deck[count:]
    return drawn, deck
