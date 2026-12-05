"""
짤 모드 (meme mode) — reaction images / 짤방 for Threads posts.

Entirely LOCAL: memes are written to ./output/_memes/ and the local SQLite `memes`
table only. Nothing here ever touches Supabase — there is no publish path.

Two halves:
  1. build_meme_prompt(): wraps a free-form scene description (Korean or English —
     Z-Image Turbo's text encoder handles both) in a meme-style preset, optionally
     starring a Sillok historical figure dressed per app/prompt_builder.describe_subject.
  2. render_captions(): overlays the caption text with Pillow AFTER generation.
     Captions are never asked of the diffusion model itself — Z-Image renders Latin
     text passably but Korean glyphs come out garbled, and a caption you can retype
     without re-running a 2-minute generation is the whole point of a meme tool.
     So the prompt explicitly asks for NO text in the image.
"""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# Prompt order matters: Z-Image weights the first tokens most, so every meme prompt
# leads with the GENRE ("a hilarious meme..."), then the scene, then the expression,
# and only then a SHORT description of the figure. The first version put the figure's
# full ~60-word court-attire description first and every result came out looking like
# the formal profile portrait (confirmed on a real 세종대왕 render).
MEME_STYLE_PRESETS: dict[str, dict[str, str]] = {
    "reaction_photo": {
        "label": "리액션 사진",
        "lead": "a hilarious viral reaction meme photo",
        "prompt": (
            "candid smartphone snapshot caught at the worst possible moment, harsh on-camera flash, "
            "slight motion blur, awkward off-center framing, everyday real-life setting"
        ),
    },
    "webtoon": {
        "label": "개그 웹툰 컷",
        "lead": "a single panel from a Korean gag webtoon",
        "prompt": (
            "super-deformed comedic exaggeration, giant sweat drops, shock lines, speed lines, "
            "eyes popping out, jaw dropping to the floor, bold clean outlines, flat bright cel shading"
        ),
    },
    "joseon_parody": {
        "label": "조선 풍속화 패러디",
        "lead": "a satirical Joseon-era genre painting parody, in the playful style of Kim Hong-do's folk scenes",
        "prompt": (
            "loose expressive ink brushwork with light watercolor washes on hanji paper, a lively comic "
            "everyday scene with bystanders reacting, absurd anachronistic modern objects drawn in "
            "traditional brushwork, dynamic full-body figures in motion, deadpan humor"
        ),
    },
    "cinematic_drama": {
        "label": "과몰입 영화 스틸",
        "lead": "an absurdly over-dramatic Hollywood blockbuster movie still about something completely trivial",
        "prompt": (
            "epic slow-motion moment, intense heroic rim lighting, lens flare, flying debris, "
            "wind blowing hair and clothes dramatically, shallow depth of field, film grain"
        ),
    },
    "stock_photo": {
        "label": "어색한 스톡 사진",
        "lead": "a cheesy awkward corporate stock photo",
        "prompt": (
            "overly enthusiastic forced smiles and thumbs up, bright flat studio lighting, plain white "
            "office background, unnaturally staged pose, uncanny cringe energy"
        ),
    },
    "cctv": {
        "label": "CCTV 포착",
        "lead": "grainy black-and-white security camera footage catching someone in an embarrassing act",
        "prompt": (
            "high-angle ceiling camera view, fisheye distortion, low resolution, washed-out night "
            "lighting, caught red-handed energy"
        ),
    },
    "crude_doodle": {
        "label": "대충 그린 낙서",
        "lead": "a deliberately terrible MS Paint doodle meme",
        "prompt": (
            "wobbly uneven mouse-drawn lines, flat bucket-fill colors, wrong proportions, "
            "plain white background, childlike low-effort drawing"
        ),
    },
    "cute_chibi": {
        "label": "귀여운 이모티콘",
        "lead": "a cute chibi emoticon sticker",
        "prompt": (
            "big head tiny body, comically exaggerated emotion, round sparkling eyes, blush marks, "
            "pastel colors, thick white sticker outline, simple background"
        ),
    },
}
DEFAULT_MEME_STYLE = "reaction_photo"

# 리액션 — the single most effective humor lever: a strongly specified facial
# expression / body language, placed right after the scene.
REACTIONS: dict[str, dict[str, str]] = {
    "none": {"label": "(자동)", "prompt": "comically exaggerated facial expression and body language"},
    "mental_breakdown": {"label": "멘붕", "prompt": "total mental breakdown, eyes wide, jaw dropped, hands on head, frozen in shock"},
    "dead_inside": {"label": "현타", "prompt": "dead-eyed thousand-yard stare, soul visibly leaving the body, completely drained"},
    "furious": {"label": "킹받음", "prompt": "barely contained rage, twitching eye, clenched teeth, forced polite smile"},
    "smug": {"label": "의기양양", "prompt": "insufferably smug grin, chin up, half-closed eyes, arms crossed, peak confidence"},
    "panic": {"label": "당황", "prompt": "panicked, sweating buckets, nervous wide-eyed grimace, frantically pretending everything is fine"},
    "enlightened": {"label": "해탈", "prompt": "serene enlightened calm smile amid total chaos, glowing peaceful aura, has given up"},
    "sobbing": {"label": "오열", "prompt": "dramatic ugly crying, waterfall tears, trembling lip, over-the-top grief"},
    "suspicious": {"label": "의심", "prompt": "deeply suspicious side-eye, squinting, leaning back, judging silently"},
}
DEFAULT_REACTION = "none"

# Folded into the POSITIVE prompt (Z-Image Turbo ignores negative_prompt — see
# app/engines/mflux_engine.py). Captions are added afterwards by render_captions().
MEME_POSITIVE_SUFFIX = (
    "funny, absurd humor, comedic timing, dynamic candid composition, NOT a formal portrait, NOT posed, "
    "subject in the middle with some empty space at the top and bottom, "
    "no text, no letters, no captions, no speech bubbles, no watermark, no logo"
)
MEME_NEGATIVE_PROMPT = (
    "formal portrait, frontal posed portrait, solemn, text, letters, caption, speech bubble, "
    "watermark, logo, signature, blurry, deformed"
)

# All dimensions are multiples of 16 and at most ~1.05 MP, i.e. no heavier than the
# 1024x1024 portrait that's known to run cleanly on the 18GB M3 Pro (see config.py).
ASPECT_PRESETS: dict[str, dict] = {
    "square": {"label": "1:1 정사각", "size": (1024, 1024)},
    "portrait": {"label": "4:5 세로 (스레드 피드)", "size": (912, 1136)},
    "story": {"label": "9:16 세로 (스토리)", "size": (768, 1360)},
    "landscape": {"label": "16:9 가로", "size": (1360, 768)},
}
DEFAULT_ASPECT = "portrait"

CAPTION_LAYOUTS = {
    "classic": "클래식 (이미지 위 흰 글씨 + 검은 테두리)",
    "top_bar": "상단 흰 띠 (트위터/스레드 짤 스타일)",
    "bottom_bar": "하단 검은 띠 (자막 스타일)",
}
DEFAULT_CAPTION_LAYOUT = "classic"


def size_for(aspect: str, fast_preview: bool) -> tuple[int, int]:
    w, h = ASPECT_PRESETS.get(aspect, ASPECT_PRESETS[DEFAULT_ASPECT])["size"]
    if fast_preview:
        # Halve, then snap down to a multiple of 16 so the latent grid stays valid.
        w, h = (w // 2) // 16 * 16, (h // 2) // 16 * 16
    return w, h


@dataclass
class BuiltMemePrompt:
    prompt: str
    negative_prompt: str
    style_preset: str


def short_figure_phrase(subject_phrase: str, era_phrase: str, attire_text: str) -> str:
    """Compresses the portrait builder's figure description to one recognisable line.
    The full attire text lists badges, belts and cap wings — great for a portrait, but
    as the bulk of a meme prompt it drags the image back to a solemn formal portrait.
    Keeps only the attire's headline (before ':' / the first comma), e.g.
    "Joseon king's formal court attire"."""
    headline = attire_text.split(":")[0].split(",")[0].strip()
    words = headline.split()
    if len(words) > 14:
        headline = " ".join(words[:14])
    return f"the main character is {subject_phrase} from {era_phrase}, recognisable by {headline}"


def build_meme_prompt(
    scene: str,
    style_preset: str,
    figure_phrase: str | None = None,
    reaction: str = DEFAULT_REACTION,
) -> BuiltMemePrompt:
    style = style_preset if style_preset in MEME_STYLE_PRESETS else DEFAULT_MEME_STYLE
    preset = MEME_STYLE_PRESETS[style]
    react = REACTIONS.get(reaction, REACTIONS[DEFAULT_REACTION])["prompt"]
    scene = scene.strip()
    parts = [preset["lead"]]
    if scene:
        parts.append(f"scene: {scene}")
    parts.append(react)
    if figure_phrase:
        parts.append(figure_phrase)
    parts.append(preset["prompt"])
    parts.append(MEME_POSITIVE_SUFFIX)
    return BuiltMemePrompt(prompt=", ".join(parts), negative_prompt=MEME_NEGATIVE_PROMPT, style_preset=style)


# ---------------------------------------------------------------- captions

# (path, ttc index). AppleSDGothicNeo index 6 = Bold — verified with PIL getname()
# on this machine; it's the macOS system Korean font, so it exists on any Mac.
_FONT_CANDIDATES: list[tuple[str, int]] = [
    ("/System/Library/Fonts/AppleSDGothicNeo.ttc", 6),
    ("/System/Library/Fonts/Supplemental/AppleGothic.ttf", 0),
]


@lru_cache(maxsize=64)
def _font(size: int) -> ImageFont.FreeTypeFont:
    override = os.environ.get("MEME_FONT_PATH")
    candidates = ([(override, 0)] if override else []) + _FONT_CANDIDATES
    for path, index in candidates:
        if Path(path).is_file():
            return ImageFont.truetype(path, size, index=index)
    raise RuntimeError(
        "No Korean-capable font found for meme captions — set MEME_FONT_PATH in backend/.env "
        "to a .ttf/.otf/.ttc that covers Hangul."
    )


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    """Greedy wrap that respects explicit newlines. Korean has spaces between words
    (어절), so word-wrapping is right; a single over-long token is broken per character."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        words = paragraph.split(" ")
        current = ""
        for word in words:
            candidate = f"{current} {word}" if current else word
            if draw.textlength(candidate, font=font) <= max_width:
                current = candidate
                continue
            if current:
                lines.append(current)
            # word alone too wide -> hard-break by character
            current = ""
            for ch in word:
                if draw.textlength(current + ch, font=font) > max_width and current:
                    lines.append(current)
                    current = ch
                else:
                    current += ch
        lines.append(current)
    return lines


def _fit(draw, text: str, max_width: int, start_size: int, max_lines: int) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    size = start_size
    while True:
        font = _font(size)
        lines = _wrap(draw, text, font, max_width)
        if len(lines) <= max_lines or size <= 18:
            return font, lines
        size = int(size * 0.88)


def _line_height(font: ImageFont.FreeTypeFont) -> int:
    ascent, descent = font.getmetrics()
    return int((ascent + descent) * 1.08)


def _draw_block(draw, lines, font, center_x: int, top: int, fill, stroke_fill=None, stroke_width=0) -> None:
    lh = _line_height(font)
    for i, line in enumerate(lines):
        draw.text(
            (center_x, top + i * lh),
            line,
            font=font,
            fill=fill,
            anchor="ma",  # middle-x, ascender-top
            stroke_width=stroke_width,
            stroke_fill=stroke_fill,
        )


def render_captions(base: Image.Image, top_text: str, bottom_text: str, layout: str) -> Image.Image:
    top_text, bottom_text = (top_text or "").strip(), (bottom_text or "").strip()
    img = base.convert("RGB")
    if not top_text and not bottom_text:
        return img
    layout = layout if layout in CAPTION_LAYOUTS else DEFAULT_CAPTION_LAYOUT
    w, h = img.size
    margin = int(w * 0.05)
    max_w = w - 2 * margin
    scratch = ImageDraw.Draw(img)

    if layout == "classic":
        start = int(min(w, h) * 0.095)
        draw = ImageDraw.Draw(img)
        for text, at_top in ((top_text, True), (bottom_text, False)):
            if not text:
                continue
            font, lines = _fit(draw, text, max_w, start, max_lines=3)
            stroke = max(2, font.size // 12)
            block_h = _line_height(font) * len(lines)
            y = int(h * 0.03) if at_top else h - int(h * 0.04) - block_h
            _draw_block(draw, lines, font, w // 2, y, fill="white", stroke_fill="black", stroke_width=stroke)
        return img

    # Bar layouts: extend the canvas instead of covering the picture.
    start = int(w * 0.062)
    pad = int(w * 0.035)

    def bar(text: str) -> tuple[ImageFont.FreeTypeFont, list[str], int]:
        font, lines = _fit(scratch, text, max_w, start, max_lines=4)
        return font, lines, _line_height(font) * len(lines) + 2 * pad

    if layout == "top_bar":
        # Text above the picture on white (like a quote-post screenshot). Both captions,
        # if given, go in the same top bar separated by a newline.
        text = "\n".join(t for t in (top_text, bottom_text) if t)
        font, lines, bar_h = bar(text)
        out = Image.new("RGB", (w, h + bar_h), "white")
        out.paste(img, (0, bar_h))
        draw = ImageDraw.Draw(out)
        lh = _line_height(font)
        for i, line in enumerate(lines):
            draw.text((margin, pad + i * lh), line, font=font, fill="black", anchor="la")
        return out

    # bottom_bar: subtitle-style black band(s). Top caption (if any) gets its own band above.
    top_bar = bar(top_text) if top_text else None
    bottom_bar = bar(bottom_text) if bottom_text else None
    top_h = top_bar[2] if top_bar else 0
    bottom_h = bottom_bar[2] if bottom_bar else 0
    out = Image.new("RGB", (w, h + top_h + bottom_h), "black")
    out.paste(img, (0, top_h))
    draw = ImageDraw.Draw(out)
    if top_bar:
        _draw_block(draw, top_bar[1], top_bar[0], w // 2, pad, fill="white")
    if bottom_bar:
        _draw_block(draw, bottom_bar[1], bottom_bar[0], w // 2, top_h + h + pad, fill="#ffe14d")
    return out
