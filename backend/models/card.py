"""Card model for the yuri game."""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Card:
    id: str
    name: str
    type: str  # gift, equip, mind, relation, defense, tool
    rarity: str  # common, uncommon, rare
    effect: str
    image: str
    count: int  # how many copies in the deck
    mechanics: dict = field(default_factory=dict)

    # Optional fields for gift cards
    hold_effect: Optional[str] = None
    give_effect: Optional[str] = None

    @classmethod
    def from_dict(cls, data: dict) -> "Card":
        return cls(
            id=data["id"],
            name=data["name"],
            type=data["type"],
            rarity=data["rarity"],
            effect=data.get("effect", data.get("give_effect", "")),
            image=data.get("image", ""),
            count=data.get("count", 1),
            mechanics=data.get("mechanics", {}),
            hold_effect=data.get("hold_effect"),
            give_effect=data.get("give_effect"),
        )

    @property
    def is_gift(self) -> bool:
        return self.type == "gift"

    @property
    def is_equip(self) -> bool:
        return self.type == "equip"

    @property
    def is_mind(self) -> bool:
        return self.type == "mind"

    @property
    def is_relation(self) -> bool:
        return self.type == "relation"

    @property
    def is_defense(self) -> bool:
        return self.type == "defense"

    @property
    def is_tool(self) -> bool:
        return self.type == "tool"

    @property
    def is_reactive(self) -> bool:
        """Defense cards can be played reactively."""
        return self.type == "defense"
