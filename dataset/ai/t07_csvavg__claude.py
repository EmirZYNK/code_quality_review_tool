import csv
from collections import defaultdict


def average_by_group(path: str, group_col: str, value_col: str) -> dict[str, float]:
    """Read a CSV file and return the average of value_col for each value of group_col.

    Raises:
        FileNotFoundError: if the file does not exist.
        ValueError: if a column is missing or a value is not numeric.
    """
    totals = defaultdict(float)
    counts = defaultdict(int)
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or group_col not in reader.fieldnames or value_col not in reader.fieldnames:
            raise ValueError(f"CSV must contain columns '{group_col}' and '{value_col}'")
        for line_number, row in enumerate(reader, start=2):
            try:
                value = float(row[value_col])
            except (TypeError, ValueError):
                raise ValueError(f"Line {line_number}: non-numeric value {row[value_col]!r}") from None
            totals[row[group_col]] += value
            counts[row[group_col]] += 1
    return {group: totals[group] / counts[group] for group in totals}
