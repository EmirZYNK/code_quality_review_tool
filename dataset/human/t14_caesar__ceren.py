def caesar(text, shift):
    out = []
    for ch in text:
        code = ord(ch)
        if code >= 97 and code <= 122:
            out.append(chr((code - 97 + shift) % 26 + 97))
        elif code >= 65 and code <= 90:
            out.append(chr((code - 65 + shift) % 26 + 65))
        else:
            out.append(ch)
    return "".join(out)