"""
Local-only S/A/B tier heuristic (plan doc section 2: no tier column exists in Supabase,
so this never touches it). Used only to seed a default batch-queue order; the UI lets
a person override any figure's tier, stored in local_db.figure_state.tier_override.
"""

_S_TIER_FIELD_TAGS = {"왕/군주"}
_A_TIER_FIELD_TAGS = {"장군/무신", "독립운동가", "학자/문인"}


def default_tier(person: dict) -> str:
    field_tags = set(person.get("field_tags", []))
    if field_tags & _S_TIER_FIELD_TAGS:
        return "S"
    if field_tags & _A_TIER_FIELD_TAGS:
        return "A"
    # tie-break remainder by follow_count — not a stated spec rule, just a reasonable
    # default ordering for everything else (연예인/아이돌 never reaches here, already
    # hard-excluded by app/filters.py before tiering is relevant).
    return "B"


_TIER_RANK = {"S": 0, "A": 1, "B": 2}


def priority_rank(tier: str, follow_count: int) -> int:
    """Lower sorts first. Combines tier bucket with a follow_count tiebreak so the
    batch queue has a stable, sensible default order (S all first, then A, then B)."""
    return _TIER_RANK.get(tier, 2) * 1_000_000 - int(follow_count or 0)
