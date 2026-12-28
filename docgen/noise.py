"""Make a clean rendered page look scanned, photographed by phone, or written by hand.

Augraphy (D15) supplies the ink and paper damage; Pillow does the geometry a phone adds
(skew and tilt). Every effect is seeded, so a pack's images come out the same each time.
The scan and photo references for what real damage looks like are CORD and the Mendeley
receipt set (04, "Noise follows real scans"); nothing from them is copied.
"""

import contextlib
import random
import tempfile

import numpy as np
from augraphy import (
    AugraphyPipeline,
    InkBleed,
    InkMottling,
    Jpeg,
    LightingGradient,
    LowInkRandomLines,
    ShadowCast,
    SubtleNoise,
)
from PIL import Image

from docgen.keys import DocumentStyle

# A flatbed scan is nearly straight; a phone photo is tilted and seen at an angle.
SCAN_MAX_TILT_DEGREES = 1.5
PHOTO_MAX_TILT_DEGREES = 6.0
# How far, as a share of the page, each corner of a phone photo may move: the perspective.
PHOTO_CORNER_JITTER = 0.06
PAPER_WHITE = (255, 255, 255)
# A table or desk shows around a photographed page.
DESK_GREY = (118, 112, 104)


def pipeline_for(style: DocumentStyle, seed: int) -> AugraphyPipeline:
    """Augraphy's damage for a scan, a phone photo, or (otherwise) a handwritten nota."""
    if style == "scan":
        # Mild on purpose: heavier Augraphy effects (DirtyDrum, BadPhotoCopy) wiped out whole
        # lines, and noise must never erase a field the answer key scores.
        return AugraphyPipeline(
            ink_phase=[InkBleed(p=1), LowInkRandomLines(count_range=(2, 4), p=0.6)],
            post_phase=[
                LightingGradient(min_brightness=200, p=1),
                SubtleNoise(p=1),
                Jpeg(quality_range=(50, 80), p=1),
            ],
            random_seed=seed,
        )
    if style == "photo":
        return AugraphyPipeline(
            post_phase=[
                ShadowCast(shadow_opacity_range=(0.3, 0.6), p=1),
                LightingGradient(p=0.7),
                Jpeg(quality_range=(40, 85), p=1),
            ],
            random_seed=seed,
        )
    return AugraphyPipeline(
        ink_phase=[InkMottling(p=1)], post_phase=[SubtleNoise(p=1), Jpeg(p=1)], random_seed=seed
    )


def tilt(image: Image.Image, degrees: float, background: tuple[int, int, int]) -> Image.Image:
    return image.rotate(
        degrees, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=background
    )


def skew_like_a_phone(image: Image.Image, rng: random.Random) -> Image.Image:
    """Map a slightly uneven quadrilateral onto the page, as a camera held at an angle does."""
    width, height = image.size
    framed = Image.new("RGB", (int(width * 1.12), int(height * 1.12)), DESK_GREY)
    framed.paste(image, ((framed.width - width) // 2, (framed.height - height) // 2))

    def jitter(extent: int) -> float:
        return rng.uniform(-PHOTO_CORNER_JITTER, PHOTO_CORNER_JITTER) * extent

    framed_width, framed_height = framed.size
    # QUAD takes the source corners: upper left, lower left, lower right, upper right.
    # Each corner is an (x, y) pair, drawn in this order so the seed gives the same photo.
    corners = (
        jitter(framed_width),
        jitter(framed_height),
        jitter(framed_width),
        framed_height + jitter(framed_height),
        framed_width + jitter(framed_width),
        framed_height + jitter(framed_height),
        framed_width + jitter(framed_width),
        jitter(framed_height),
    )
    return framed.transform(
        framed.size, Image.Transform.QUAD, corners, Image.Resampling.BICUBIC, fillcolor=DESK_GREY
    )


def add_noise(page: Image.Image, style: DocumentStyle, seed: int) -> Image.Image:
    """The page as the buyer received it in `style`. A "pdf" page comes back unchanged."""
    if style == "pdf":
        return page
    rng = random.Random(seed)
    if style == "photo":
        page = skew_like_a_phone(page.convert("RGB"), rng)
        page = tilt(page, rng.uniform(-PHOTO_MAX_TILT_DEGREES, PHOTO_MAX_TILT_DEGREES), DESK_GREY)
    else:
        page = tilt(
            page.convert("RGB"),
            rng.uniform(-SCAN_MAX_TILT_DEGREES, SCAN_MAX_TILT_DEGREES),
            PAPER_WHITE,
        )
    pipeline = pipeline_for(style, seed)
    # Augraphy 8.2 writes every input image into ./augraphy_cache under the current
    # directory, unasked. Running it from a throwaway folder keeps that out of the repo.
    # chdir is process-wide; the generator runs single-threaded (docs/generator.md, "Traps").
    with tempfile.TemporaryDirectory() as scratch, contextlib.chdir(scratch):
        damaged = pipeline(np.asarray(page, dtype=np.uint8))
    return Image.fromarray(damaged)
