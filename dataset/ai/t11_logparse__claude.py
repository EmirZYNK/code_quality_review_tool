import re

_LOG_PATTERN = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2}) (?P<time>\d{2}:\d{2}:\d{2}) "
    r"(?P<level>[A-Z]+) (?P<source>[\w.\-]+): (?P<message>.*)$"
)


def parse_log_line(line: str) -> dict | None:
    """Parse a log line such as '2026-12-01 10:15:02 ERROR db: timeout' into a dictionary.

    Returns None if the line does not match the expected format.
    """
    match = _LOG_PATTERN.match(line.strip())
    if match is None:
        return None
    return match.groupdict()
