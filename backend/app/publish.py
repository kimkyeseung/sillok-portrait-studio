"""
Step ⑤: confirmed candidate -> Supabase Storage + persons/portrait_generations write.

!! WRITES TO THE PRODUCTION sillok SUPABASE PROJECT !!
This module is only ever invoked by POST /figures/{id}/publish (app/api_figures.py),
and that endpoint must not be called without the user's explicit go-ahead for this
specific confirmed image — see project instructions. Nothing here runs automatically;
there is no batch/background job that calls this module.

Storage layout: bucket `persons` (already exists, used by sillok's own
scripts/generate-portraits.mjs), paths `{person_id}/ai-portrait.webp` (1024x1024) and
`{person_id}/ai-portrait-thumb.webp` (256x256) — deliberately NOT the same filename
(`portrait.webp`) that pipeline uses, so the two pipelines' outputs never collide on
the same object; `persons.thumbnail` just points at whichever URL was most recently
confirmed, from either pipeline.
"""

import io
import time
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from app.supabase_client import get_client

BUCKET = "persons"
FULL_SIZE = 1024
THUMB_SIZE = 256


@dataclass
class PublishResult:
    thumbnail_url: str
    full_storage_path: str
    thumb_storage_path: str
    portrait_generation_id: str
    previous_thumbnail_url: str | None
    previous_is_ai_generated: bool


def _to_webp_bytes(image: Image.Image, size: int, quality: int = 85) -> bytes:
    resized = image.convert("RGB").resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    resized.save(buf, format="WEBP", quality=quality)
    return buf.getvalue()


def publish_confirmed_candidate(person_id: str, candidate: dict) -> PublishResult:
    """`candidate` is a row from local_db.candidates (already is_confirmed=1).
    Converts the on-disk PNG to WebP (1024 full + 256 thumb), uploads both to the
    `persons` Storage bucket, updates `persons.thumbnail`/`is_ai_generated`, and
    inserts a `portrait_generations` row. Raises on any failure — caller is
    responsible for not leaving partial state (see api_figures.py for ordering)."""
    client = get_client()

    before = (
        client.table("persons").select("thumbnail, is_ai_generated").eq("id", person_id).single().execute()
    ).data

    image = Image.open(Path(candidate["file_path"]))
    full_bytes = _to_webp_bytes(image, FULL_SIZE)
    thumb_bytes = _to_webp_bytes(image, THUMB_SIZE)

    full_path = f"{person_id}/ai-portrait.webp"
    thumb_path = f"{person_id}/ai-portrait-thumb.webp"

    storage = client.storage.from_(BUCKET)
    storage.upload(full_path, full_bytes, {"content-type": "image/webp", "upsert": "true"})
    storage.upload(thumb_path, thumb_bytes, {"content-type": "image/webp", "upsert": "true"})

    public_url = storage.get_public_url(full_path)
    # Cache-bust, matching sillok's own convention (scripts/generate-portraits.mjs).
    thumbnail_url = f"{public_url}?v={int(time.time())}"

    client.table("persons").update(
        {"thumbnail": thumbnail_url, "is_ai_generated": True}
    ).eq("id", person_id).execute()

    insert_resp = (
        client.table("portrait_generations")
        .insert(
            {
                "person_id": person_id,
                "model_id": candidate["model_id"],
                "prompt": candidate["prompt"],
                "negative_prompt": candidate["negative_prompt"],
                "seed": candidate["seed"],
                "steps": candidate["steps"],
                "width": candidate["width"],
                "height": candidate["height"],
                "style_preset": candidate["style_preset"],
                "is_confirmed": True,
                "storage_path": full_path,
            }
        )
        .execute()
    )
    generation_id = insert_resp.data[0]["id"]

    return PublishResult(
        thumbnail_url=thumbnail_url,
        full_storage_path=full_path,
        thumb_storage_path=thumb_path,
        portrait_generation_id=generation_id,
        previous_thumbnail_url=before.get("thumbnail") if before else None,
        previous_is_ai_generated=bool(before.get("is_ai_generated")) if before else False,
    )


def restore_thumbnail(person_id: str, thumbnail_url: str | None, is_ai_generated: bool) -> None:
    """Undo one publish: puts persons.thumbnail/is_ai_generated back to whatever they
    were immediately before that publish (captured in PublishResult.previous_*). Does
    NOT delete the ai-portrait.webp/-thumb.webp objects this app uploaded — harmless to
    leave orphaned in Storage, and deleting them would make a second undo impossible."""
    get_client().table("persons").update(
        {"thumbnail": thumbnail_url, "is_ai_generated": is_ai_generated}
    ).eq("id", person_id).execute()
