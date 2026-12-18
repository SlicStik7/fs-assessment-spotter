"""Driver hours-of-service (HOS) breaks: turn driving time into elapsed clock time.

A simplified US property-carrying HOS model (49 CFR 395.3):

- a 30-minute break after 8 h of cumulative driving;
- a 10 h off-duty reset after 11 h of driving, which restarts both counters.

An 11 h shift therefore holds exactly one 30-minute break (at 8 h). A break or reset is
taken only when driving continues past the limit: arriving after exactly 8 h of driving
needs no break first. Pure functions, no Django.
"""

from __future__ import annotations

import math

HOUR = 3600.0
BREAK_AFTER_DRIVE_SECONDS = 8 * HOUR
BREAK_SECONDS = 0.5 * HOUR
MAX_DRIVE_SECONDS = 11 * HOUR
RESET_SECONDS = 10 * HOUR

# The arithmetic below relies on at most one break per shift.
assert MAX_DRIVE_SECONDS <= 2 * BREAK_AFTER_DRIVE_SECONDS


def drive_to_elapsed(drive_seconds: float) -> float:
    """Elapsed seconds since departure when the truck has driven drive_seconds, breaks included."""
    if not math.isfinite(drive_seconds) or drive_seconds < 0:
        raise ValueError(f"drive_seconds must be a finite number >= 0, got {drive_seconds!r}")

    # Completed 11 h shifts that were followed by more driving (each ends in a 10 h reset).
    resets = max(math.ceil(drive_seconds / MAX_DRIVE_SECONDS) - 1, 0)
    in_shift = drive_seconds - resets * MAX_DRIVE_SECONDS  # 0 < in_shift <= 11 h, or 0 at the start
    breaks = resets + (1 if in_shift > BREAK_AFTER_DRIVE_SECONDS else 0)
    return drive_seconds + resets * RESET_SECONDS + breaks * BREAK_SECONDS
