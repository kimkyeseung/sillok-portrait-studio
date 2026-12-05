"""
Prompt builder — spec section "프롬프트 빌더".

Inputs are the figure's real Supabase data (era/role come only from tags and from
name_ko itself — persons has no era/role/gender/tier columns, see plan doc section
1-2) plus one local-only, always human-editable override: gender (see app/classify.py
for why this is inferred automatically now rather than left at a blanket "unknown" —
the first version rendered ~99% of figures as a genderless "a Korean person monarch",
confirmed on real output during manual review).

IMPORTANT (see app/engines/mflux_engine.py docstring): the Z-Image Turbo engine never
actually applies `negative_prompt` (CFG is disabled for this distilled model). We still
build and store one for metadata/portability, but the constraints that matter
(no text/watermark/modern props, composition) are duplicated into the POSITIVE prompt
so they have an actual effect with the default engine.
"""

from dataclasses import dataclass, field

from app import classify
from app.attire import ATTIRE, attire_for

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
# label — used as-is whenever the person carries that tag. Deliberately excludes
# '조선' and '근현대': both need the spec's finer post-Joseon split (조선 전기/후기/
# 대한제국/일제강점기/근현대), and the live DB has no tag at that granularity — every
# colonial-era or modern figure is just tagged '근현대' (see plan doc section 1), so
# treating '근현대' as directly-usable would make the finer windows below dead code for
# almost every person who needs them, and would also tell the model "modern attire" in
# the same prompt that bans "modern clothing" elsewhere (self-contradictory for a 1920s
# independence activist, caught when 유관순 rendered with this bug). Pre-Joseon tags
# don't have this problem — there's no finer split requested for them, and using them
# directly over a death-year guess correctly handles dynastic-transition figures (e.g.
# a late-Goryeo general who died a few years into Joseon, tagged BOTH '고려' and '조선'
# — see 최무선 in the plan doc).
_PRE_JOSEON_ERA_LABELS = {"고대", "삼국시대", "통일신라", "고려"}

# 조선 전기/후기 boundary: the Imjin War (1592-1598) is the conventional dividing line
# in Korean historiography, not a round number — moved from an earlier 1600 cutoff after
# review caught it misclassifying 이순신 (이순신, died 1598 fighting in that war) as
# "조선 전기" when every standard periodization puts him at the 전기/후기 turning point.
_POST_GORYEO_WINDOWS = [
    (1592, "조선 전기"),
    (1897, "조선 후기"),
    (1910, "대한제국"),
    (1945, "일제강점기"),
]
_MODERN_ERA_LABEL = "근현대"


def resolve_era(death_year: int, era_tags: list[str] | None = None) -> str:
    """Returns the era_label. Pre-Joseon ERA tags (고대/삼국시대/통일신라/고려) are used
    directly; anyone else (조선-tagged, 근현대-tagged, or untagged) gets the finer
    death_year-based window, since '근현대' alone doesn't say which of the three
    post-Joseon buckets actually applies."""
    for tag in era_tags or []:
        if tag in _PRE_JOSEON_ERA_LABELS:
            return tag
    for cutoff, label in _POST_GORYEO_WINDOWS:
        if death_year <= cutoff:
            return label
    return _MODERN_ERA_LABEL


# FIELD tag (live values, see plan doc section 1) -> attire_for() role_key, ordered by
# priority for people who carry more than one (a person who carries several picks by
# this fixed order, not by whatever order Supabase's join happened to return them in —
# iterating the person's own tag-list order previously made a famous general, 최무선,
# tags ['학자/문인', '장군/무신'], render as a generic scholar).
_ROLE_PRIORITY = ["왕/군주", "장군/무신", "독립운동가", "학자/문인", "예술가", "종교인", "정치인", "기업인"]
_NON_ROYAL_ROLE_KEY = {
    "장군/무신": "general",
    "학자/문인": "scholar",
    "독립운동가": "scholar",  # closest available bucket; phrasing below makes the role explicit
    "예술가": "scholar",
    "종교인": "monk",
    "정치인": "scholar",
    "기업인": "scholar",
}
_NON_ROYAL_ROLE_LABEL = {
    "장군/무신": "무신",
    "학자/문인": "학자",
    "독립운동가": "독립운동가",
    "예술가": "예술가",
    "종교인": "종교인",
    "정치인": "정치인",
    "기업인": "기업인",
}
_NON_ROYAL_ROLE_PHRASE = {
    "장군/무신": "Korean military official",
    "학자/문인": "Korean scholar-official",
    "독립운동가": "Korean independence activist",
    "예술가": "Korean artist",
    "종교인": "Korean religious figure",
    "정치인": "Korean government official",
    "기업인": "Korean businessperson",
}
_NON_ROYAL_ROLE_MOOD = {
    "독립운동가": "determined expression",
}


@dataclass
class PromptInputs:
    name_ko: str
    name_en: str
    birth_year: int | None
    death_year: int
    field_tags: list[str] = field(default_factory=list)
    era_tags: list[str] = field(default_factory=list)
    gender: str = "unknown"  # "male" | "female" | "unknown" — local override, never from Supabase
    style_preset: str = DEFAULT_STYLE_PRESET


@dataclass
class BuiltPrompt:
    prompt: str
    negative_prompt: str
    era_label: str
    role_label: str
    style_preset: str


def _resolve_role(inputs: PromptInputs, gender: str) -> tuple[str, str, str]:
    """Returns (role_label, attire_key_or_text, phrase). `attire_key_or_text` is either
    a key into app.attire.ATTIRE or already-resolved attire text."""
    tags = set(inputs.field_tags)

    if "왕/군주" in tags:
        royal = classify.classify_royal_title(inputs.name_ko)
        if royal:
            attire_key, _inferred_gender, role_label = royal
            return role_label, attire_key, None
        if classify.is_reign_name(inputs.name_ko):
            return "왕", "king", None
        # FIELD=왕/군주 with neither a recognizable title nor a reign name (e.g. 주몽,
        # a legendary founder referred to only by given name) — everyone else in this
        # tag bucket is some kind of monarch, so defaulting to king/male here is far
        # more likely correct than falling through to the generic "인물" bucket.
        return "왕(추정)", "king", None

    for tag in _ROLE_PRIORITY[1:]:
        if tag in tags:
            phrase = _NON_ROYAL_ROLE_PHRASE[tag]
            mood = _NON_ROYAL_ROLE_MOOD.get(tag)
            return _NON_ROYAL_ROLE_LABEL[tag], _NON_ROYAL_ROLE_KEY[tag], (f"{phrase}, {mood}" if mood else phrase)

    return "인물", None, "a Korean historical figure"


_ROYAL_SUBJECT_PHRASE = {
    "king": "Korean king, a reigning monarch",
    "queen": "Korean queen consort",
    "queenDowager": "Korean queen dowager",
    "consort": "Korean royal concubine",
    "crownPrince": "Korean crown prince",
    "royalPrince": "Korean royal prince",
    "princess": "Korean princess",
}


@dataclass
class SubjectDescription:
    text: str  # "a man, Korean king..., the late Joseon dynasty, wearing ..." — no style, no suffix
    era_label: str
    role_label: str
    # The parts, for callers that need a shorter description (meme mode: the full attire
    # text is ~60 words and, placed up front, turns every meme into a formal portrait).
    subject_phrase: str = ""
    era_phrase: str = ""
    attire_text: str = ""


def describe_subject(inputs: PromptInputs) -> SubjectDescription:
    """Who the figure is and what they wear, without any style/composition text.
    Shared by build_prompt (portraits) and app/memes.py (meme mode puts the same
    historically-dressed figure into an arbitrary comedic scene)."""
    era_label = resolve_era(inputs.death_year, inputs.era_tags)
    gender = inputs.gender
    gender_word = {"male": "man", "female": "woman", "unknown": "person"}[gender]

    role_label, attire_key, phrase = _resolve_role(inputs, gender)

    is_child = classify.died_as_child(inputs.birth_year, inputs.death_year)
    if is_child and attire_key in _ROYAL_SUBJECT_PHRASE:
        child_word = "boy" if gender != "female" else "girl"
        subject_phrase = (
            f"a Korean {child_word}, depicted as a young child who died at age "
            f"{inputs.death_year - inputs.birth_year}"
        )
        attire_key = "boy" if gender != "female" else "girl"
    elif attire_key in _ROYAL_SUBJECT_PHRASE:
        subject_phrase = f"a {gender_word}, {_ROYAL_SUBJECT_PHRASE[attire_key]}"
    elif phrase is not None:
        subject_phrase = f"a {gender_word}, {phrase}"
    else:
        subject_phrase = f"a Korean {gender_word}"

    if attire_key and attire_key in ATTIRE:
        attire_text = ATTIRE[attire_key]
    elif attire_key:
        attire_text = attire_for(attire_key, era_label)
    else:
        attire_text = attire_for("scholar" if gender != "female" else "commoner_woman", era_label)

    era_phrase = {
        "고대": "ancient Korea (pre-Three Kingdoms)",
        "삼국시대": "the Three Kingdoms of Korea period",
        "통일신라": "the Unified Silla period",
        "고려": "the Goryeo dynasty",
        "조선 전기": "the early Joseon dynasty",
        "조선 후기": "the late Joseon dynasty",
        "대한제국": "the Korean Empire era",
        "일제강점기": "the Japanese colonial period in Korea",
        "근현대": "modern/contemporary Korea",
    }.get(era_label, "the Joseon dynasty")

    return SubjectDescription(
        text=f"{subject_phrase}, {era_phrase}, wearing {attire_text}",
        era_label=era_label,
        role_label=role_label,
        subject_phrase=subject_phrase,
        era_phrase=era_phrase,
        attire_text=attire_text,
    )


def build_prompt(inputs: PromptInputs) -> BuiltPrompt:
    subject = describe_subject(inputs)
    era_label, role_label = subject.era_label, subject.role_label

    style_desc = STYLE_PRESETS.get(inputs.style_preset, STYLE_PRESETS[DEFAULT_STYLE_PRESET])

    prompt = f"{subject.text}, {style_desc}, {COMMON_POSITIVE_SUFFIX}"

    return BuiltPrompt(
        prompt=prompt,
        negative_prompt=COMMON_NEGATIVE_PROMPT,
        era_label=era_label,
        role_label=role_label,
        style_preset=inputs.style_preset if inputs.style_preset in STYLE_PRESETS else DEFAULT_STYLE_PRESET,
    )
