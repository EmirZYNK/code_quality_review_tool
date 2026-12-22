def binary_search(items: list[int], target: int) -> int:
    """Return the index of target in the sorted list items, or -1 if it is not present."""
    low, high = 0, len(items) - 1
    while low <= high:
        mid = (low + high) // 2
        if items[mid] == target:
            return mid
        if items[mid] < target:
            low = mid + 1
        else:
            high = mid - 1
    return -1
