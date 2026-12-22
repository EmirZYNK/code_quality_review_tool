def is_balanced(s):
    stack = []
    for ch in s:
        if ch in "([{":
            stack.append(ch)
        elif ch == ")" or ch == "]" or ch == "}":
            if len(stack) == 0:
                return False
            top = stack.pop()
            if ch == ")" and top != "(":
                return False
            if ch == "]" and top != "[":
                return False
            if ch == "}" and top != "{":
                return False
    return len(stack) == 0