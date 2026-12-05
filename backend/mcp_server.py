"""
MCP server for Sillok Portrait Studio.

Lets Claude Desktop (or any MCP client) drive the figure list, prompt builder,
generation, review, and publish workflow directly through tool calls, instead of
the React UI. A thin adapter over the existing FastAPI backend (app/main.py) —
all the real logic (filters, prompt builder, mflux engine, Supabase reads/writes)
stays there; this just proxies HTTP calls and auto-starts that backend if it
isn't already running.

API verified against the installed mcp==2.3.0 source (mcp.server.mcpserver —
FastMCP was renamed MCPServer in this version; the `Image` helper and
`ToolAnnotations` fields were confirmed the same way, not from memory).

Run directly for local testing:
    arch -arm64 venv/bin/python3 mcp_server.py

Claude Desktop config (~/Library/Application Support/Claude/claude_desktop_config.json):
    {
      "mcpServers": {
        "sillok-portrait-studio": {
          "command": "/absolute/path/to/sillok-portrait-studio/backend/venv/bin/python3",
          "args": ["/absolute/path/to/sillok-portrait-studio/backend/mcp_server.py"]
        }
      }
    }
(Use `arch -arm64 .../python3` as the command if Claude Desktop's own process
ends up running under Rosetta — see README's Apple Silicon note.)
"""

import asyncio
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp_types import ToolAnnotations

BACKEND_URL = "http://127.0.0.1:8000"
BACKEND_DIR = Path(__file__).resolve().parent
VENV_PYTHON = BACKEND_DIR / "venv" / "bin" / "python3"
BACKEND_LOG = BACKEND_DIR / "mcp_backend.log"
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)

mcp = MCPServer(
    name="sillok-portrait-studio",
    instructions=(
        "Generates AI portrait illustrations for deceased Korean historical figures on "
        "the Sillok site, using mflux (Apple MLX, Z-Image Turbo) running locally, and "
        "manages reviewing/confirming/publishing them.\n\n"
        "Typical flow: list_figures (find a person) -> preview_prompt -> "
        "generate_candidate (one image, ~2 min on Apple Silicon; call again with a "
        "different seed for more options) -> confirm_candidate (local only, reversible) "
        "-> publish_candidate (WRITES to the production sillok Supabase project: "
        "Storage upload + persons table + portrait_generations row -- ALWAYS confirm "
        "with the human before calling this one specifically, every other tool here is "
        "safe to call freely). Every `person` argument below accepts a Sillok slug "
        "(e.g. 'sejong-daewang'), a Korean or English name, or a raw person id -- no "
        "need to look up ids yourself.\n\n"
        "Generation targets are restricted to deceased, published historical figures; "
        "living people, GROUP nodes, and modern entertainers/idols are hard-excluded "
        "and cannot be generated for, even if you pass their id directly.\n\n"
        "짤 모드: generate_meme makes meme/reaction images (짤방) for Threads posts, with "
        "Korean captions typeset onto the image; set_meme_captions retypes them instantly. "
        "Memes are local files only (never published) and safe to call freely."
    ),
)

_backend_proc: subprocess.Popen | None = None
_person_cache: dict[str, Any] | None = None
_person_cache_at: float = 0.0


async def _ensure_backend_running(ctx: Context | None, timeout_s: float = 420.0) -> None:
    """Starts the FastAPI backend (which loads the mflux model) if it isn't already
    running. First run downloads the model (several GB, see README) and can take a
    few minutes; subsequent starts are fast (weights are cached locally)."""
    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(f"{BACKEND_URL}/health", timeout=2.0)
            if r.status_code == 200:
                return
        except httpx.HTTPError:
            pass

        global _backend_proc
        if _backend_proc is None or _backend_proc.poll() is not None:
            if ctx:
                await ctx.report_progress(0, None, "Backend not running — starting it now (may take a few minutes on first run)...")
            log_file = open(BACKEND_LOG, "ab")
            _backend_proc = subprocess.Popen(
                [str(VENV_PYTHON), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
                cwd=str(BACKEND_DIR),
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )

        deadline = time.time() + timeout_s
        while time.time() < deadline:
            try:
                r = await client.get(f"{BACKEND_URL}/health", timeout=2.0)
                if r.status_code == 200:
                    if ctx:
                        await ctx.report_progress(1, 1, "Backend is up.")
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(2.0)
        raise RuntimeError(
            f"Backend did not become healthy within {timeout_s:.0f}s. "
            f"Check {BACKEND_LOG} for the model download/load progress."
        )


async def _api(method: str, path: str, ctx: Context | None = None, **kwargs: Any) -> Any:
    await _ensure_backend_running(ctx)
    async with httpx.AsyncClient(timeout=httpx.Timeout(600.0)) as client:
        resp = await client.request(method, f"{BACKEND_URL}{path}", **kwargs)
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except Exception:
                detail = resp.text
            raise RuntimeError(f"{method} {path} -> {resp.status_code}: {detail}")
        return resp.json()


async def _get_figures_cached(ctx: Context | None, max_age_s: float = 15.0) -> dict:
    """list_figures re-fetches on every call (so overrides/status are never stale);
    the resolver below reuses that same short-lived cache instead of double-fetching
    within one tool call that both resolves a person and lists figures."""
    global _person_cache, _person_cache_at
    if _person_cache is not None and (time.time() - _person_cache_at) < max_age_s:
        return _person_cache
    data = await _api("GET", "/figures", ctx)
    _person_cache = data
    _person_cache_at = time.time()
    return data


async def _resolve_person(identifier: str, ctx: Context | None = None) -> dict:
    """Resolves a slug, Korean/English name, or raw id to a full figure dict (from the
    eligible list only — excluded figures can never be resolved, which is what
    enforces "cannot be added manually" for them at this layer too)."""
    if UUID_RE.match(identifier):
        data = await _get_figures_cached(ctx)
        for p in data["eligible"]:
            if p["id"] == identifier:
                return p
        raise RuntimeError(
            f"'{identifier}' looks like an id but isn't an eligible figure — it may be excluded "
            "(alive, no death year, idol tag, unpublished) or not a person id at all."
        )

    data = await _get_figures_cached(ctx)
    needle = identifier.strip().lower()
    exact = [p for p in data["eligible"] if p["slug"] == identifier or p["name_ko"] == identifier
             or (p["name_en"] or "").lower() == needle]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise RuntimeError(f"Ambiguous match for '{identifier}': {[p['slug'] for p in exact]}")

    partial = [p for p in data["eligible"] if needle in p["name_ko"] or needle in (p["name_en"] or "").lower()]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        raise RuntimeError(
            f"'{identifier}' matches {len(partial)} figures, be more specific: "
            f"{[(p['slug'], p['name_ko'], p['name_en']) for p in partial[:10]]}"
        )

    excluded_match = next((p for p in data["excluded"] if needle in p["name_ko"].lower()), None)
    if excluded_match:
        raise RuntimeError(
            f"'{identifier}' matches {excluded_match['name_ko']}, which is excluded from generation: "
            f"{', '.join(excluded_match['reasons'])}"
        )
    raise RuntimeError(f"No eligible figure found matching '{identifier}'.")


# ───────────────────────── figure list / prompt builder ─────────────────────────


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True))
async def list_figures(search: str | None = None, status: str | None = None, ctx: Context | None = None) -> dict:
    """List Sillok figures eligible for AI portrait generation (deceased, published
    historical persons only). Living people, GROUP nodes, and modern idols/entertainers
    are excluded and summarized separately with their exclusion reasons.

    Args:
        search: optional case-insensitive substring to filter by Korean or English name.
        status: optional filter — "not_started" | "has_candidates" | "confirmed".
    """
    data = await _get_figures_cached(ctx, max_age_s=0)  # always fresh for this one
    eligible = data["eligible"]
    if search:
        s = search.lower()
        eligible = [p for p in eligible if s in p["name_ko"] or s in (p["name_en"] or "").lower()]
    if status:
        eligible = [p for p in eligible if p["generation_status"] == status]
    return {
        "eligible_count": len(eligible),
        "eligible": [
            {
                "person": p["slug"],
                "name_ko": p["name_ko"],
                "name_en": p["name_en"],
                "years": f"{p['birth_year'] or '?'}–{p['death_year']}",
                "era_tags": p["era_tags"],
                "field_tags": p["field_tags"],
                "tier": p["tier"],
                "gender": p["gender"],
                "generation_status": p["generation_status"],
                "has_existing_thumbnail": p["has_existing_thumbnail"],
            }
            for p in eligible
        ],
        "excluded_count": len(data["excluded"]),
        "excluded_sample": [
            {"name": e["name_ko"], "reasons": e["reasons"]} for e in data["excluded"][:5]
        ],
    }


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True))
async def set_figure_overrides(
    person: str, tier: str | None = None, gender: str | None = None, ctx: Context | None = None
) -> dict:
    """Sets the local-only tier (S/A/B) and/or gender override for a figure. These exist
    only in this app's local database, never in Supabase — Sillok's `persons` table has
    no such columns (see README). tier must be S/A/B; gender must be male/female/unknown.
    """
    p = await _resolve_person(person, ctx)
    body = {}
    if tier is not None:
        body["tier"] = tier
    if gender is not None:
        body["gender"] = gender
    await _api("POST", f"/figures/{p['id']}/overrides", ctx, json=body)
    return {"ok": True, "person": p["slug"]}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True))
async def preview_prompt(
    person: str,
    gender: str | None = None,
    style_preset: str = "joseon_portrait",
    ctx: Context | None = None,
) -> dict:
    """Builds the image-generation prompt for a figure from their real era/role data
    (royal title, military/scholar/activist role, etc. parsed from their name and
    Sillok tags), without generating anything. Use this to see (and, if calling
    generate_candidate afterward, optionally edit) the exact prompt first.

    Args:
        gender: "male" | "female" | "unknown" — not stored in Sillok. Omit to use the
            figure's auto-detected gender (from royal title / summary pronouns) or any
            manual override already set via set_figure_overrides; pass explicitly only
            to try a different gender for this one preview.
        style_preset: "joseon_portrait" (default — Joseon-style silk portrait painting) or
            "editorial" (modern flat-color editorial illustration).
    """
    p = await _resolve_person(person, ctx)
    body: dict[str, Any] = {"style_preset": style_preset}
    if gender:
        body["gender"] = gender
    result = await _api("POST", f"/figures/{p['id']}/prompt-preview", ctx, json=body)
    result["person"] = p["slug"]
    return result


# ───────────────────────────── generation / review ──────────────────────────────


# Return type MUST be `list[str | Image]`, not `list[Any]` — the SDK's content-vs-
# structured-output detection (func_metadata._returns_content) walks the union/list
# args checking `issubclass(arg, (ContentBlock types, Image, Audio))`; `Any` fails that
# check, which silently routes the return through pydantic structured-output dumping
# instead, and `model_dump()` has no idea how to serialize an `Image` object — confirmed
# by actually running this tool over the real MCP protocol, not just importing the module.
@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False))
async def generate_candidate(
    person: str,
    prompt: str,
    negative_prompt: str | None = None,
    style_preset: str = "joseon_portrait",
    seed: int | None = None,
    fast_preview: bool = False,
    ctx: Context | None = None,
) -> list[str | Image]:
    """Generates ONE portrait candidate and returns it inline. Call preview_prompt first
    to get a good starting `prompt` (you can edit the text before passing it here).
    Takes about 2 minutes at full 1024x1024 resolution on this machine (4-bit Z-Image
    Turbo, Apple M-series) — pass fast_preview=True for a quick 512x512 draft (~30-40s)
    when iterating on wording/seed before committing to a full-resolution render.
    Call again with a different `seed` to get another candidate for the same figure;
    nothing is confirmed/published until confirm_candidate / publish_candidate are
    called separately. Z-Image Turbo does not actually apply negative_prompt (CFG is
    disabled for this distilled model) — it's stored for metadata only.

    Returns a short status message followed by the generated image.
    """
    p = await _resolve_person(person, ctx)
    if seed is None:
        import random

        seed = random.randint(1, 2_000_000_000)
    size = 512 if fast_preview else 1024

    if ctx:
        await ctx.report_progress(0, None, f"Generating {p['slug']} seed={seed} at {size}x{size} (this will take a while)...")
    result = await _api(
        "POST",
        f"/figures/{p['id']}/generate",
        ctx,
        json={
            "prompt": prompt,
            "negative_prompt": negative_prompt,
            "style_preset": style_preset,
            "seed": seed,
            "steps": 9,
            "width": size,
            "height": size,
        },
    )
    file_path = result["file_path"]
    return [
        (
            f"Generated {p['name_ko']} ({p['slug']}) seed={seed} {size}x{size} "
            f"in {result['generation_seconds']:.0f}s, peak MLX memory "
            f"{result['peak_memory_mb']:.0f} MB. Not confirmed yet — call confirm_candidate("
            f"person='{p['slug']}', seed={seed}) to keep this one."
        ),
        Image(path=file_path),
    ]


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True))
async def list_candidates(person: str, ctx: Context | None = None) -> dict:
    """Lists every locally-generated candidate for a figure (metadata only — use
    show_candidate_image to view one). Includes which one, if any, is_confirmed."""
    p = await _resolve_person(person, ctx)
    candidates = await _api("GET", f"/figures/{p['id']}/candidates", ctx)
    return {
        "person": p["slug"],
        "candidates": [
            {
                "seed": c["seed"],
                "size": f"{c['width']}x{c['height']}",
                "style_preset": c["style_preset"],
                "is_confirmed": bool(c["is_confirmed"]),
                "generation_seconds": c["generation_seconds"],
                "created_at": c["created_at"],
            }
            for c in candidates
        ],
    }


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True))
async def show_candidate_image(person: str, seed: int, ctx: Context | None = None) -> Image:
    """Returns the image for an already-generated candidate (by figure + seed), without
    generating anything new. Use list_candidates first if you don't remember the seed."""
    p = await _resolve_person(person, ctx)
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(f"{BACKEND_URL}/figures/{p['id']}/candidates/{seed}/image")
        if resp.status_code != 200:
            raise RuntimeError(f"No candidate seed={seed} for {p['slug']}")
        return Image(data=resp.content, format="png")


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True))
async def confirm_candidate(person: str, seed: int, ctx: Context | None = None) -> dict:
    """Marks one candidate as the chosen one for this figure, LOCALLY ONLY (reversible —
    just confirm a different seed later to change your mind). Does not touch Supabase;
    that only happens when you separately call publish_candidate."""
    p = await _resolve_person(person, ctx)
    result = await _api("POST", f"/figures/{p['id']}/candidates/confirm", ctx, json={"seed": seed})
    result["person"] = p["slug"]
    return result


@mcp.tool(
    annotations=ToolAnnotations(title="Publish to production Sillok", read_only_hint=False, destructive_hint=True)
)
async def publish_candidate(person: str, ctx: Context | None = None) -> dict:
    """!! WRITES TO THE PRODUCTION sillok SUPABASE PROJECT !! Uploads the figure's
    locally-confirmed candidate (call confirm_candidate first) to Supabase Storage as
    WebP (1024 full + 256 thumbnail), updates persons.thumbnail + is_ai_generated=true,
    and inserts a portrait_generations metadata row. This is immediately visible on the
    live Sillok site. ALWAYS get explicit confirmation from the human before calling
    this for a specific figure — do not chain it automatically after confirm_candidate.
    """
    p = await _resolve_person(person, ctx)
    result = await _api("POST", f"/figures/{p['id']}/publish", ctx)
    result["person"] = p["slug"]
    return result


# ──────────────────────────────── batch mode ─────────────────────────────────


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True))
async def populate_batch_queue(ctx: Context | None = None) -> dict:
    """(Re)fills the batch queue with every eligible, not-yet-confirmed figure, ordered
    S -> A -> B tier. Safe to call repeatedly. Does not start generating — call
    start_batch_run for that."""
    return await _api("POST", "/batch/populate", ctx)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False))
async def start_batch_run(ctx: Context | None = None) -> dict:
    """Starts processing the batch queue: one figure at a time, default prompt
    (gender=unknown), ~2 min per figure, runs unattended until the queue is empty or
    request_stop_batch is called. Keeps the Mac awake (caffeinate) for the duration.
    This call returns immediately; use get_batch_status to check progress."""
    return await _api("POST", "/batch/start", ctx)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True))
async def request_stop_batch(ctx: Context | None = None) -> dict:
    """Requests the batch run stop. Takes effect after the figure currently generating
    finishes (no mid-image kill) — can be up to ~2-3 minutes, since this server fully
    blocks on each generation call."""
    return await _api("POST", "/batch/stop", ctx)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True))
async def get_batch_status(ctx: Context | None = None) -> dict:
    """Current batch run status: running or not, which figure (if any) is generating
    right now, how many finished/errored this run, and the queue's pending/done/error
    counts. May take a while to respond while a generation is in progress (see
    request_stop_batch's note)."""
    return await _api("GET", "/batch/status", ctx)


# ---------------------------------------------------------------- 짤 모드 (memes)
# Local-only: nothing below writes to Supabase. Safe to call freely.


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False))
async def generate_meme(
    scene: str,
    top_text: str = "",
    bottom_text: str = "",
    style_preset: str = "reaction_photo",
    aspect: str = "portrait",
    caption_layout: str = "classic",
    reaction: str = "none",
    person: str | None = None,
    prompt: str | None = None,
    seed: int | None = None,
    fast_preview: bool = False,
    ctx: Context | None = None,
) -> list[str | Image]:
    """짤 모드: generates a meme / reaction image (짤방) for a Threads post and returns
    it inline WITH captions already drawn on. Local only — never published anywhere.

    - scene: what's happening in the picture (Korean or English), e.g. "월요일 아침
      출근길에 영혼이 빠져나간 표정". Describe the picture only; put the joke text in
      top_text/bottom_text — the image model is told to draw NO text, and captions are
      typeset afterwards with a proper Korean font (retype them later with
      set_meme_captions without regenerating).
    - style_preset: reaction_photo | webtoon | joseon_parody | cinematic_drama |
      stock_photo | cctv | crude_doodle | cute_chibi
    - reaction: the character's comedic expression — none (auto) | mental_breakdown (멘붕) |
      dead_inside (현타) | furious (킹받음) | smug | panic | enlightened (해탈) | sobbing |
      suspicious. Biggest single lever for making it funny.
    - Funniest results come from a concrete, slightly absurd situation (often an
      anachronism: a Joseon king vs. 999+ unread notifications) rather than a mood.
    - aspect: portrait (4:5, Threads feed default) | square | story (9:16) | landscape (16:9)
    - caption_layout: classic (white text w/ black outline on the image) | top_bar
      (white band above, tweet-screenshot style) | bottom_bar (black subtitle bands)
    - person: optional Sillok historical figure (slug / name / id) to star in it, dressed
      in period-accurate attire — great with style_preset='joseon_parody'.
    - prompt: full prompt override (skips the scene+preset builder).
    Takes ~2 min at full size; fast_preview=True for a ~30-40s half-size draft."""
    person_id = (await _resolve_person(person, ctx))["id"] if person else None
    if prompt is None:
        built = await _api(
            "POST", "/memes/prompt-preview", ctx,
            json={"scene": scene, "style_preset": style_preset, "reaction": reaction, "person_id": person_id},
        )
        prompt = built["prompt"]
    if ctx:
        await ctx.report_progress(0, None, "Generating meme (this will take a while)...")
    m = await _api(
        "POST", "/memes/generate", ctx,
        json={
            "prompt": prompt, "scene": scene, "style_preset": style_preset, "aspect": aspect,
            "person_id": person_id, "seed": seed, "fast_preview": fast_preview,
            "top_text": top_text, "bottom_text": bottom_text, "caption_layout": caption_layout,
        },
    )
    return [
        (
            f"Meme #{m['id']} ({m['width']}x{m['height']}, seed={m['seed']}, "
            f"{m['generation_seconds']:.0f}s). Captioned file: {m['rendered_path']} — change the "
            f"text with set_meme_captions(meme_id={m['id']}, ...) without regenerating."
        ),
        Image(path=m["rendered_path"]),
    ]


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True))
async def set_meme_captions(
    meme_id: int,
    top_text: str = "",
    bottom_text: str = "",
    caption_layout: str = "classic",
    ctx: Context | None = None,
) -> list[str | Image]:
    """Re-typesets the captions on an already-generated meme (instant, no regeneration)
    and returns the new captioned image. Empty strings remove that caption."""
    m = await _api(
        "PUT", f"/memes/{meme_id}/captions", ctx,
        json={"top_text": top_text, "bottom_text": bottom_text, "caption_layout": caption_layout},
    )
    return [f"Meme #{meme_id} captions updated: {m['rendered_path']}", Image(path=m["rendered_path"])]


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True))
async def list_memes(ctx: Context | None = None) -> dict:
    """Lists locally generated memes (newest first) with their captions and file paths."""
    rows = await _api("GET", "/memes", ctx)
    return {
        "memes": [
            {
                "id": r["id"], "scene": r["scene"], "style_preset": r["style_preset"],
                "size": f"{r['width']}x{r['height']}", "top_text": r["top_text"],
                "bottom_text": r["bottom_text"], "caption_layout": r["caption_layout"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
