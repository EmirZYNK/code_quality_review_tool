def merge_intervals(intervals):
    if len(intervals) == 0:
        return []
    arr = sorted(intervals)
    out = [[arr[0][0], arr[0][1]]]
    for item in arr[1:]:
        if item[0] <= out[-1][1]:
            if item[1] > out[-1][1]:
                out[-1][1] = item[1]
        else:
            out.append([item[0], item[1]])
    return out