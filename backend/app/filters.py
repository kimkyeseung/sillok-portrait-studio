"""
Generation-target filter (spec: "생성 대상 필터"). Hard rules only — a person failing
any of these can never be added to the queue, manually or otherwise. The API layer
(app/api_figures.py) must call `check_person_eligibility`/`filter_eligible` before
accepting any "add to queue" request, not just use this to annotate the list view.
"""

from dataclasses import dataclass

from app.classify import is_foreign_born
from app.supabase_client import IDOL_FIELD_TAG

MODERN_ERA_TAG = "근현대"


@dataclass
class EligibilityResult:
    eligible: bool
    reasons: list[str]  # human-readable exclusion reasons; empty if eligible


def check_person_eligibility(person: dict) -> EligibilityResult:
    reasons = []
    era_tags = person.get("era_tags", [])
    is_ancient = any(t in ("고대", "삼국시대", "통일신라", "고려") for t in era_tags)

    if person.get("is_alive"):
        reasons.append("생존 인물 (is_alive = true)")

    if person.get("death_year") is None and not is_ancient:
        # Spec: "사망 연도 없음(=생존 가능성)" — even if is_alive happens to be false/unset,
        # an unresearched record with no death_year is not eligible. EXCEPT for figures
        # tagged pre-Joseon (고대/삼국시대/통일신라/고려): an attested death_year rarely
        # survives for them (을지문덕, legendary Goguryeo general, has neither birth_year
        # nor death_year in Sillok — confirmed via direct query — yet is unambiguously not
        # a living person). The "might still be alive" concern this rule exists for simply
        # doesn't apply once the curators have already placed someone in antiquity.
        reasons.append("사망 연도 없음 (미조사 또는 생존 가능성)")

    if IDOL_FIELD_TAG in person.get("field_tags", []):
        reasons.append(f"현대 대중문화 인물 (FIELD 태그: {IDOL_FIELD_TAG})")

    if MODERN_ERA_TAG in era_tags:
        # Review finding: 40 modern/contemporary figures (김대중, 박정희, 이건희, 이토
        # 히로부미, 맥아더, 마오쩌둥 ...) were reachable as generation targets. Real
        # photographs exist for essentially everyone in this bucket, so an AI portrait
        # risks misrepresentation and, for the more recently deceased, living relatives'
        # concerns — neither of which applies to a pre-photography historical figure.
        reasons.append(f"근현대 인물 (ERA 태그: {MODERN_ERA_TAG}) — 실제 사진이 존재할 가능성이 높아 생성 대상에서 제외")

    if is_foreign_born(person.get("birth_place")):
        # Review finding: Matteo Ricci (Italian Jesuit) and Hendrik Hamel (Dutch sailor)
        # were being rendered as "a Korean scholar-official" / "Korean ... hanbok" —
        # neither ever had a Korean ethnicity, confirmed from their own birth_place.
        reasons.append(f"외국 출신 인물 (출생지: {person.get('birth_place')})")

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
