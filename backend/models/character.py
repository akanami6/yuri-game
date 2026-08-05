"""Character model for the yuri game."""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Skill:
    name: str
    description: str
    trigger: str


@dataclass
class Character:
    id: str
    name_cn: str
    name_jp: str
    identity: str
    initial_charm: int
    confess_threshold: Optional[int]
    personality: str
    skill: Skill
    ai_strategy: str
    initial_ap: int = 2
    voice_lines: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> "Character":
        skill_data = data.get("skill", {})
        skill = Skill(
            name=skill_data.get("name", ""),
            description=skill_data.get("description", ""),
            trigger=skill_data.get("trigger", ""),
        )
        return cls(
            id=data["id"],
            name_cn=data["name_cn"],
            name_jp=data["name_jp"],
            identity=data["identity"],
            initial_charm=data["initial_charm"],
            confess_threshold=data.get("confess_threshold"),
            personality=data["personality"],
            skill=skill,
            ai_strategy=data["ai_strategy"],
            initial_ap=data.get("initial_ap", 2),
            voice_lines=data.get("voice_lines", {}),
        )

    @property
    def effective_confess_threshold(self) -> int:
        """Get the effective confess threshold. None/null = no threshold (can always confess)."""
        if self.confess_threshold is None:
            return 0  # no threshold — can confess at any charm
        return self.confess_threshold

    def can_confess(self, current_charm: int) -> bool:
        """Check if this character can confess based on their charm.
        None/null threshold means no restriction (黒澤蘭, 七海翼)."""
        if self.confess_threshold is None:
            return True  # no threshold — always allowed
        return current_charm >= self.confess_threshold
