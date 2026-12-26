# Typed stub for the parts of Augraphy 8.2 the generator uses; the package ships no types.
# Parameters are listed only as far as docgen passes them.
import numpy as np
from numpy.typing import NDArray

class Augmentation: ...

class InkBleed(Augmentation):
    def __init__(self, intensity_range: tuple[float, float] = ..., p: float = ...) -> None: ...

class LowInkRandomLines(Augmentation):
    def __init__(self, count_range: tuple[int, int] = ..., p: float = ...) -> None: ...

class InkMottling(Augmentation):
    def __init__(self, p: float = ...) -> None: ...

class SubtleNoise(Augmentation):
    def __init__(self, subtle_range: int = ..., p: float = ...) -> None: ...

class Jpeg(Augmentation):
    def __init__(self, quality_range: tuple[int, int] = ..., p: float = ...) -> None: ...

class ShadowCast(Augmentation):
    def __init__(self, shadow_opacity_range: tuple[float, float] = ..., p: float = ...) -> None: ...

class LightingGradient(Augmentation):
    def __init__(
        self, max_brightness: int = ..., min_brightness: int = ..., p: float = ...
    ) -> None: ...

class AugraphyPipeline:
    def __init__(
        self,
        ink_phase: list[Augmentation] = ...,
        paper_phase: list[Augmentation] = ...,
        post_phase: list[Augmentation] = ...,
        random_seed: int | None = ...,
    ) -> None: ...
    def __call__(self, image: NDArray[np.uint8]) -> NDArray[np.uint8]: ...
