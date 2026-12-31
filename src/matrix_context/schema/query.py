"""Recall query model."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RecallQuery:
    text: str
    scopes: list[str] = field(default_factory=lambda: ["/"])
    experts: list[str] | None = None      # None = let the router decide
    top_experts: int = 3
    top_k: int = 8
    max_tokens: int = 600
