import math
import random
import time


def sample_gaussian_delay(
    mean_s: float = 3.0,
    std_s: float = 0.8,
    min_s: float = 1.2,
    max_s: float = 6.0,
) -> float:
    value = random.gauss(mean_s, std_s)
    return max(min_s, min(max_s, value))


def sleep_gaussian(
    mean_s: float = 3.0,
    std_s: float = 0.8,
    min_s: float = 1.2,
    max_s: float = 6.0,
) -> float:
    delay = sample_gaussian_delay(mean_s=mean_s, std_s=std_s, min_s=min_s, max_s=max_s)
    time.sleep(delay)
    return delay


def dwell_for_content(chars: int, base_s: float = 1.0, per_1k_chars_s: float = 0.6) -> float:
    extra = (max(0, chars) / 1000.0) * per_1k_chars_s
    return sample_gaussian_delay(
        mean_s=base_s + extra,
        std_s=0.35,
        min_s=max(0.5, base_s * 0.6),
        max_s=base_s + extra + 2.5,
    )


def ease_in_out_cosine(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 0.5 * (1.0 - math.cos(math.pi * t))