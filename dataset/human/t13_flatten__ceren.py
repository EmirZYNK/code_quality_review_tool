def flatten(nested):
    res = []
    for x in nested:
        if type(x) == list:
            for y in flatten(x):
                res.append(y)
        else:
            res.append(x)
    return res