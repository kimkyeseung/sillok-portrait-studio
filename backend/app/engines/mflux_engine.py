"""
Default engine: mflux's Z-Image Turbo on Apple MLX.

API verified directly against the installed mflux==0.24.0 source
(mflux/models/z_image/variants/z_image.py, mflux/models/z_image/cli/z_image_turbo_generate.py,
mflux/models/z_image/README.md) — not from memory or README summaries fetched over the web
(an earlier web-fetched summary of this README turned out to fabricate a `small_text_encoder`
option for Z-Image that does not exist; see below). Key facts confirmed against the actual
installed source:

- ZImage(quantize=8|4, model_path=None|<repo>, model_config=ModelConfig.z_image_turbo() [default]).
  There is NO `small_text_encoder` constructor argument for ZImage — that flag only exists for
  FLUX.2-klein-4B/klein-base-4B and Qwen-Image-2.1 (confirmed via `grep` over the installed
  package). Passing it raises TypeError.
- model.generate_image(seed, prompt, num_inference_steps, width, height, negative_prompt=...)
- Z-Image Turbo is guidance-distilled: `guidance` is forced to 0.0 and `negative_prompt` is
  NEVER actually encoded/used (CFG is disabled for this model) — mflux's own CLI documents
  this via IGNORED_OPTIONS. We still accept/store negative_prompt (for portrait_generations
  metadata and for engines that might support it later) but it has NO visible effect on the
  image with this engine. This is a deviation from the spec's assumption that the common
  negative prompt actively constrains output; the constraints (no text/watermark/modern props)
  must instead be folded into the positive prompt. Flagged in README.

DEVIATION FROM SPEC — default quantization is 4-bit, not 8-bit:
On this machine (MacBook Pro M3 Pro, 18GB unified memory), the spec's stated default
(`-q 8`, on-the-fly 8-bit quantization of the official Tongyi-MAI/Z-Image-Turbo weights,
using the raw ZImage API directly with the text encoder kept resident — required so the
same loaded model can serve many different, unpredictable prompts across a long-running
server/batch run, not just one prompt per process like mflux's own CLI) reproducibly
exhausted available memory and crashed:
  - At 1024x1024: `RuntimeError: [METAL] Command buffer execution failed: Caused GPU Timeout
    Error` during the very first denoising step.
  - At 512x512: no crash, but `vm_stat` showed free pages collapse toward zero and each
    step slowed down progressively (classic swap-thrashing), confirmed via `ps`/`vm_stat`
    while the process was running.
Switching to `-q 4` with the official pre-quantized community checkpoint
`filipstrand/Z-Image-Turbo-mflux-4bit` (Apache 2.0, same licensing as the official weights —
this is the exact fallback the spec itself describes for low-memory situations) generated a
1024x1024 image cleanly: 9 steps in 134s, steady ~14s/step with no slowdown, no timeout.
So `MFLUX_QUANTIZE=4` is the default here, with `MFLUX_QUANTIZE=8` left available for anyone
running this on a machine with more headroom (the spec's 8-bit-by-default plan still applies
there — this is a measured, this-machine-specific finding, not a reason to drop the setting).
"""

import time

import mlx.core as mx

from mflux.models.z_image.variants.z_image import ZImage

from app.config import settings
from app.engines.base import GenerationResult, ImageEngine

_OFFICIAL_MODEL_ID = "Tongyi-MAI/Z-Image-Turbo"
_MFLUX_4BIT_MODEL_ID = "filipstrand/Z-Image-Turbo-mflux-4bit"


def _peak_mlx_memory_mb() -> float:
    # MLX's own allocator peak (Metal-resident memory) — this is what actually matters for
    # "did we run out of unified memory", unlike resource.getrusage's RSS, which measured a
    # misleadingly low ~3.6GB on a run that was visibly swap-thrashing per `vm_stat`.
    return mx.get_peak_memory() / (1024 * 1024)


class MfluxZImageEngine(ImageEngine):
    def __init__(self) -> None:
        self._model: ZImage | None = None
        self._quantize = settings.mflux_quantize
        self._model_path = settings.mflux_model_path

        if self._quantize not in (4, 8):
            raise ValueError(f"MFLUX_QUANTIZE must be 4 or 8, got {self._quantize}")
        if self._quantize == 4 and not self._model_path:
            # Spec requires the pre-quantized community repo for 4-bit, not an on-the-fly
            # 4-bit quantization of the official weights (mflux's -q flag quantizes
            # on-the-fly regardless, but the spec explicitly calls out this repo for the
            # low-memory fallback path, so we default to it rather than guessing).
            self._model_path = _MFLUX_4BIT_MODEL_ID

    def load(self) -> None:
        self._model = ZImage(
            quantize=self._quantize,
            model_path=self._model_path,
        )

    def generate(
        self,
        prompt: str,
        negative_prompt: str | None,
        seed: int,
        steps: int,
        width: int,
        height: int,
    ) -> GenerationResult:
        if self._model is None:
            raise RuntimeError("Engine not loaded — call load() once at server startup")

        t0 = time.time()
        generated = self._model.generate_image(
            seed=seed,
            prompt=prompt,
            negative_prompt=negative_prompt,
            num_inference_steps=steps,
            width=width,
            height=height,
        )
        elapsed = time.time() - t0

        return GenerationResult(
            image=generated.image,
            generation_seconds=elapsed,
            peak_memory_mb=_peak_mlx_memory_mb(),
            model_id=self.model_id,
            seed=seed,
            steps=steps,
            width=width,
            height=height,
        )

    @property
    def model_id(self) -> str:
        return self._model_path if self._quantize == 4 else _OFFICIAL_MODEL_ID
