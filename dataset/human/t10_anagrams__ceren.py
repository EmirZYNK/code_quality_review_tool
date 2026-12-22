def group_anagrams(words):
    d = {}
    for w in words:
        k = "".join(sorted(w))
        if k not in d:
            d[k] = []
        d[k].append(w)
    ans = []
    for k in d:
        ans.append(d[k])
    return ans