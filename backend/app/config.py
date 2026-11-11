"""Centralized settings loaded from .env. Keep the service-role key out of logs."""

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

load_dotenv(BACKEND_DIR / ".env")


class Settings:
    # Supabase (sillok project — read persons/tags, write thumbnail/is_ai_generated/portrait_generations
    # only after explicit human confirmation per figure; see docs/README.md)
    supabase_url: str = os.environ.get("SUPABASE_URL", "")
    supabase_service_role_key: str = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")

    # Engine selection — abstracted so mflux can later be swapped for another
    # Apache-2.0 backend (e.g. FLUX.2 klein) without touching callers.
    engine: str = os.environ.get("ENGINE", "mflux_z_image_turbo")
    # Spec's stated default is 8-bit. On this machine (M3 Pro, 18GB) that reproducibly
    # crashed with a Metal GPU timeout at 1024x1024 and swap-thrashed to a crawl even at
    # 512x512 (see app/engines/mflux_engine.py docstring for the measured evidence).
    # 4-bit with the pre-quantized community repo ran cleanly, so it's the default here;
    # set MFLUX_QUANTIZE=8 to use the spec's original default on a machine with more headroom.
    mflux_quantize: int = int(os.environ.get("MFLUX_QUANTIZE", "4"))
    mflux_model_path: str | None = os.environ.get("MFLUX_MODEL_PATH") or None

    # Local state (never written to Supabase)
    output_dir: Path = PROJECT_ROOT / "output"
    queue_db_path: Path = PROJECT_ROOT / "data" / "queue.db"

    batch_caffeinate: bool = os.environ.get("BATCH_CAFFEINATE", "1") == "1"


settings = Settings()
