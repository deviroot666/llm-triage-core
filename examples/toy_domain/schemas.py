from typing import Literal

from triage_core.schemas import BaseExtraction


class Extract(BaseExtraction):
    category: Literal["cheat", "abuse", "bug", "other"] | None = None
    game_id: str | None = None


class Score(BaseExtraction):
    priority: Literal["P1", "P2", "P3", "P4"] | None = None
    evidence_score: Literal[0, 1, 2] | None = None
