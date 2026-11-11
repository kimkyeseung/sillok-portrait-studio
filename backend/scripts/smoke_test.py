"""
Step ① minimal script: one prompt -> one image via mflux's Z-Image Turbo.

Verifies that mflux works on this machine (Apple M3 Pro / MPS via MLX) and logs
generation time + peak MLX memory, per the spec's "메모리·성능 관련" requirement.

DEVIATION FROM SPEC (see app/engines/mflux_engine.py docstring for full details):
default quantize is 4-bit (pre-quantized filipstrand/Z-Image-Turbo-mflux-4bit), not the
spec's stated 8-bit default — 8-bit on-the-fly quantization reproducibly crashed
(Metal GPU timeout at 1024x1024; swap-thrashed at 512x512) on this 18GB Mac.
Pass "8" as the third argument to try the original 8-bit default anyway.

Usage:
    arch -arm64 venv/bin/python3 scripts/smoke_test.py "a puffin standing on a cliff"
"""

import logging
import sys
import time
from pathlib import Path

import mlx.core as mx

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("smoke_test")

DEFAULT_PROMPT = "a Korean king in traditional Joseon royal robes, portrait, dignified expression"
OUTPUT_DIR = Path(__file__).resolve().parent.parent.parent / "output" / "_smoke_test"
MFLUX_4BIT_MODEL_ID = "filipstrand/Z-Image-Turbo-mflux-4bit"


def peak_mlx_memory_mb() -> float:
    return mx.get_peak_memory() / (1024 * 1024)


def main() -> None:
    prompt = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PROMPT
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 42
    quantize = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    model_path = MFLUX_4BIT_MODEL_ID if quantize == 4 else None

    log.info("Loading mflux + Z-Image Turbo (quantize=%d bit, model_path=%s)...", quantize, model_path)
    t_import_start = time.time()
    from mflux.models.z_image.variants.z_image import ZImage  # noqa: E402  (import timed deliberately)

    model = ZImage(quantize=quantize, model_path=model_path)
    log.info(
        "Model loaded in %.1fs (peak MLX memory so far: %.0f MB)",
        time.time() - t_import_start, peak_mlx_memory_mb(),
    )

    log.info("Generating 1024x1024 image, steps=9, seed=%d...", seed)
    t_gen_start = time.time()
    generated = model.generate_image(
        seed=seed,
        prompt=prompt,
        num_inference_steps=9,
        width=1024,
        height=1024,
    )
    elapsed = time.time() - t_gen_start

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / f"smoke_{seed}.png"
    generated.image.save(out_path)

    peak_mb = peak_mlx_memory_mb()
    log.info("=" * 60)
    log.info("Saved: %s", out_path)
    log.info("Generation time: %.1fs (mflux-reported: %.1fs)", elapsed, getattr(generated, "generation_time", -1))
    log.info("Peak MLX memory: %.0f MB (%.2f GB)", peak_mb, peak_mb / 1024)
    log.info("=" * 60)


if __name__ == "__main__":
    main()
