def merge_intervals(intervals: list[list[int]]) -> list[list[int]]:
    """Merge all overlapping [start, end] intervals and return them sorted by start."""
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda interval: interval[0])
    merged = [list(ordered[0])]
    for start, end in ordered[1:]:
        last = merged[-1]
        if start <= last[1]:
            last[1] = max(last[1], end)
        else:
            merged.append([start, end])
    return merged
