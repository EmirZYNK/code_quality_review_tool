def fib(n):
    if n < 0:
        raise ValueError
    x, y = 0, 1
    i = 0
    while i < n:
        tmp = x + y
        x = y
        y = tmp
        i += 1
    return x