import random
from .pacing import ease_in_out_cosine


def quadratic_bezier_points(
    start: tuple[float, float],
    control: tuple[float, float],
    end: tuple[float, float],
    steps: int = 25,
    jitter_px: float = 0.8,
) -> list[tuple[int, int]]:
    steps = max(2, steps)
    x0, y0 = start
    cx, cy = control
    x1, y1 = end
    points: list[tuple[int, int]] = []

    for i in range(steps + 1):
        u = ease_in_out_cosine(i / steps)
        inv = 1.0 - u
        x = (inv * inv * x0) + (2.0 * inv * u * cx) + (u * u * x1)
        y = (inv * inv * y0) + (2.0 * inv * u * cy) + (u * u * y1)

        if 0 < i < steps and jitter_px > 0:
            x += random.uniform(-jitter_px, jitter_px)
            y += random.uniform(-jitter_px, jitter_px)

        points.append((round(x), round(y)))

    return points


def move_pointer_bezier_sync(
    page,
    start: tuple[float, float],
    control: tuple[float, float],
    end: tuple[float, float],
    steps: int = 25,
    step_delay_ms: float = 12.0,
) -> None:
    path = quadratic_bezier_points(start=start, control=control, end=end, steps=steps)
    for x, y in path:
        page.mouse.move(x, y)
        jitter = random.uniform(0.7, 1.4)
        page.wait_for_timeout(max(2, round(step_delay_ms * jitter)))