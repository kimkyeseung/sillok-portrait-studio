"""
FastAPI app — single process serving both:
  - the raw inference endpoint (step ②: POST /generate, GET /health)
  - the figure listing / prompt-builder / candidate-generation endpoints (step ③/④ backend)

One process, one model load, one generation lock (app/engine_singleton.py) — avoids a
pointless network hop between "the inference server" and "the app backend" since
this is a single local single-user app, not a distributed system.
"""

import base64
import io
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app import engine_singleton
from app.local_db import init_db

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("portrait-studio")


def _detect_device() -> str:
    """CUDA preferred, then Apple MPS, else hard error — per spec. mflux itself always
    targets MLX/Metal, so on this Mac the only valid path is MPS; we still probe torch
    (a transitive mflux dependency) to fail loudly and clearly if neither is available."""
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    raise RuntimeError(
        "No CUDA and no Apple MPS available on this machine — mflux requires Apple Silicon (MLX/Metal). "
        "This engine cannot run on CPU-only hardware."
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    from app.batch import recover_stale_running_rows

    recovered = recover_stale_running_rows()
    if recovered:
        log.info("Recovered %d stale 'running' batch_queue row(s) from an unclean shutdown", recovered)

    device = _detect_device()
    log.info("Detected compute device: %s", device)

    engine_singleton.engine = engine_singleton.build_engine()
    log.info("Loading engine (this can take a while on first run — model download)...")
    engine_singleton.engine.load()
    log.info("Engine loaded: model_id=%s", engine_singleton.engine.model_id)
    yield


app = FastAPI(title="Sillok Portrait Studio — backend", lifespan=lifespan)

from app.api_batch import router as batch_router  # noqa: E402  (after app created, avoids circular import)
from app.api_figures import router as figures_router  # noqa: E402
from app.api_memes import router as memes_router  # noqa: E402

app.include_router(figures_router)
app.include_router(batch_router)
app.include_router(memes_router)


class GenerateRequest(BaseModel):
    prompt: str
    negative_prompt: str | None = None
    seed: int
    steps: int = Field(default=9, ge=1, le=50)
    width: int = Field(default=1024, ge=64, le=2048)
    height: int = Field(default=1024, ge=64, le=2048)


class GenerateResponse(BaseModel):
    image_base64: str  # PNG, base64-encoded
    generation_seconds: float
    peak_memory_mb: float
    model_id: str
    seed: int
    steps: int
    width: int
    height: int


@app.get("/health")
def health():
    if engine_singleton.engine is None:
        raise HTTPException(503, "Engine not loaded yet")
    return {"status": "ok", "model_id": engine_singleton.engine.model_id}


@app.post("/generate", response_model=GenerateResponse)
async def generate(req: GenerateRequest):
    """Raw, low-level single-image generation. The higher-level /figures/*/generate
    endpoint (app/api_figures.py) is what the UI actually calls; this exists for
    direct testing (curl) and step ② verification.

    MUST be `async def` and must call the (synchronous, blocking) engine directly —
    NOT via FastAPI's implicit threadpool dispatch for sync `def` routes. MLX's
    Metal streams are thread-local; the model is loaded once on the main/event-loop
    thread during `lifespan`, and calling generate() from a different thread (which
    is exactly what a sync `def` route gets dispatched to) fails with
    `RuntimeError: There is no Stream(cpu, 0) in current thread.` This does mean a
    generation call blocks the event loop for its full duration — acceptable here
    since the app enforces exactly one generation at a time anyway (spec: 순차 처리,
    병렬 생성 금지) and this is a local single-user server, not a concurrent one."""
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

    buf = io.BytesIO()
    result.image.save(buf, format="PNG")
    image_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    log.info(
        "Generated seed=%d steps=%d %dx%d in %.1fs (peak MLX memory %.0f MB)",
        result.seed, result.steps, result.width, result.height,
        result.generation_seconds, result.peak_memory_mb,
    )

    return GenerateResponse(
        image_base64=image_b64,
        generation_seconds=result.generation_seconds,
        peak_memory_mb=result.peak_memory_mb,
        model_id=result.model_id,
        seed=result.seed,
        steps=result.steps,
        width=result.width,
        height=result.height,
    )
