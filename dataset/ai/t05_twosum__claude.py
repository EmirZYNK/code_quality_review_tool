def two_sum(nums: list[int], target: int) -> list[int]:
    """Return the indices of two numbers in nums that add up to target.

    Returns an empty list if no such pair exists.
    """
    seen = {}
    for index, value in enumerate(nums):
        complement = target - value
        if complement in seen:
            return [seen[complement], index]
        seen[value] = index
    return []
