"""
Local-only S/A/B tier heuristic (plan doc section 2: no tier column exists in Supabase,
so this never touches it). Used only to seed a default batch-queue order; the UI lets
a person override any figure's tier, stored in local_db.figure_state.tier_override.

Review finding this file originally got wrong: FIELD='왕/군주' alone was treated as S,
which puts every concubine, child prince, and deposed royal in the same S bucket as an
actual reigning king — on the live data that's 143 of 248 eligible figures tagged S,
making the ranking meaningless (and a concubine like 영빈 이씨 outranks 이순신, tagged
'장군/무신' -> A). Now keys off app.classify's royal-title parsing: only an actual
reigning monarch (king/queen regnant) is S; a queen consort who held real political
power (regent/dowager — detectable from the same person also carrying a '정치인' tag,
e.g. 순원왕후) is A alongside generals/independence activists/major scholars; every
other royal-adjacent figure (crown princes who never reigned, princes, princesses,
concubines, deposed royals) is B.
"""

from app import classify

_A_TIER_FIELD_TAGS = {"장군/무신", "독립운동가", "학자/문인"}


def default_tier(person: dict) -> str:
    field_tags = set(person.get("field_tags", []))

    if "왕/군주" in field_tags:
        name_ko = person.get("name_ko", "")
        royal = classify.classify_royal_title(name_ko)
        if royal is None and classify.is_reign_name(name_ko):
            return "S"  # reigning king, no title suffix (temple name only)
        if royal is not None:
            attire_key, _gender, _label = royal
            if attire_key == "king":  # 여왕/대왕 — reigning monarch by title
                return "S"
            if attire_key in ("queen", "queenDowager") and "정치인" in field_tags:
                # Actually held political power (e.g. 순원왕후: two regencies as queen
                # consort, never retitled 대비 in Sillok's own name_ko) — the '정치인'
                # tag is sillok's own signal for this, independent of which exact title
                # the posthumous name happens to carry.
                return "A"
            return "B"  # crown prince, prince, princess, consort, deposed royal, ...
        return "S"  # fell through to classify_royal_title's own king/male default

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
