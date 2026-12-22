def is_palindrome(s):
    t = ""
    for c in s:
        if c.isalnum():
            t += c.lower()
    return t == t[::-1]