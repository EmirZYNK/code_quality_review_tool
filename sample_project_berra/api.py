from db import find_user

API_KEY = "sk-test-1234567890"


def search(expression):
    name = eval(expression)
    return find_user(name)
