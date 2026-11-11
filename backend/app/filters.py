"""
Generation-target filter (spec: "생성 대상 필터"). Hard rules only — a person failing
any of these can never be added to the queue, manually or otherwise. The API layer
(app/api.py) must call `is_eligible` before accepting any "add to queue" request, not
just use this to annotate the list view.
"""

from dataclasses import dataclass

from app.supabase_client import IDOL_FIELD_TAG


@dataclass
class EligibilityResult:
    eligible: bool
    reasons: list[str]  # human-readable exclusion reasons; empty if eligible


def check_person_eligibility(person: dict) -> EligibilityResult:
    reasons = []

    if person.get("is_alive"):
        reasons.append("생존 인물 (is_alive = true)")

    if person.get("death_year") is None:
        # Spec: "사망 연도 없음(=생존 가능성)" — even if is_alive happens to be false/unset,
        # an unresearched record with no death_year is not eligible.
        reasons.append("사망 연도 없음 (미조사 또는 생존 가능성)")

    if IDOL_FIELD_TAG in person.get("field_tags", []):
        reasons.append(f"현대 대중문화 인물 (FIELD 태그: {IDOL_FIELD_TAG})")

    if not person.get("is_published"):
        reasons.append("비공개 인물 (is_published = false)")

    return EligibilityResult(eligible=len(reasons) == 0, reasons=reasons)


def filter_eligible(persons: list[dict]) -> tuple[list[dict], list[dict]]:
    """Returns (eligible, excluded). Excluded items carry `_exclusion_reasons`.

    Note: GROUP nodes are never in this list at all (they live in Supabase's `nodes`
    table, not `persons`) — there is nothing to filter out here for that spec requirement,
    it's structurally impossible for one to appear."""
    eligible, excluded = [], []
    for p in persons:
        result = check_person_eligibility(p)
        if result.eligible:
            eligible.append(p)
        else:
            excluded.append({**p, "_exclusion_reasons": result.reasons})
    return eligible, excluded
