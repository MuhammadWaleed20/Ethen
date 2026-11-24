import random
from .pacing import sample_gaussian_delay


def human_scroll_steps_sync(
    page,
    total_steps: int = 4,
    min_delta_px: int = 220,
    max_delta_px: int = 520,
    min_pause_s: float = 0.4,
    max_pause_s: float = 1.4,
) -> None:
    for _ in range(max(1, total_steps)):
        delta_y = random.randint(min_delta_px, max_delta_px)
        page.mouse.wheel(0, delta_y)
        pause = sample_gaussian_delay(
            mean_s=(min_pause_s + max_pause_s) / 2.0,
            std_s=0.25,
            min_s=min_pause_s,
            max_s=max_pause_s,
        )
        page.wait_for_timeout(round(pause * 1000))