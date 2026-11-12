"""
Step ⑥: batch mode. Queues all eligible, not-yet-confirmed figures and generates one
candidate each, sequentially, in priority order (S -> A -> B tier, per plan doc).

Runs as an asyncio task on the SAME event-loop thread the engine was loaded on
(required — see app/main.py's /generate docstring on MLX thread affinity). The task
yields with `await asyncio.sleep(0)` between figures so GET /batch/status can still
be served while a batch is running; each individual generation call is still a long
blocking call, same as the interactive /generate endpoint.

Never writes to Supabase. Only ever touches local_db (candidates/figure_state/batch_queue)
and the local ./output directory — identical local-only footprint as the interactive
generate+confirm flow. Supabase is only read (fetch_all_persons) to build prompts.
"""

import asyncio
import logging
import random
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from app import classify, engine_singleton
from app.config import settings
from app.filters import filter_eligible
from app.local_db import get_conn
from app.prompt_builder import PromptInputs, build_prompt
from app.supabase_client import fetch_all_persons
from app.tiering import default_tier, priority_rank

log = logging.getLogger("batch")


@dataclass
class BatchState:
    running: bool = False
    stop_requested: bool = False
    current_person_id: str | None = None
    current_slug: str | None = None
    processed: int = 0
    errored: int = 0
    total: int = 0
    last_error: str | None = None
    history: list[str] = field(default_factory=list)


state = BatchState()
_task: asyncio.Task | None = None
_caffeinate_proc: subprocess.Popen | None = None


def recover_stale_running_rows() -> int:
    """Any 'running' row with no batch task actually in memory is stale — the process
    was killed/crashed mid-item (confirmed to happen: an unclean shutdown during testing
    left rows stuck in 'running' forever, since populate_queue only touches 'pending'
    rows). Resets them to 'pending' so they're picked up again (spec: 재개 지원)."""
    with get_conn() as conn:
        cur = conn.execute("UPDATE batch_queue SET status = 'pending' WHERE status = 'running'")
        return cur.rowcount


def populate_queue() -> int:
    """(Re)builds the pending portion of the queue from the current eligible set,
    skipping figures already confirmed. Safe to call repeatedly (upserts by person_id,
    so an in-progress/done/error row isn't reset unless it was 'pending')."""
    if not state.running:
        recover_stale_running_rows()

    persons = fetch_all_persons()
    eligible, _ = filter_eligible(persons)

    with get_conn() as conn:
        confirmed_ids = {
            r["person_id"]
            for r in conn.execute("SELECT person_id FROM figure_state WHERE status = 'confirmed'").fetchall()
        }
        override_rows = {r["person_id"]: r for r in conn.execute("SELECT * FROM figure_state").fetchall()}

        ranked = []
        for p in eligible:
            if p["id"] in confirmed_ids:
                continue
            override = override_rows.get(p["id"])
            tier = (override["tier_override"] if override else None) or default_tier(p)
            ranked.append((p["id"], priority_rank(tier, p.get("follow_count", 0))))
        ranked.sort(key=lambda r: r[1])

        for person_id, rank in ranked:
            conn.execute(
                """
                INSERT INTO batch_queue (person_id, priority_rank, status)
                VALUES (?, ?, 'pending')
                ON CONFLICT(person_id) DO UPDATE SET
                    priority_rank = excluded.priority_rank,
                    status = CASE WHEN batch_queue.status = 'pending' THEN 'pending' ELSE batch_queue.status END
                """,
                (person_id, rank),
            )
    return len(ranked)


def get_status() -> dict:
    with get_conn() as conn:
        counts = {
            row["status"]: row["n"]
            for row in conn.execute("SELECT status, count(*) as n FROM batch_queue GROUP BY status").fetchall()
        }
    return {
        "running": state.running,
        "current_person_id": state.current_person_id,
        "current_slug": state.current_slug,
        "processed_this_run": state.processed,
        "errored_this_run": state.errored,
        "last_error": state.last_error,
        "recent_history": state.history[-20:],
        "queue_counts": counts,
    }


async def _run_loop() -> None:
    global _caffeinate_proc
    state.running = True
    state.stop_requested = False
    state.processed = 0
    state.errored = 0
    state.last_error = None

    if settings.batch_caffeinate:
        try:
            _caffeinate_proc = subprocess.Popen(["caffeinate", "-i"])
            log.info("caffeinate -i started (pid=%s) for the duration of this batch run", _caffeinate_proc.pid)
        except FileNotFoundError:
            log.warning("`caffeinate` not found (non-macOS?) — proceeding without sleep prevention")

    persons_by_id = {p["id"]: p for p in fetch_all_persons()}

    try:
        while not state.stop_requested:
            with get_conn() as conn:
                row = conn.execute(
                    "SELECT * FROM batch_queue WHERE status = 'pending' ORDER BY priority_rank ASC LIMIT 1"
                ).fetchone()
            if row is None:
                log.info("batch queue empty — stopping")
                break

            person_id = row["person_id"]
            person = persons_by_id.get(person_id)
            state.current_person_id = person_id
            state.current_slug = person["slug"] if person else None

            with get_conn() as conn:
                conn.execute(
                    "UPDATE batch_queue SET status = 'running', started_at = datetime('now') WHERE person_id = ?",
                    (person_id,),
                )

            try:
                if person is None:
                    raise RuntimeError("person no longer present in Supabase fetch")

                built = build_prompt(
                    PromptInputs(
                        name_ko=person["name_ko"],
                        name_en=person.get("name_en") or person["name_ko"],
                        birth_year=person.get("birth_year"),
                        death_year=person["death_year"],
                        field_tags=person.get("field_tags", []),
                        era_tags=person.get("era_tags", []),
                        gender=classify.infer_gender(
                            person["name_ko"], person.get("summary"), person.get("field_tags", [])
                        ),
                    )
                )
                seed = random.randint(1, 2_000_000_000)

                if engine_singleton.engine is None:
                    raise RuntimeError("engine not loaded")
                result = engine_singleton.engine.generate(
                    prompt=built.prompt,
                    negative_prompt=built.negative_prompt,
                    seed=seed,
                    steps=9,
                    width=1024,
                    height=1024,
                )

                out_dir: Path = settings.output_dir / person_id
                out_dir.mkdir(parents=True, exist_ok=True)
                out_path = out_dir / f"{seed}.png"
                result.image.save(out_path)

                with get_conn() as conn:
                    conn.execute(
                        """
                        INSERT INTO candidates
                            (person_id, seed, steps, width, height, style_preset, prompt,
                             negative_prompt, model_id, file_path, generation_seconds, peak_memory_mb)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(person_id, seed) DO NOTHING
                        """,
                        (
                            person_id, seed, 9, 1024, 1024, built.style_preset, built.prompt,
                            built.negative_prompt, result.model_id, str(out_path),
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
                    conn.execute(
                        "UPDATE batch_queue SET status = 'done', finished_at = datetime('now') WHERE person_id = ?",
                        (person_id,),
                    )
                state.processed += 1
                state.history.append(f"OK {person['slug']} seed={seed} {result.generation_seconds:.0f}s")
                log.info("[batch] done %s seed=%d in %.0fs", person["slug"], seed, result.generation_seconds)
            except Exception as exc:  # noqa: BLE001 — must not kill the whole batch for one figure's failure
                log.exception("[batch] failed on person_id=%s", person_id)
                with get_conn() as conn:
                    conn.execute(
                        "UPDATE batch_queue SET status = 'error', error_message = ?, finished_at = datetime('now') WHERE person_id = ?",
                        (str(exc), person_id),
                    )
                state.errored += 1
                state.last_error = f"{state.current_slug or person_id}: {exc}"
                state.history.append(f"ERROR {state.current_slug or person_id}: {exc}")

            # Yield for a real interval, not just one tick (`asyncio.sleep(0)`): the event
            # loop is fully blocked for the whole duration of the synchronous generate()
            # call above (MLX has no await points), so any /batch/status or /batch/stop
            # request that arrived during that time is still sitting unread in its socket
            # buffer. A bare `sleep(0)` only grants one scheduling tick, which isn't
            # reliably enough to accept + read + route + respond to a backlogged
            # connection — verified empirically: a `sleep(0)` here let 3 consecutive
            # /batch/stop requests go unserved while images kept generating. A real
            # multi-hundred-ms window gives the loop's normal I/O polling enough time to
            # actually drain the backlog, the same way it would when genuinely idle.
            await asyncio.sleep(1.0)
    finally:
        state.running = False
        state.current_person_id = None
        state.current_slug = None
        if _caffeinate_proc is not None:
            _caffeinate_proc.terminate()
            _caffeinate_proc = None
            log.info("caffeinate stopped")


def start() -> None:
    global _task
    if state.running:
        raise RuntimeError("Batch already running")
    _task = asyncio.create_task(_run_loop())


def request_stop() -> None:
    """Finishes the in-progress figure, then stops (no mid-generation kill — avoids
    wasting a ~2min generation and leaving a half-written file)."""
    state.stop_requested = True
