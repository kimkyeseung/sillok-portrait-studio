"""
Costume vocabulary ported from sillok/scripts/generate-portraits.mjs's `ATTIRE` table
(the OpenAI-based pipeline this app replaces) — that table's hand-researched costume
descriptions are genuinely good and were missing from this app entirely (see plan doc
section 2 review). Not a verbatim port of the whole script: that script hand-curates a
one-off entry per royal-family person (~140 names in ROYAL_FAMILY_OVERRIDES); this app
instead needs a GENERIC classifier (app/classify.py) that picks one of these buckets for
any of the 248 eligible figures from their name_ko/tags, since there's no per-person
curation here.

One bucket sillok's table didn't need (it hand-wrote each king's attire individually):
reigning king. Added `king` below using the same well-documented distinction sillok's
own `crownPrince` entry already draws on (king = five-clawed dragon roundels in red/black
hongnyongpo; crown prince = four-clawed in navy — a real, standard difference in Joseon
court dress, not a guess).
"""

ATTIRE: dict[str, str] = {
    "king": (
        "Joseon king's formal court attire: a crimson hongnyongpo robe with round "
        "FIVE-clawed dragon badges on the chest, back, and shoulders, a jade belt (okdae), "
        "and a black silk ikseongwan cap with two small wings curving upward at the back"
    ),
    "goguryeoKing": (
        "Goguryeo royal attire as depicted in Goguryeo tomb murals: a long robe belted at "
        "the waist with patterned borders, wide trousers, and a tall black silk crown "
        "(baengnagwan) — no Chinese imperial dragon robes"
    ),
    "goguryeoOfficial": (
        "Goguryeo official attire from tomb murals: a long belted jacket with patterned "
        "trim, wide trousers, and a cap decorated with two upright bird feathers (jougwan)"
    ),
    "baekjeKing": (
        "Baekje royal attire: a dark silk robe and a black silk cap adorned with gold "
        "flame-shaped ornaments like those excavated from King Muryeong's tomb"
    ),
    "sillaKing": (
        "Silla royal attire: a gold crown with tree- and antler-shaped uprights and "
        "dangling jade ornaments (like the Geumgwanchong crown), a long silk robe and an "
        "openwork gold belt"
    ),
    "sillaTangCourt": (
        "Unified Silla court attire adopted from Tang China: a round-collared official "
        "robe belted at the waist and a black bokdu (futou) cap"
    ),
    "monk": (
        "the robes of a Korean Buddhist monk: a grey robe with a brown kasaya draped over "
        "one shoulder, shaved head, holding prayer beads"
    ),
    "threeKingdomsArmor": "Three Kingdoms period iron lamellar armor and a riveted iron helmet",
    "goryeoOfficial": (
        "Goryeo civil official attire: a purple round-collared court robe and a black "
        "bokdu hat with long horizontal wings"
    ),
    "goryeoMilitary": (
        "Goryeo military official attire: iron lamellar armor over a belted robe, a "
        "riveted iron helmet, and a sword at the waist"
    ),
    "joseonMilitary": (
        "Joseon military official's armor: a dujeonggap brigandine-style armor coat "
        "studded with visible metal rivets over a cheollik robe, a jeolip felt officer's "
        "hat with a feather or bead ornament, and a sword at the waist"
    ),
    "crownPrince": (
        "Joseon crown prince attire: a deep navy-blue gonryongpo robe with round "
        "FOUR-clawed dragon badges on the chest and shoulders, a jade belt, and an "
        "ikseongwan — a black silk cap whose two small rounded wings stand UPRIGHT at the "
        "back of the cap (not horizontal side wings like an official's samo)"
    ),
    "royalPrince": (
        "Joseon royal prince (gun) court attire: a deep crimson dallyeong robe with a "
        "square embroidered badge showing a white mythical beast (baektaek) — NOT a crane "
        "— a black samo hat with side wings, and a seodae belt"
    ),
    "queen": (
        "Joseon queen's attire: a deep red dangui jacket with gold-leaf phoenix patterns "
        "over a long navy chima skirt, hair in a formal braided court chignon "
        "(eoyeommeori) with a large gold binyeo hairpin and a phoenix ornament"
    ),
    "queenDowager": (
        "Joseon queen dowager's attire: a deep purple dangui jacket with subdued gold-leaf "
        "patterns over a dark chima skirt, hair in a formal court chignon with a jade "
        "binyeo hairpin"
    ),
    "consort": (
        "Joseon royal consort's attire: a green dangui jacket with gold-leaf floral "
        "patterns over a crimson chima skirt, hair in a neat chignon held with a long "
        "silver binyeo hairpin"
    ),
    "princess": (
        "Joseon princess's attire: a yellow-green dangui jacket with gold-leaf floral "
        "patterns over a red chima skirt, hair in a chignon with a jade binyeo hairpin"
    ),
    "girl": (
        "a Joseon royal girl's hanbok: a yellow jeogori jacket and a red chima skirt, hair "
        "in a single long braid tied with a red daenggi ribbon"
    ),
    "boy": (
        "a Joseon royal boy's hanbok: a bright blue durumagi coat over a jeogori and a "
        "small black bokgeon cap"
    ),
    "plainWoman": (
        "plain undyed white hanbok with no ornaments, hair in a simple low chignon with a "
        "wooden hairpin — the dress of a deposed royal woman living as a commoner"
    ),
    "lateNoble": (
        "late Joseon nobleman's attire: a light-colored dopo robe with a sash and a black "
        "horsehair gat hat"
    ),
    "lateNoblewoman": (
        "late Joseon noblewoman's attire: a pale jade-green jeogori and a deep blue chima, "
        "hair in a low chignon with a jade binyeo hairpin"
    ),
    "scholarCommoner": (
        "a modest off-white hanbok with a simple dopo robe and a black horsehair gat hat, "
        "no official insignia"
    ),
    "modernFormal": "a modest early 20th-century Korean formal hanbok, no modern accessories",
}


# Era label (from prompt_builder.resolve_era) -> attire key for roles that vary by era
# rather than by royal title (king/general/scholar/commoner, not royalty-specific roles).
_ERA_KING_ATTIRE = {
    "삼국": "threeKingdomsArmor",  # overridden to goguryeo/baekje/silla-specific below when known
    "통일신라": "sillaTangCourt",
    "고려": "goryeoOfficial",
    "조선 전기": "king",
    "조선 후기": "king",
    "대한제국": "king",
    "일제강점기": "modernFormal",
    "근현대": "modernFormal",
}

_ERA_GENERAL_ATTIRE = {
    "삼국": "threeKingdomsArmor",
    "통일신라": "threeKingdomsArmor",
    "고려": "goryeoMilitary",
    "조선 전기": "joseonMilitary",
    "조선 후기": "joseonMilitary",
    "대한제국": "joseonMilitary",
    "일제강점기": "modernFormal",
    "근현대": "modernFormal",
}

_ERA_SCHOLAR_ATTIRE = {
    "삼국": "goguryeoOfficial",
    "통일신라": "sillaTangCourt",
    "고려": "goryeoOfficial",
    "조선 전기": "lateNoble",
    "조선 후기": "lateNoble",
    "대한제국": "lateNoble",
    "일제강점기": "scholarCommoner",
    "근현대": "modernFormal",
}

_ERA_WOMAN_COMMONER_ATTIRE = {
    "삼국": "sillaTangCourt",
    "통일신라": "sillaTangCourt",
    "고려": "lateNoblewoman",
    "조선 전기": "lateNoblewoman",
    "조선 후기": "lateNoblewoman",
    "대한제국": "lateNoblewoman",
    "일제강점기": "modernFormal",
    "근현대": "modernFormal",
}


def attire_for(role_key: str, era_label: str) -> str:
    """role_key is one of the ATTIRE dict keys directly (royalty-specific: king/queen/
    queenDowager/consort/princess/crownPrince/royalPrince/boy/girl/monk/plainWoman), OR
    one of "general"/"scholar"/"commoner_woman" to look up an era-appropriate bucket."""
    table = {"general": _ERA_GENERAL_ATTIRE, "scholar": _ERA_SCHOLAR_ATTIRE, "commoner_woman": _ERA_WOMAN_COMMONER_ATTIRE}.get(role_key)
    if table is not None:
        key = table.get(era_label, "lateNoble" if role_key == "scholar" else "threeKingdomsArmor")
        return ATTIRE[key]
    if role_key == "king" and era_label in ("삼국", "통일신라", "고려"):
        key = _ERA_KING_ATTIRE.get(era_label, "king")
        return ATTIRE[key]
    return ATTIRE.get(role_key, ATTIRE["lateNoble"])
