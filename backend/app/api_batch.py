"""Step ⑥ API surface — thin wrapper over app/batch.py."""

from fastapi import APIRouter, HTTPException

from app import batch

router = APIRouter(prefix="/batch", tags=["batch"])


@router.post("/populate")
def populate():
    n = batch.populate_queue()
    return {"ok": True, "pending_or_updated": n}


@router.post("/start")
async def start():
    # Must be async def: batch.start() calls asyncio.create_task(), which needs a
    # running event loop in the CALLING thread. A sync `def` route gets dispatched to
    # a FastAPI threadpool worker with no event loop of its own, raising
    # "no running event loop". async def keeps this on the main event-loop thread —
    # the same thread the engine was loaded on, which the batch task also needs
    # (see app/batch.py / app/main.py's /generate docstring on MLX thread affinity).
    try:
        batch.start()
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return {"ok": True}


@router.post("/stop")
def stop():
    batch.request_stop()
    return {"ok": True, "note": "Will stop after the figure currently generating finishes."}


@router.get("/status")
def status():
    return batch.get_status()
