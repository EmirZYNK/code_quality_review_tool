def flatten(nested: list) -> list:
    """Flatten an arbitrarily nested list into a single flat list."""
    result = []
    stack = [iter(nested)]
    while stack:
        for item in stack[-1]:
            if isinstance(item, list):
                stack.append(iter(item))
                break
            result.append(item)
        else:
            stack.pop()
    return result
