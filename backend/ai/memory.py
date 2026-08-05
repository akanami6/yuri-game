"""NPC memory persistence — tracks past events, attitudes, and goals.

Memory structure per spec §6.4:
{
  "attacks_received": [...],
  "info_sold": [...],
  "stance_labels": {...},
  "private_goal": "...",
  "events_witnessed": [...],
}
"""

import json
from typing import Optional


class NPCMemory:
    """Manages persistent NPC memory across turns."""

    @staticmethod
    def init_memory(character_id: str) -> dict:
        """Create a fresh memory for a new NPC."""
        return {
            "attacks_received": [],
            "info_sold": [],
            "stance_labels": {},
            "private_goal": "",
            "events_witnessed": [],
            "confessions_made": 0,
            "confessions_received": 0,
            "dates_done": 0,
            "gifts_given": 0,
        }

    @staticmethod
    def record_attack(memory: dict, turn: str, source: str, card_name: str, impact: str):
        """Record that this NPC was attacked."""
        memory.setdefault("attacks_received", []).append({
            "turn": turn,
            "source": source,
            "card": card_name,
            "impact": impact,
        })
        # Update stance
        stances = memory.setdefault("stance_labels", {})
        stances[source] = "hostile"

    @staticmethod
    def record_info_sale(memory: dict, buyer: str, info: str, truth: bool, profit: str):
        """Record an information sale (乌拉拉)."""
        memory.setdefault("info_sold", []).append({
            "buyer": buyer,
            "info": info,
            "truth": truth,
            "profit": profit,
        })

    @staticmethod
    def set_stance(memory: dict, character_id: str, stance: str):
        """Set stance toward a character: hostile, neutral, favorable, crush."""
        memory.setdefault("stance_labels", {})[character_id] = stance

    @staticmethod
    def get_stance(memory: dict, character_id: str) -> str:
        """Get current stance toward a character."""
        return memory.get("stance_labels", {}).get(character_id, "neutral")

    @staticmethod
    def set_goal(memory: dict, goal: str):
        """Set the NPC's private goal for the current year."""
        memory["private_goal"] = goal

    @staticmethod
    def record_event(memory: dict, event_name: str, detail: str):
        """Record witnessing a public event."""
        memory.setdefault("events_witnessed", []).append({
            "event": event_name,
            "detail": detail,
        })

    @staticmethod
    def increment_counter(memory: dict, counter: str):
        """Increment a counter (confessions, dates, gifts)."""
        memory[counter] = memory.get(counter, 0) + 1

    @staticmethod
    def to_json(memory: dict) -> str:
        """Serialize memory to JSON string for prompt injection."""
        return json.dumps(memory, ensure_ascii=False, indent=2)

    @staticmethod
    def summarize(memory: dict) -> str:
        """Get a brief summary of NPC's state of mind."""
        stances = memory.get("stance_labels", {})
        attacks = memory.get("attacks_received", [])
        goal = memory.get("private_goal", "")

        summary_parts = []
        if goal:
            summary_parts.append(f"目标:{goal}")
        if attacks:
            recent = attacks[-3:]
            summary_parts.append(f"最近受攻击:{len(recent)}次")
        if stances:
            hostile = [k for k, v in stances.items() if v == "hostile"]
            favorable = [k for k, v in stances.items() if v in ("favorable", "crush")]
            if hostile:
                summary_parts.append(f"警惕:{', '.join(hostile[:3])}")
            if favorable:
                summary_parts.append(f"在意:{', '.join(favorable[:3])}")

        return "; ".join(summary_parts) if summary_parts else "暂无特别记忆"
