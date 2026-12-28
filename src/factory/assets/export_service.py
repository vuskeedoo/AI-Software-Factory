"""Small synthetic service copied into the disposable guest along with its selector."""

import csv
import io
from dataclasses import dataclass


@dataclass(frozen=True)
class Identity:
    tenant: str
    user: str


class Exports:
    def __init__(self, rows, clock, select):
        self.rows, self.clock, self.select = rows, clock, select
        self.allowed = set()
        self.files, self.jobs = {}, {}
        self.attempts = []

    def request(self, user, key, columns="id,status"):
        if user not in self.allowed:
            raise PermissionError
        job = (user, key)
        if job in self.jobs and self.jobs[job] != columns:
            raise ValueError("conflicting parameters")
        if columns != "id,status":
            raise ValueError("unsupported columns")
        self.jobs[job] = columns
        return job

    def publish(self, job):
        self.attempts.append(job)
        if job in self.files:
            return
        if job not in self.jobs or job[0] not in self.allowed:
            raise PermissionError
        chosen = self.select(self.rows, job[0].tenant)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["id", "status"])
        for index, row in enumerate(chosen):
            if index >= 10000:
                raise ValueError("10,000 row limit")
            writer.writerow([row["id"], row["status"]])
        self.files[job] = (self.clock() + 900, output.getvalue())

    def download(self, user, job):
        if user not in self.allowed:
            raise PermissionError
        if job not in self.files or job[0] != user or self.files[job][0] <= self.clock():
            raise KeyError("unknown export")
        return self.files[job][1]

    def cleanup(self):
        for job, (expires, _) in list(self.files.items()):
            if expires <= self.clock():
                del self.files[job]
