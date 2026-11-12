"""
Step ③ API surface: figure listing (eligible + excluded-with-reasons), prompt preview,
and candidate generation. Step ④ (React UI) talks to these endpoints exclusively —
it never queries Supabase directly, matching the rest of the app's "server does the
real work, UI is thin" shape.
"""

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app import classify, engine_singleton
from app.config import settings
from app.filters import check_person_eligibility, filter_eligible
from app.local_db import get_conn
from app.prompt_builder import PromptInputs, build_prompt
from app.supabase_client import fetch_all_persons
from app.tiering import default_tier, priority_rank

log = logging.getLogger("portrait-studio")
router = APIRouter(prefix="/figures", tags=["figures"])


def _figure_state(conn, person_id: str) -> dict:
    row = conn.execute("SELECT * FROM figure_state WHERE person_id = ?", (person_id,)).fetchone()
    return (
        dict(row)
        if row
        else {
            "person_id": person_id,
            "status": "not_started",
            "tier_override": None,
            "gender_override": None,
            "previous_thumbnail_url": None,
        }
    )


def _resolve_gender(person: dict, gender_override: str | None) -> str:
    if gender_override:
        return gender_override
    return classify.infer_gender(person["name_ko"], person.get("summary"), person.get("field_tags", []))


@router.get("")
def list_figures():
    persons = fetch_all_persons()
    eligible, excluded = filter_eligible(persons)

    with get_conn() as conn:
        eligible_out = []
        for p in eligible:
            state = _figure_state(conn, p["id"])
            tier = state["tier_override"] or default_tier(p)
            is_ai_generated = bool(p.get("is_ai_generated"))
            has_existing_thumbnail = bool(p.get("thumbnail"))
            eligible_out.append(
                {
                    **p,
                    "tier": tier,
                    "gender": _resolve_gender(p, state["gender_override"]),
                    "gender_is_override": bool(state["gender_override"]),
                    "generation_status": state["status"],
                    "has_existing_thumbnail": has_existing_thumbnail,
                    "is_ai_generated": is_ai_generated,
                    # A real (non-AI) existing image — e.g. 철종's surviving royal
                    # portrait — should not be silently overwritten; see api publish().
                    "locked": has_existing_thumbnail and not is_ai_generated,
                    "priority_rank": priority_rank(tier, p.get("follow_count", 0)),
                }
            )
        eligible_out.sort(key=lambda p: p["priority_rank"])

    return {
        "eligible": eligible_out,
        "excluded": [
            {"id": p["id"], "slug": p["slug"], "name_ko": p["name_ko"], "reasons": p["_exclusion_reasons"]}
            for p in excluded
        ],
    }


class OverrideRequest(BaseModel):
    tier: str | None = None  # "S" | "A" | "B"
    gender: str | None = None  # "male" | "female" | "unknown"


@router.post("/{person_id}/overrides")
def set_overrides(person_id: str, req: OverrideRequest):
    if req.tier and req.tier not in ("S", "A", "B"):
        raise HTTPException(400, "tier must be S, A, or B")
    if req.gender and req.gender not in ("male", "female", "unknown"):
        raise HTTPException(400, "gender must be male, female, or unknown")

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO figure_state (person_id, tier_override, gender_override, updated_at)
            VALUES (?, ?, ?, datetime('now'))
            ON CONFLICT(person_id) DO UPDATE SET
                tier_override = COALESCE(excluded.tier_override, figure_state.tier_override),
                gender_override = COALESCE(excluded.gender_override, figure_state.gender_override),
                updated_at = datetime('now')
            """,
            (person_id, req.tier, req.gender),
        )
    return {"ok": True}


class PromptPreviewRequest(BaseModel):
    gender: str | None = None  # None = use the auto-detected/overridden default, same as list_figures
    style_preset: str = "joseon_portrait"


def _get_person_or_404(person_id: str) -> dict:
    for p in fetch_all_persons():
        if p["id"] == person_id:
            return p
    raise HTTPException(404, "Person not found (or filtered out by Supabase query — check is_deleted)")


def _require_eligible(person: dict) -> None:
    result = check_person_eligibility(person)
    if not result.eligible:
        raise HTTPException(403, f"Person is not a valid generation target: {', '.join(result.reasons)}")


@router.post("/{person_id}/prompt-preview")
def prompt_preview(person_id: str, req: PromptPreviewRequest):
    person = _get_person_or_404(person_id)
    _require_eligible(person)  # hard block — cannot preview/generate for excluded figures, even manually

    if person.get("death_year") is None:
        raise HTTPException(400, "death_year missing — should be unreachable past _require_eligible")

    with get_conn() as conn:
        state = _figure_state(conn, person_id)
    gender = req.gender or _resolve_gender(person, state["gender_override"])

    built = build_prompt(
        PromptInputs(
            name_ko=person["name_ko"],
            name_en=person.get("name_en") or person["name_ko"],
            birth_year=person.get("birth_year"),
            death_year=person["death_year"],
            field_tags=person.get("field_tags", []),
            era_tags=person.get("era_tags", []),
            gender=gender,
            style_preset=req.style_preset,
        )
    )
    return {
        "prompt": built.prompt,
        "negative_prompt": built.negative_prompt,
        "era_label": built.era_label,
        "role_label": built.role_label,
        "style_preset": built.style_preset,
        "gender_used": gender,
        "negative_prompt_note": (
            "Z-Image Turbo (default engine) does not apply negative_prompt — CFG is disabled "
            "for this distilled model. Stored for metadata only; the real constraints are "
            "folded into `prompt`."
        ),
    }


class GenerateCandidateRequest(BaseModel):
    prompt: str  # from prompt-preview, possibly hand-edited in the UI — the edited version is what gets saved
    negative_prompt: str | None = None
    style_preset: str = "joseon_portrait"
    seed: int
    steps: int = 9
    width: int = 1024
    height: int = 1024


@router.post("/{person_id}/generate")
async def generate_candidate(person_id: str, req: GenerateCandidateRequest):
    # async def + direct synchronous call below (not run_in_threadpool) — required so this
    # runs on the same thread the engine was loaded on; see app/main.py's /generate docstring.
    person = _get_person_or_404(person_id)
    _require_eligible(person)  # re-checked here too — the one hard gate before any generation happens

    if engine_singleton.engine is None:
        raise HTTPException(503, "Engine not loaded yet")
    if not engine_singleton.generate_lock.acquire(blocking=False):
        raise HTTPException(409, "A generation is already in progress; this server processes one image at a time")
    try:
        result = engine_singleton.engine.generate(
            prompt=req.prompt,
            negative_prompt=req.negative_prompt,
            seed=req.seed,
            steps=req.steps,
            width=req.width,
            height=req.height,
        )
    finally:
        engine_singleton.generate_lock.release()

    out_dir: Path = settings.output_dir / person_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{req.seed}.png"
    result.image.save(out_path)

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO candidates
                (person_id, seed, steps, width, height, style_preset, prompt, negative_prompt,
                 model_id, file_path, generation_seconds, peak_memory_mb)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(person_id, seed) DO UPDATE SET
                steps=excluded.steps, width=excluded.width, height=excluded.height,
                style_preset=excluded.style_preset, prompt=excluded.prompt,
                negative_prompt=excluded.negative_prompt, model_id=excluded.model_id,
                file_path=excluded.file_path, generation_seconds=excluded.generation_seconds,
                peak_memory_mb=excluded.peak_memory_mb, created_at=datetime('now')
            """,
            (
                person_id, req.seed, result.steps, result.width, result.height, req.style_preset,
                req.prompt, req.negative_prompt, result.model_id, str(out_path),
                result.generation_seconds, result.peak_memory_mb,
            ),
        )
        conn.execute(
            """
            INSERT INTO figure_state (person_id, status, updated_at)
            VALUES (?, 'has_candidates', datetime('now'))
            ON CONFLICT(person_id) DO UPDATE SET
                status = CASE WHEN figure_state.status != 'confirmed' THEN 'has_candidates' ELSE figure_state.status END,
                updated_at = datetime('now')
            """,
            (person_id,),
        )

    log.info(
        "[%s] generated seed=%d in %.1fs (peak RSS %.0f MB) -> %s",
        person.get("slug"), req.seed, result.generation_seconds, result.peak_memory_mb, out_path,
    )

    return {
        "file_path": str(out_path),
        "generation_seconds": result.generation_seconds,
        "peak_memory_mb": result.peak_memory_mb,
        "model_id": result.model_id,
    }


@router.get("/{person_id}/candidates")
def list_candidates(person_id: str):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM candidates WHERE person_id = ? ORDER BY created_at DESC", (person_id,)
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/{person_id}/candidates/{seed}/image")
def candidate_image(person_id: str, seed: int):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT file_path FROM candidates WHERE person_id = ? AND seed = ?", (person_id, seed)
        ).fetchone()
    if row is None:
        raise HTTPException(404, "No candidate with that seed for this person")
    path = Path(row["file_path"])
    if not path.is_file():
        raise HTTPException(404, f"Candidate record exists but file is missing on disk: {path}")
    return FileResponse(path, media_type="image/png")


@router.delete("/{person_id}/candidates/{seed}")
def delete_candidate(person_id: str, seed: int):
    """Removes a candidate's row and its on-disk PNG. Refuses to delete the currently-
    confirmed one — unconfirm it first, so there's no window where figure_state says
    'confirmed' but the confirmed row no longer exists."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT file_path, is_confirmed FROM candidates WHERE person_id = ? AND seed = ?",
            (person_id, seed),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "No candidate with that seed for this person")
        if row["is_confirmed"]:
            raise HTTPException(409, "This candidate is confirmed — unconfirm it first")
        conn.execute("DELETE FROM candidates WHERE person_id = ? AND seed = ?", (person_id, seed))

    path = Path(row["file_path"])
    if path.is_file():
        path.unlink()
    return {"ok": True}


class ConfirmCandidateRequest(BaseModel):
    seed: int


@router.post("/{person_id}/candidates/confirm")
def confirm_candidate(person_id: str, req: ConfirmCandidateRequest):
    """Marks a candidate as confirmed LOCALLY only (figure_state.status = 'confirmed',
    candidates.is_confirmed = 1). Does NOT touch Supabase — Storage upload and the
    persons/portrait_generations writes are step ⑤ and require separate, explicit
    human approval before they run against the production DB (per project instructions)."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id FROM candidates WHERE person_id = ? AND seed = ?", (person_id, req.seed)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "No candidate with that seed for this person")

        conn.execute("UPDATE candidates SET is_confirmed = 0 WHERE person_id = ?", (person_id,))
        conn.execute(
            "UPDATE candidates SET is_confirmed = 1 WHERE person_id = ? AND seed = ?", (person_id, req.seed)
        )
        conn.execute(
            """
            INSERT INTO figure_state (person_id, status, updated_at)
            VALUES (?, 'confirmed', datetime('now'))
            ON CONFLICT(person_id) DO UPDATE SET status = 'confirmed', updated_at = datetime('now')
            """,
            (person_id,),
        )
    return {"ok": True, "note": "Confirmed locally only. Supabase Storage upload + DB update is a separate step ⑤ action requiring explicit approval."}


@router.post("/{person_id}/candidates/unconfirm")
def unconfirm_candidate(person_id: str):
    """Clears the local 'confirmed' state (figure_state.status back to 'has_candidates',
    candidates.is_confirmed=0 for all of this person's candidates). Local only — does
    not touch whatever is already published on Supabase."""
    with get_conn() as conn:
        conn.execute("UPDATE candidates SET is_confirmed = 0 WHERE person_id = ?", (person_id,))
        conn.execute(
            """
            UPDATE figure_state SET status = 'has_candidates', updated_at = datetime('now')
            WHERE person_id = ? AND status = 'confirmed'
            """,
            (person_id,),
        )
    return {"ok": True}


class PublishRequest(BaseModel):
    # Required when the figure is "locked" (has a real, non-AI existing thumbnail —
    # e.g. 철종's surviving royal portrait) — see list_figures' `locked` field. A plain
    # confirm+publish click in the UI can never set this; it's a deliberate second step.
    force_overwrite_existing_image: bool = False


@router.post("/{person_id}/publish")
def publish(person_id: str, req: PublishRequest = PublishRequest()):
    """Step ⑤ — WRITES TO THE PRODUCTION sillok SUPABASE PROJECT.

    Uploads the locally-confirmed candidate to Supabase Storage and updates
    `persons.thumbnail`/`is_ai_generated` + inserts a `portrait_generations` row.
    Requires the 0001_portrait_generations.sql migration to already be applied
    (persons.is_ai_generated column + portrait_generations table).

    This endpoint must only be called with the user's explicit, per-figure
    go-ahead — there is no batch/automatic path that reaches this function."""
    from app.publish import publish_confirmed_candidate  # local import: only touched on this explicit action

    person = _get_person_or_404(person_id)
    if person.get("thumbnail") and not person.get("is_ai_generated") and not req.force_overwrite_existing_image:
        raise HTTPException(
            409,
            "This person already has a real (non-AI) image — publishing would overwrite it. "
            "Review it first; pass force_overwrite_existing_image=true to proceed anyway.",
        )

    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM candidates WHERE person_id = ? AND is_confirmed = 1", (person_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(409, "No locally-confirmed candidate for this person yet — confirm one first")

    result = publish_confirmed_candidate(person_id, dict(row))

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO figure_state (person_id, previous_thumbnail_url, previous_is_ai_generated, has_published, updated_at)
            VALUES (?, ?, ?, 1, datetime('now'))
            ON CONFLICT(person_id) DO UPDATE SET
                previous_thumbnail_url = excluded.previous_thumbnail_url,
                previous_is_ai_generated = excluded.previous_is_ai_generated,
                has_published = 1,
                updated_at = datetime('now')
            """,
            (person_id, result.previous_thumbnail_url, int(result.previous_is_ai_generated)),
        )

    return {
        "ok": True,
        "thumbnail_url": result.thumbnail_url,
        "full_storage_path": result.full_storage_path,
        "thumb_storage_path": result.thumb_storage_path,
        "portrait_generation_id": result.portrait_generation_id,
        "previous_thumbnail_url": result.previous_thumbnail_url,
    }


@router.post("/{person_id}/undo-publish")
def undo_publish(person_id: str):
    """WRITES TO PRODUCTION — restores persons.thumbnail/is_ai_generated to whatever
    they were right before this app's last publish() for this person. Only one level
    of undo (the saved value is overwritten by each new publish)."""
    from app.publish import restore_thumbnail

    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM figure_state WHERE person_id = ?", (person_id,)
        ).fetchone()
    if row is None or not row["has_published"]:
        raise HTTPException(409, "No recorded publish for this person to undo")

    restore_thumbnail(
        person_id,
        row["previous_thumbnail_url"],
        bool(row["previous_is_ai_generated"]),
    )
    return {"ok": True, "restored_thumbnail_url": row["previous_thumbnail_url"]}
