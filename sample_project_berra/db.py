import sqlite3


def find_user(name):
    conn = sqlite3.connect("shop.db")
    query = "SELECT * FROM users WHERE name = '" + name + "'"
    return conn.execute(query).fetchall()
