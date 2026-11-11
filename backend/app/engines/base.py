"""
Engine abstraction so the inference backend can be swapped (spec requirement:
"백엔드 추상화: 엔진 인터페이스를 두고 mflux 구현을 기본으로. 나중에 FLUX.2 klein 등
다른 Apache 2.0 모델로 교체 가능하게").

Only one engine runs generation calls at a time (sequential, per-seed) — never
call generate() concurrently from multiple requests; the FastAPI layer enforces
this with a lock, not the engine itself.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from PIL import Image


@dataclass
class GenerationResult:
    image: Image.Image
    generation_seconds: float
    peak_memory_mb: float  # MLX allocator peak (mx.get_peak_memory()), not process RSS
    model_id: str
    seed: int
    steps: int
    width: int
    height: int


class ImageEngine(ABC):
    """Implemented once per backend (mflux today, FLUX.2 klein etc. later)."""

    @abstractmethod
    def load(self) -> None:
        """Load model weights into memory. Called exactly once at server startup."""

    @abstractmethod
    def generate(
        self,
        prompt: str,
        negative_prompt: str | None,
        seed: int,
        steps: int,
        width: int,
        height: int,
    ) -> GenerationResult:
        """Generate a single image. Synchronous, blocking — caller is responsible
        for not running this concurrently (spec: 병렬 생성 금지, 순차 처리만)."""

    @property
    @abstractmethod
    def model_id(self) -> str:
        """Identifier recorded in portrait_generations.model_id, e.g. 'Tongyi-MAI/Z-Image-Turbo'."""
