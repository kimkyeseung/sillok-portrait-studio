"""
Prompt builder — spec section "프롬프트 빌더".

Inputs are the figure's real Supabase data (era/role come only from tags — persons has
no era/role/gender/tier columns, see plan doc section 1-2) plus two local-only, always
human-editable overrides: gender and social class, since those fields don't exist in
Supabase either and we deliberately do not add them there.

IMPORTANT (see app/engines/mflux_engine.py docstring): the Z-Image Turbo engine never
actually applies `negative_prompt` (CFG is disabled for this distilled model). We still
build and store one for metadata/portability, but the constraints that matter
(no text/watermark/modern props, composition) are duplicated into the POSITIVE prompt
so they have an actual effect with the default engine.
"""

from dataclasses import dataclass, field

STYLE_PRESETS = {
    "joseon_portrait": (
        "traditional Korean joseon-era court portrait painting style, "
        "mineral pigment on silk, flat elegant color, fine linework, "
        "restrained minimal background, formal frontal half-body composition"
    ),
    "editorial": (
        "modern editorial illustration style, flat clean colors, "
        "simple uncluttered background, contemporary minimalist portrait illustration"
    ),
}
DEFAULT_STYLE_PRESET = "joseon_portrait"

# Composition + "no modern props / no text" constraints folded into the POSITIVE prompt,
# because the default engine (Z-Image Turbo) does not apply negative_prompt at all.
COMMON_POSITIVE_SUFFIX = (
    "single person, half-body portrait, facing forward or three-quarter angle, "
    "no text, no watermark, no signature, no logo, no modern clothing, no modern objects, "
    "no electronics, no contemporary background elements"
)

# Kept for metadata/portrait_generations and for any future engine that does honor it.
COMMON_NEGATIVE_PROMPT = (
    "text, watermark, signature, logo, caption, modern clothing, modern objects, "
    "electronics, cars, contemporary background, multiple people, extra limbs, deformed"
)

# Era windows, keyed by death_year (guaranteed non-null for eligible figures — see
# app/filters.py). Boundaries follow standard Korean historiography periodization;
# these do NOT exist as a `persons` column or as this granularity in the ERA tag
# (live tag only has 고대/삼국시대/고려/통일신라/조선/근현대 — see plan doc section 1),
# so we compute the finer buckets the spec asks for ourselves.
_ERA_WINDOWS = [
    (668, "삼국", "Three Kingdoms of Korea period (Goguryeo/Baekje/Silla), ancient Korean royal or noble attire"),
    (935, "통일신라", "Unified Silla period Korean attire"),
    (1392, "고려", "Goryeo dynasty Korean attire, Goryeo-era hanbok with wide sleeves"),
    (1600, "조선 전기", "early Joseon dynasty Korean attire, early hanbok style"),
    (1897, "조선 후기", "late Joseon dynasty Korean attire, late hanbok style"),
    (1910, "대한제국", "Korean Empire (Daehan Jeguk) era attire, late Joseon court dress with some Western military influence"),
    (1945, "일제강점기", "Japanese colonial period in Korea, early 20th century Korean attire"),
]
_MODERN_ERA = ("근현대", "modern/contemporary Korean attire, 20th-21st century")


def resolve_era(death_year: int) -> tuple[str, str]:
    """Returns (era_label, era_description) from death_year."""
    for cutoff, label, desc in _ERA_WINDOWS:
        if death_year <= cutoff:
            return label, desc
    return _MODERN_ERA


# FIELD tag (live values, see plan doc section 1) -> (role_label, role_description template).
# {gender} is substituted with "man"/"woman" based on the gender override.
_ROLE_BY_FIELD_TAG = {
    "왕/군주": ("왕·왕비", "a Korean {gender} monarch wearing royal robes and a royal crown/headdress"),
    "장군/무신": ("무신", "a Korean military official ({gender}) wearing armor, holding or wearing a sword"),
    "학자/문인": ("학자", "a Korean scholar-official ({gender}) wearing formal scholar's robes and a horsehair hat (gat)"),
    "독립운동가": ("독립운동가", "a Korean independence activist ({gender}) in period-appropriate formal attire, determined expression"),
    "예술가": ("예술가", "a Korean artist ({gender}) in period-appropriate attire"),
    "종교인": ("종교인", "a Korean religious figure ({gender}), Buddhist monk robes if pre-modern era, otherwise modest formal attire"),
    "정치인": ("정치인", "a Korean government official ({gender}) in formal court or official attire"),
    "기업인": ("기업인", "a Korean businessperson ({gender}) in formal attire appropriate to their era"),
}
_DEFAULT_ROLE = ("인물", "a Korean historical figure ({gender}) in period-appropriate formal attire")

# Spec's "여성(궁중/양반/평민)" sub-presets, used when gender=female and the figure has no
# royal/scholar/military role tag that already implies status (i.e. the default role).
_WOMEN_SOCIAL_CLASS = {
    "palace": "Korean court lady (gungnyeo) attire, elaborate formal court dress",
    "noble": "Korean noblewoman (yangban) attire, fine hanbok",
    "commoner": "Korean commoner woman attire, simple hanbok",
}
DEFAULT_WOMEN_SOCIAL_CLASS = "noble"


@dataclass
class PromptInputs:
    name_en: str
    death_year: int
    field_tags: list[str] = field(default_factory=list)
    gender: str = "unknown"  # "male" | "female" | "unknown" — local override, never from Supabase
    social_class: str | None = None  # only meaningful when gender == "female" and role is default
    style_preset: str = DEFAULT_STYLE_PRESET


@dataclass
class BuiltPrompt:
    prompt: str
    negative_prompt: str
    era_label: str
    role_label: str
    style_preset: str


def build_prompt(inputs: PromptInputs) -> BuiltPrompt:
    era_label, era_desc = resolve_era(inputs.death_year)
    gender_word = {"male": "man", "female": "woman", "unknown": "person"}[inputs.gender]

    role_label, role_template = _DEFAULT_ROLE
    for tag in inputs.field_tags:
        if tag in _ROLE_BY_FIELD_TAG:
            role_label, role_template = _ROLE_BY_FIELD_TAG[tag]
            break

    role_desc = role_template.format(gender=gender_word)

    # Default-role women get the 궁중/양반/평민 sub-preset instead of the generic "인물" line.
    if inputs.gender == "female" and role_label == _DEFAULT_ROLE[0]:
        social_class = inputs.social_class or DEFAULT_WOMEN_SOCIAL_CLASS
        role_desc = f"a Korean woman, {_WOMEN_SOCIAL_CLASS.get(social_class, _WOMEN_SOCIAL_CLASS[DEFAULT_WOMEN_SOCIAL_CLASS])}"

    style_desc = STYLE_PRESETS.get(inputs.style_preset, STYLE_PRESETS[DEFAULT_STYLE_PRESET])

    prompt = (
        f"{role_desc}, {era_desc}, {style_desc}, {COMMON_POSITIVE_SUFFIX}"
    )

    return BuiltPrompt(
        prompt=prompt,
        negative_prompt=COMMON_NEGATIVE_PROMPT,
        era_label=era_label,
        role_label=role_label,
        style_preset=inputs.style_preset if inputs.style_preset in STYLE_PRESETS else DEFAULT_STYLE_PRESET,
    )
