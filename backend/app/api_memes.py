"""
짤 모드 API — local-only meme generation for Threads posts (see app/memes.py).

Shares the one engine + generation lock with portraits and batch mode, so a meme
request while a portrait/batch generation is running gets the same 409 as any other
concurrent request. Nothing in this router writes to Supabase.
"""

import io
import logging
import random
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response
from PIL import Image
from pydantic import BaseModel, Field

from app import engine_singleton, memes
from app.api_figures import _figure_state, _get_person_or_404, _require_eligible, _resolve_gender
from app.config import settings
from app.local_db import get_conn
from app.prompt_builder import PromptInputs, describe_subject

log = logging.getLogger("portrait-studio")
router = APIRouter(prefix="/memes", tags=["memes"])

MEME_DIR_NAME = "_memes"


@router.get("/presets")
def presets():
    return {
        "styles": [{"value": k, "label": v["label"]} for k, v in memes.MEME_STYLE_PRESETS.items()],
        "aspects": [
            {"value": k, "label": v["label"], "width": v["size"][0], "height": v["size"][1]}
            for k, v in memes.ASPECT_PRESETS.items()
        ],
        "caption_layouts": [{"value": k, "label": v} for k, v in memes.CAPTION_LAYOUTS.items()],
        "reactions": [{"value": k, "label": v["label"]} for k, v in memes.REACTIONS.items()],
        "defaults": {
            "style_preset": memes.DEFAULT_MEME_STYLE,
            "aspect": memes.DEFAULT_ASPECT,
            "caption_layout": memes.DEFAULT_CAPTION_LAYOUT,
            "reaction": memes.DEFAULT_REACTION,
        },
    }


def _figure_subject(person_id: str) -> str:
    person = _get_person_or_404(person_id)
    # Same hard gate as portraits: no living people / groups / entertainers, even in a joke.
    _require_eligible(person)
    with get_conn() as conn:
        state = _figure_state(conn, person_id)
    d = describe_subject(
        PromptInputs(
            name_ko=person["name_ko"],
            name_en=person.get("name_en") or person["name_ko"],
            birth_year=person.get("birth_year"),
            death_year=person["death_year"],
            field_tags=person.get("field_tags", []),
            era_tags=person.get("era_tags", []),
            gender=_resolve_gender(person, state["gender_override"]),
        )
    )
    return memes.short_figure_phrase(d.subject_phrase, d.era_phrase, d.attire_text)


class MemePromptRequest(BaseModel):
    scene: str = ""
    style_preset: str = memes.DEFAULT_MEME_STYLE
    reaction: str = memes.DEFAULT_REACTION
    person_id: str | None = None


@router.post("/prompt-preview")
def prompt_preview(req: MemePromptRequest):
    if not req.scene.strip() and not req.person_id:
        raise HTTPException(400, "상황 설명(scene)이나 등장 인물 중 하나는 있어야 합니다")
    subject = _figure_subject(req.person_id) if req.person_id else None
    built = memes.build_meme_prompt(req.scene, req.style_preset, subject, req.reaction)
    return {"prompt": built.prompt, "negative_prompt": built.negative_prompt, "style_preset": built.style_preset}


class MemeGenerateRequest(BaseModel):
    prompt: str = Field(min_length=1)  # from prompt-preview, possibly hand-edited
    scene: str = ""
    style_preset: str = memes.DEFAULT_MEME_STYLE
    aspect: str = memes.DEFAULT_ASPECT
    person_id: str | None = None
    seed: int | None = None
    steps: int = Field(default=9, ge=1, le=50)
    fast_preview: bool = False
    top_text: str = ""
    bottom_text: str = ""
    caption_layout: str = memes.DEFAULT_CAPTION_LAYOUT


@router.post("/generate")
async def generate(req: MemeGenerateRequest):
    # async def + direct synchronous engine call — MLX streams are thread-local; see app/main.py.
    if req.aspect not in memes.ASPECT_PRESETS:
        raise HTTPException(400, f"aspect must be one of {list(memes.ASPECT_PRESETS)}")
    if req.person_id:
        _require_eligible(_get_person_or_404(req.person_id))
    if engine_singleton.engine is None:
        raise HTTPException(503, "Engine not loaded yet")

    seed = req.seed if req.seed is not None else random.randint(1, 2_000_000_000)
    width, height = memes.size_for(req.aspect, req.fast_preview)

    if not engine_singleton.generate_lock.acquire(blocking=False):
        raise HTTPException(409, "A generation is already in progress; this server processes one image at a time")
    try:
        result = engine_singleton.engine.generate(
            prompt=req.prompt,
            negative_prompt=memes.MEME_NEGATIVE_PROMPT,
            seed=seed,
            steps=req.steps,
            width=width,
            height=height,
        )
    finally:
        engine_singleton.generate_lock.release()

    out_dir: Path = settings.output_dir / MEME_DIR_NAME
    out_dir.mkdir(parents=True, exist_ok=True)

    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO memes
                (person_id, scene, style_preset, aspect, prompt, seed, steps, width, height,
                 model_id, file_path, generation_seconds, top_text, bottom_text, caption_layout)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?)
            """,
            (
                req.person_id, req.scene, req.style_preset, req.aspect, req.prompt, seed, result.steps,
                result.width, result.height, result.model_id, result.generation_seconds,
                req.top_text, req.bottom_text, req.caption_layout,
            ),
        )
        meme_id = cur.lastrowid
        out_path = out_dir / f"{meme_id}.png"
        result.image.save(out_path)
        conn.execute("UPDATE memes SET file_path = ? WHERE id = ?", (str(out_path), meme_id))

    log.info("[meme %d] seed=%d %dx%d in %.1fs -> %s", meme_id, seed, width, height, result.generation_seconds, out_path)
    return {**_get_meme(meme_id), "rendered_path": str(_write_rendered(meme_id))}


def _get_meme(meme_id: int) -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM memes WHERE id = ?", (meme_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "No meme with that id")
    return dict(row)


def _render(meme: dict, top_text: str | None = None, bottom_text: str | None = None, layout: str | None = None) -> Image.Image:
    path = Path(meme["file_path"])
    if not path.is_file():
        raise HTTPException(404, f"Meme record exists but file is missing on disk: {path}")
    with Image.open(path) as base:
        return memes.render_captions(
            base,
            meme["top_text"] if top_text is None else top_text,
            meme["bottom_text"] if bottom_text is None else bottom_text,
            meme["caption_layout"] if layout is None else layout,
        )


def _write_rendered(meme_id: int) -> Path:
    """Writes the captioned version next to the raw one ({id}_captioned.png) — this is
    the file the MCP tool returns and the one a user drags into a Threads post."""
    meme = _get_meme(meme_id)
    out = Path(meme["file_path"]).with_name(f"{meme_id}_captioned.png")
    _render(meme).save(out)
    return out


@router.get("")
def list_memes():
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM memes ORDER BY created_at DESC, id DESC").fetchall()
    return [dict(r) for r in rows]


@router.get("/{meme_id}/image")
def raw_image(meme_id: int):
    meme = _get_meme(meme_id)
    path = Path(meme["file_path"])
    if not path.is_file():
        raise HTTPException(404, f"Meme record exists but file is missing on disk: {path}")
    return FileResponse(path, media_type="image/png")


@router.get("/{meme_id}/rendered")
def rendered_image(
    meme_id: int,
    top_text: str | None = Query(default=None),
    bottom_text: str | None = Query(default=None),
    layout: str | None = Query(default=None),
    download: bool = False,
):
    """Captioned PNG. Query params override the saved captions for a live preview
    while typing (nothing is saved); omit them to get the saved version."""
    img = _render(_get_meme(meme_id), top_text, bottom_text, layout)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    headers = {"Cache-Control": "no-store"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="meme-{meme_id}.png"'
    return Response(buf.getvalue(), media_type="image/png", headers=headers)


class CaptionUpdate(BaseModel):
    top_text: str = ""
    bottom_text: str = ""
    caption_layout: str = memes.DEFAULT_CAPTION_LAYOUT


@router.put("/{meme_id}/captions")
def update_captions(meme_id: int, req: CaptionUpdate):
    if req.caption_layout not in memes.CAPTION_LAYOUTS:
        raise HTTPException(400, f"caption_layout must be one of {list(memes.CAPTION_LAYOUTS)}")
    _get_meme(meme_id)
    with get_conn() as conn:
        conn.execute(
            "UPDATE memes SET top_text = ?, bottom_text = ?, caption_layout = ? WHERE id = ?",
            (req.top_text, req.bottom_text, req.caption_layout, meme_id),
        )
    return {**_get_meme(meme_id), "rendered_path": str(_write_rendered(meme_id))}


@router.delete("/{meme_id}")
def delete_meme(meme_id: int):
    meme = _get_meme(meme_id)
    with get_conn() as conn:
        conn.execute("DELETE FROM memes WHERE id = ?", (meme_id,))
    raw = Path(meme["file_path"])
    for p in (raw, raw.with_name(f"{meme_id}_captioned.png")):
        if p.is_file():
            p.unlink()
    return {"ok": True}
