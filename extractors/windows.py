"""
extractors.windows

Shared window construction used by workstream detection
and entity shift detection.

Both consumers scan the same sequence of requests in
fixed-size turn windows; they only differ in what they
aggregate per window. Centralising the loop here removes
the duplicated `build_windows` implementations previously
maintained in each script.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable


def iter_turn_windows(requests: list[dict], window_size: int) -> Iterable[list[dict]]:
    """Yield non-overlapping windows of consecutive requests."""
    if window_size <= 0:
        raise ValueError(f"window_size must be positive, got {window_size!r}")

    for start in range(0, len(requests), window_size):
        chunk = requests[start : start + window_size]
        if chunk:
            yield chunk


def request_text(request: dict) -> str:
    """Concatenate user + assistant text safely, tolerating None values."""
    user = request.get("user_message") or ""
    assistant = request.get("assistant_text") or ""
    return f"{user} {assistant}".strip()


def build_windows(
    requests: list[dict],
    window_size: int,
    aggregate: Callable[[list[dict]], dict],
) -> list[dict]:
    """
    Build a list of window records.

    `aggregate(chunk)` receives the raw request objects for a window and
    must return a dict of aggregated values. The `start_turn` and
    `end_turn` fields are added automatically.
    """

    windows: list[dict] = []

    for chunk in iter_turn_windows(requests, window_size):
        aggregated = aggregate(chunk)
        aggregated["start_turn"] = chunk[0].get("turn_number")
        aggregated["end_turn"] = chunk[-1].get("turn_number")
        windows.append(aggregated)

    return windows
