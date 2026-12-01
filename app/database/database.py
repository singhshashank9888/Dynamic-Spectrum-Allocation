import sqlite3


class Database:
    def __init__(self, filename="cognishield.db"):
        self.filename = filename

    def connect(self):
        return sqlite3.connect(self.filename)
