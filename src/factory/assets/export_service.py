"""Synthetic service. Persist receipts and results together in the guest's private SQLite store."""

import csv
import io
import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class Identity:
    tenant: str
    user: str


class Exports:
    def __init__(self, rows, clock, select, database):
        self.rows, self.clock, self.select = rows, clock, select
        self.allowed = set()
        self.db = sqlite3.connect(database)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs(
                id INTEGER PRIMARY KEY, tenant TEXT, owner TEXT, request_key TEXT, columns TEXT,
                expires INTEGER, content TEXT, UNIQUE(tenant,owner,request_key)
            );
            CREATE TABLE IF NOT EXISTS attempts(job INTEGER, ts INTEGER, retry INTEGER);
        """)

    def _authorize(self, user):
        if user not in self.allowed:
            raise PermissionError

    def request(self, user, key, columns="id,status"):
        self._authorize(user)
        if columns != "id,status":
            raise ValueError("unsupported columns or conflicting parameters")
        params = (user.tenant, user.user, key)
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO jobs(tenant, owner, request_key, columns) VALUES(?,?,?,?)",
                (*params, columns),
            )
            return self.db.execute(
                "SELECT id FROM jobs WHERE tenant=? AND owner=? AND request_key=?", params
            ).fetchone()[0]

    def publish(self, job):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            receipt = self.db.execute(
                "SELECT tenant,owner,expires FROM jobs WHERE id=?", (job,)
            ).fetchone()
            if not receipt:
                raise KeyError("unknown export")
            tenant, owner, expires = receipt
            self._authorize(Identity(tenant, owner))
            # Expiry remains a tombstone even after the CSV has been erased.
            self.db.execute(
                "INSERT INTO attempts VALUES (?,?,?)", (job, self.clock(), expires is not None)
            )
            if expires is not None:
                return
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(["id", "status"])
            for index, row in enumerate(self.select(self.rows, tenant)):
                if index >= 10000:
                    raise ValueError("10,000 row limit")
                writer.writerow([row["id"], row["status"]])
            self.db.execute(
                "UPDATE jobs SET expires=?,content=? WHERE id=?",
                (self.clock() + 900, output.getvalue(), job),
            )

    def _get(self, user, job):
        self._authorize(user)
        row = self.db.execute(
            "SELECT expires,content FROM jobs WHERE id=? AND tenant=? AND owner=?",
            (job, user.tenant, user.user),
        ).fetchone()
        if not row or (row[0] is not None and row[0] <= self.clock()):
            raise KeyError("unknown export")
        return row[1]

    def status(self, user, job):
        return "ready" if self._get(user, job) is not None else "queued"

    def download(self, user, job):
        result = self._get(user, job)
        if result is None:
            raise KeyError("unknown export")
        return result

    def cleanup(self):
        with self.db:
            self.db.execute("UPDATE jobs SET content=NULL WHERE expires<=?", (self.clock(),))
