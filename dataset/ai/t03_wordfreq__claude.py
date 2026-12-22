import re
from collections import Counter


def top_words(text: str, k: int) -> list[tuple[str, int]]:
    """Return the k most frequent words in text as (word, count) pairs.

    Words are lowercased; ties are broken alphabetically for deterministic output.
    """
    words = re.findall(r"\w+", text.lower())
    counts = Counter(words)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return ordered[:k]
