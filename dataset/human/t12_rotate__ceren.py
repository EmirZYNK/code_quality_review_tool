def rotate_matrix(m):
    if not m:
        return []
    n = len(m)
    # kağıtta çizince sütunları tersten alınca tutuyor
    out = []
    for c in range(n):
        new_row = []
        r = n - 1
        while r >= 0:
            new_row.append(m[r][c])
            r -= 1
        out.append(new_row)
    return out