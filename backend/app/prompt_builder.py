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

# Non-Joseon ERA tags (live values, see plan doc section 1) map directly to a fixed
# description — used as-is whenever the person carries that tag. Deliberately excludes
# '조선' and '근현대': both need the spec's finer post-Joseon split (조선 전기/후기/
# 대한제국/일제강점기/근현대), and the live DB has no tag at that granularity — every
# colonial-era or modern figure is just tagged '근현대' (see plan doc section 1), so
# treating '근현대' as directly-usable would make the finer windows below dead code for
# almost every person who needs them, and would also tell the model "modern attire"
# in the same prompt that bans "modern clothing" elsewhere (self-contradictory for a
# 1920s independence activist, caught when 유관순 rendered with this bug). Pre-Joseon
# tags don't have this problem — there's no finer split requested for them, and using
# them directly over a death-year guess correctly handles dynastic-transition figures
# (e.g. a late-Goryeo general who died a few years into Joseon, tagged BOTH '고려' and
# '조선' — see 최무선 in the plan doc).
_ERA_TAG_DESC = {
    "고대": "ancient Korea (pre-Three Kingdoms), early Korean attire",
    "삼국시대": "Three Kingdoms of Korea period (Goguryeo/Baekje/Silla), ancient Korean royal or noble attire",
    "통일신라": "Unified Silla period Korean attire",
    "고려": "Goryeo dynasty Korean attire, Goryeo-era hanbok with wide sleeves",
}
_POST_GORYEO_WINDOWS = [
    (1600, "조선 전기", "early Joseon dynasty Korean attire, early hanbok style"),
    (1897, "조선 후기", "late Joseon dynasty Korean attire, late hanbok style"),
    (1910, "대한제국", "Korean Empire (Daehan Jeguk) era attire, late Joseon court dress with some Western military influence"),
    (1945, "일제강점기", "Japanese colonial period in Korea, early 20th century Korean attire"),
]
_MODERN_FALLBACK = ("근현대", "contemporary Korean attire appropriate to their profession and era, 20th-21st century")


def resolve_era(death_year: int, era_tags: list[str] | None = None) -> tuple[str, str]:
    """Returns (era_label, era_description). Pre-Joseon ERA tags (고대/삼국시대/통일신라/고려)
    are used directly; anyone else (조선-tagged, 근현대-tagged, or untagged) gets the
    finer death_year-based window, since '근현대' alone doesn't say which of the three
    post-Joseon buckets actually applies."""
    for tag in era_tags or []:
        if tag in _ERA_TAG_DESC:
            return tag, _ERA_TAG_DESC[tag]

    for cutoff, label, desc in _POST_GORYEO_WINDOWS:
        if death_year <= cutoff:
            return label, desc
    return _MODERN_FALLBACK


# FIELD tag (live values, see plan doc section 1) -> (role_label, role_description template).
# {gender} is substituted with "man"/"woman" based on the gender override. ORDER MATTERS:
# a person can carry several FIELD tags (e.g. a general who was also a scholar), and we
# pick by this fixed priority rather than by whatever order Supabase's join happened to
# return them in — iterating the person's own tag-list order previously made a famous
# general (최무선, tags ['학자/문인', '장군/무신']) render as a generic scholar.
_ROLE_PRIORITY = [
    "왕/군주", "장군/무신", "독립운동가", "학자/문인",
    "예술가", "종교인", "정치인", "기업인",
]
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
    era_tags: list[str] = field(default_factory=list)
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
    era_label, era_desc = resolve_era(inputs.death_year, inputs.era_tags)
    gender_word = {"male": "man", "female": "woman", "unknown": "person"}[inputs.gender]

    person_field_tags = set(inputs.field_tags)
    role_label, role_template = _DEFAULT_ROLE
    for tag in _ROLE_PRIORITY:
        if tag in person_field_tags:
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
