"""Eval metrics: recall@budget, distractor rate, token cost, routing accuracy."""
from __future__ import annotations


def gold_recall(pack_contents: list[str], gold: set[str]) -> float:
    if not gold:
        return 1.0
    return len(gold & set(pack_contents)) / len(gold)


def distractor_count(pack_contents: list[str], gold: set[str]) -> int:
    return len(pack_contents) - len(gold & set(pack_contents))


def routing_hit(selected_experts: list[str], target_expert: str) -> bool:
    return target_expert in selected_experts
