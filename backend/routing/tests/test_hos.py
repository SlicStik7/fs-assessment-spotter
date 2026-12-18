import math

import pytest

from routing.services.hos import drive_to_elapsed

H = 3600.0
M = 60.0


@pytest.mark.parametrize(
    ("drive_h", "elapsed_h"),
    [
        (0, 0),
        (7, 7),  # under 8 h: no break
        (8, 8),  # arriving after exactly 8 h: the break is not needed yet
        (8 + 1 / 60, 8.5 + 1 / 60),  # driving past 8 h: one 30-minute break
        (11, 11.5),  # full shift: one break, the 10 h reset is not needed yet
        (11 + 1 / 60, 11 + 1 / 60 + 10 + 0.5),  # past 11 h: 10 h reset
        (19, 19 + 10 + 0.5),  # exactly 8 h into the second shift: its break not needed yet
        (20, 20 + 10 + 0.5 + 0.5),  # past 8 h in the second shift: its break
        (22, 22 + 10 + 0.5 + 0.5),  # two full shifts, one reset between them
        (23, 23 + 2 * 10 + 2 * 0.5),  # 44 h: two resets, two breaks
    ],
)
def test_drive_to_elapsed(drive_h: float, elapsed_h: float) -> None:
    assert drive_to_elapsed(drive_h * H) == pytest.approx(elapsed_h * H)


def test_break_starts_counting_after_exactly_eight_hours() -> None:
    assert drive_to_elapsed(8 * H + 1) == pytest.approx(8 * H + 1 + 30 * M)


def test_elapsed_never_decreases() -> None:
    values = [drive_to_elapsed(s * 600.0) for s in range(0, 6 * 40)]  # 0-40 h in 10-minute steps
    assert values == sorted(values)


@pytest.mark.parametrize("bad", [-1.0, math.nan, math.inf])
def test_invalid_drive_time(bad: float) -> None:
    with pytest.raises(ValueError):
        drive_to_elapsed(bad)
