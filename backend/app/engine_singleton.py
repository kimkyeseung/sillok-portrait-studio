"""
The one shared engine instance + the lock that enforces strictly sequential
generation (spec: 병렬 생성 금지). Both the raw /generate endpoint and the
higher-level /figures endpoints call through here so there's exactly one model
in memory and exactly one generation running at any time.
"""

import threading

from app.engines.base import ImageEngine

engine: ImageEngine | None = None
generate_lock = threading.Lock()


def build_engine() -> ImageEngine:
    from app.config import settings

    if settings.engine == "mflux_z_image_turbo":
        from app.engines.mflux_engine import MfluxZImageEngine

        return MfluxZImageEngine()
    raise RuntimeError(f"Unknown ENGINE={settings.engine!r}")
