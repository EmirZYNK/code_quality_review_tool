def caesar(text: str, shift: int) -> str:
    """Apply a Caesar cipher with the given shift; non-letter characters are unchanged."""
    result = []
    for char in text:
        if char.isascii() and char.isalpha():
            base = ord("A") if char.isupper() else ord("a")
            result.append(chr((ord(char) - base + shift) % 26 + base))
        else:
            result.append(char)
    return "".join(result)
