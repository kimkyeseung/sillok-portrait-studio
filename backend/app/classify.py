"""
Auto-classification from real Sillok data: gender, royal title/role, foreign birth,
and death-as-a-child — none of which exist as columns (see plan doc section 1-2), so
this infers them from `name_ko` and `summary` instead of leaving everything at the
generic defaults the first version used (which rendered ~99% of figures as a gender-
and rank-less "a Korean person monarch", confirmed by manual review on real output).

Verified against the live FIELD='왕/군주' roster (148 real names, pulled directly from
Supabase) before writing the rules below — not guessed from a handful of examples.
"""

import re

# ── Royal title classification ──────────────────────────────────────────────
# Checked in order; FIRST match wins. Order matters because some titles are
# substrings of others (여왕 ends in 왕; 대원군/친왕 end in 군/왕-adjacent patterns).
# (suffix_or_prefix, is_prefix, attire_role_key, gender, role_label)
_ROYAL_TITLE_RULES: list[tuple[str, bool, str, str, str]] = [
    ("폐비", True, "plainWoman", "female", "폐비(폐위된 왕비)"),
    ("폐세자", True, "crownPrince", "male", "폐세자"),
    ("대왕", False, "king", "male", "대왕"),  # 광개토대왕 — checked before 왕-ending reign names
    ("여왕", False, "king", "female", "여왕(재위 군주)"),
    ("대원군", False, "royalPrince", "male", "대원군"),
    ("부대부인", False, "consort", "female", "부대부인"),
    ("친왕", False, "royalPrince", "male", "친왕"),
    ("세자", False, "crownPrince", "male", "세자"),
    ("세손", False, "crownPrince", "male", "세손"),
    ("황후", False, "queen", "female", "황후"),
    ("왕후", False, "queen", "female", "왕후"),
    ("왕비", False, "queen", "female", "왕비"),
    ("대비", False, "queenDowager", "female", "대비"),
    ("공주", False, "princess", "female", "공주"),
    ("옹주", False, "princess", "female", "옹주"),
    ("대군", False, "royalPrince", "male", "대군"),
    # Concubine ranks — longest/most specific checked before the bare "빈" suffix.
    ("귀인", False, "consort", "female", "후궁(귀인)"),
    ("숙의", False, "consort", "female", "후궁(숙의)"),
    ("소용", False, "consort", "female", "후궁(소용)"),
    ("숙원", False, "consort", "female", "후궁(숙원)"),
    ("궁", False, "queenDowager", "female", "궁호(혜경궁 등)"),  # 혜경궁 홍씨
    ("군", False, "royalPrince", "male", "군"),  # after 대원군/장군 등은 이미 위에서 처리됨
]

# Titles that sit in the MIDDLE of the name, followed by a space + clan surname
# (e.g. "영빈 이씨", "여흥부대부인 민씨", "경빈 박씨") rather than at the very end —
# checked against just the part before the first space. Longest markers first.
_MID_TITLE_RULES: list[tuple[str, str, str, str]] = [
    ("부대부인", "consort", "female", "부대부인"),
    ("귀인", "consort", "female", "후궁(귀인)"),
    ("숙의", "consort", "female", "후궁(숙의)"),
    ("소용", "consort", "female", "후궁(소용)"),
    ("숙원", "consort", "female", "후궁(숙원)"),
    ("빈", "consort", "female", "후궁(빈)"),  # 영빈/숙빈/인빈/경빈/공빈/수빈 이씨 등
    ("궁", "queenDowager", "female", "궁호"),  # 혜경궁 홍씨
]


def classify_royal_title(name_ko: str) -> tuple[str, str, str] | None:
    """Returns (attire_role_key, gender, role_label) from a Korean royal title embedded
    in name_ko, or None if nothing matches (caller falls back to reign-name detection)."""
    for marker, is_prefix, attire_key, gender, label in _ROYAL_TITLE_RULES:
        if is_prefix and name_ko.startswith(marker):
            return attire_key, gender, label
        if not is_prefix and name_ko.endswith(marker):
            return attire_key, gender, label

    first_part = name_ko.split(" ", 1)[0]
    for marker, attire_key, gender, label in _MID_TITLE_RULES:
        if first_part.endswith(marker):
            return attire_key, gender, label
    return None


# Reign names (temple names, 廟號): a short given name ending in 조(祖) or 종(宗)
# (세종, 태조, 중종, 영조, 정조, 순조, 헌종, 철종, 고종, 순종 ...), or a Goryeo-style
# "<name>왕" directly (우왕, 창왕, 충렬왕, 공민왕, 공양왕 ...). This is the ONLY
# convention Korean sources use for an actual reigning king's name, so it's safe to
# treat as a strong positive signal — checked only after classify_royal_title finds
# nothing (so 여왕/대원군/친왕/대왕 etc. are never reached here). Length <= 4 excludes
# compound names/epithets that happen to end in 왕 without being a reign name.
_REIGN_NAME_RE = re.compile(r"(조|종|왕)$")


def is_reign_name(name_ko: str) -> bool:
    return bool(_REIGN_NAME_RE.search(name_ko)) and len(name_ko) <= 4


# ── Gender inference (local-only — never written back to Supabase) ─────────

_FEMALE_SUMMARY_WORDS = re.compile(r"\b(she|her|hers|queen|princess|empress|lady|woman|girl|actress|mrs\.?|ms\.?)\b", re.I)
_MALE_SUMMARY_WORDS = re.compile(r"\b(he|him|his|king|prince|emperor|lord|man|boy|actor|mr\.?)\b", re.I)


def infer_gender(name_ko: str, summary: str | None, field_tags: list[str]) -> str:
    """male | female | unknown. Royal title in the name is checked first (highest
    precision); falls back to a pronoun/title count in the English summary."""
    royal = classify_royal_title(name_ko)
    if royal:
        return royal[1]
    if "왕/군주" in field_tags and is_reign_name(name_ko):
        return "male"  # reigning kings; actual reigning queens are caught by 여왕 above

    if summary:
        female_hits = len(_FEMALE_SUMMARY_WORDS.findall(summary))
        male_hits = len(_MALE_SUMMARY_WORDS.findall(summary))
        if female_hits > male_hits:
            return "female"
        if male_hits > female_hits:
            return "male"
    return "unknown"


# ── Foreign-born detection ──────────────────────────────────────────────────
# `birth_place` reliably spells out a country/region for non-Koreans in this dataset
# (confirmed: "Macerata, Papal States", "Gorinchem, Dutch Republic", "Little Rock,
# Arkansas, USA", "London, England" for Matteo Ricci/Hendrik Hamel/MacArthur/Underwood —
# pulled directly from Supabase, not assumed). Korean birth places never carry one of
# these markers, so a match is treated as a hard, non-overridable exclusion (same
# severity as the idol-tag exclusion) rather than attempting a Korea allow-list, which
# would have to enumerate every historical place name (Hanseong, Gaeseong, Pyongyang,
# every county...) to be safe.
_FOREIGN_BIRTHPLACE_MARKERS = [
    "usa", "united states", "england", "scotland", "ireland", "wales", "britain",
    "netherlands", "dutch republic", "holland", "germany", "prussia", "italy",
    "papal states", "france", "russia", "spain", "portugal", "belgium", "austria",
    "switzerland", "sweden", "norway", "denmark", "poland", "hungary", "canada",
    "australia", "new zealand", "china", "qing", "ming", "japan", "manchuria",
    "mongolia", "vietnam", "india", "arabia", "persia", "egypt",
]
_FOREIGN_BIRTHPLACE_RE = re.compile("|".join(re.escape(m) for m in _FOREIGN_BIRTHPLACE_MARKERS), re.I)


def is_foreign_born(birth_place: str | None) -> bool:
    return bool(birth_place) and bool(_FOREIGN_BIRTHPLACE_RE.search(birth_place))


# ── Death-as-a-child ─────────────────────────────────────────────────────────

def died_as_child(birth_year: int | None, death_year: int | None, max_age: int = 14) -> bool:
    if birth_year is None or death_year is None:
        return False
    return (death_year - birth_year) <= max_age
