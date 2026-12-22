def rotate_matrix(m: list[list[int]]) -> list[list[int]]:
    """Rotate an NxN matrix 90 degrees clockwise and return a new matrix."""
    return [list(row) for row in zip(*m[::-1])]
