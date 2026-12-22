import csv

def average_by_group(path, group_col, value_col):
    toplam = {}
    adet = {}
    try:
        f = open(path, "r", encoding="utf-8")
    except:
        return {}

    with f:
        try:
            reader = csv.DictReader(f)
            for row in reader:
                k = row[group_col]
                v = float(row[value_col])
                toplam[k] = toplam.get(k, 0.0) + v
                adet[k] = adet.get(k, 0) + 1
        except:
            return {}

    ans = {}
    for k in toplam:
        ans[k] = toplam[k] / adet[k]
    return ans