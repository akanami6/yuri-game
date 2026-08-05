"""Relationship and favor management."""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Modifier:
    """A temporary buff/debuff on a player."""
    name: str
    value: int
    duration_turns: int  # how many turns remaining
    source: str  # what caused this modifier


@dataclass
class Relationship:
    """A public couple relationship."""
    a: str  # player character_id or player_index
    b: str
    since_year: int
    since_season: str
    since_turn: int  # absolute turn index

    def involves(self, player_id: str) -> bool:
        return self.a == player_id or self.b == player_id

    def other(self, player_id: str) -> str:
        return self.b if self.a == player_id else self.a


class RelationshipManager:
    """Manages all relationships and favor books."""

    def __init__(self):
        self.couples: list[Relationship] = []
        # favor_books[player_id][target_id] = favor_value
        self.favor_books: dict[str, dict[str, int]] = {}
        # Track initial favor values for "朱砂痣" card
        self.initial_favors: dict[str, dict[str, int]] = {}

    def init_player(self, player_id: str, targets: list[str]):
        """Initialize a player's favor book with zero values."""
        self.favor_books[player_id] = {t: 0 for t in targets}

    def set_favor(self, player_id: str, target_id: str, value: int):
        """Set favor value directly."""
        if player_id not in self.favor_books:
            self.favor_books[player_id] = {}
        self.favor_books[player_id][target_id] = max(0, min(100, value))

    def get_favor(self, player_id: str, target_id: str) -> int:
        """Get favor value, returns 0 if not set."""
        return self.favor_books.get(player_id, {}).get(target_id, 0)

    def modify_favor(self, player_id: str, target_id: str, delta: int, allow_overflow: bool = False):
        """Modify favor by delta. Clamped to 0-100 unless overflow allowed."""
        current = self.get_favor(player_id, target_id)
        new_val = current + delta
        if not allow_overflow:
            new_val = max(0, min(100, new_val))
        self.favor_books[player_id][target_id] = new_val

    def save_initial_favors(self, player_id: str):
        """Save current favor values as initial (for 朱砂痣 card)."""
        if player_id in self.favor_books:
            self.initial_favors[player_id] = dict(self.favor_books[player_id])

    def get_initial_favor(self, player_id: str, target_id: str) -> int:
        """Get the initial favor value."""
        return self.initial_favors.get(player_id, {}).get(target_id, 0)

    def reset_to_initial(self, player_id: str, target_id: str):
        """Reset favor to initial value (朱砂痣 effect)."""
        initial = self.get_initial_favor(player_id, target_id)
        self.favor_books[player_id][target_id] = initial

    def get_partner(self, player_id: str) -> Optional[str]:
        """Get a player's current partner, or None."""
        for couple in self.couples:
            if couple.involves(player_id):
                return couple.other(player_id)
        return None

    def is_couple(self, a: str, b: str) -> bool:
        """Check if two players are a couple."""
        for couple in self.couples:
            if couple.involves(a) and couple.involves(b):
                return True
        return False

    def add_couple(self, a: str, b: str, year: int, season: str, turn: int) -> Relationship:
        """Create a new couple relationship."""
        rel = Relationship(a=a, b=b, since_year=year, since_season=season, since_turn=turn)
        self.couples.append(rel)
        return rel

    def remove_couple(self, a: str, b: str):
        """Remove a couple relationship."""
        self.couples = [c for c in self.couples if not (c.involves(a) and c.involves(b))]

    def get_max_favor_target(self, player_id: str) -> Optional[str]:
        """Get the character this player has the highest favor towards."""
        book = self.favor_books.get(player_id, {})
        if not book:
            return None
        return max(book, key=book.get)

    def count_admirers(self, target_id: str, threshold: int = 40) -> int:
        """Count how many players have favor >= threshold towards target."""
        count = 0
        for player_id, book in self.favor_books.items():
            if player_id != target_id and book.get(target_id, 0) >= threshold:
                count += 1
        return count
