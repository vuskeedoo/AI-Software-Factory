"""Local invitation, session and access audit operations in the shared transaction ledger."""

import hashlib
import json
import secrets
import time

from .budget import Conflict


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def new_id():
    return secrets.token_hex(12)


def viewing_deadline(now: int, hours: int) -> int:
    return now + 3600 * hours


class Access:
    def invite(self, name, hours=24, *, operator=False, expires=None):
        if not name.strip() or len(name) > 64 or not 1 <= hours <= 168:
            raise Conflict("Specify a guest and a window of 1–168 hours")
        now = int(time.time())
        redeem_until = now + 900
        end = viewing_deadline(now, hours)
        if expires is not None:
            if not end - 300 <= expires <= end:
                raise Conflict("Refresh the viewing window before confirming")
            end = expires
        uid, code = new_id(), secrets.token_urlsafe(24)
        with self.tx() as sql:
            sql(
                "INSERT INTO guests VALUES(?,?,?,?,?,NULL,0)",
                (uid, name, fingerprint(code), redeem_until, end),
            )
            if operator:
                sql("INSERT INTO owners VALUES (?)", (uid,))
            self.event(
                sql,
                "operator",
                "operator login issued" if operator else "invited",
                json.dumps(
                    {
                        "id": uid,
                        "scope": "operator" if operator else "replay",
                        "redeem_until": redeem_until,
                        "expires": end,
                    }
                ),
            )
        return {
            "id": uid,
            "name": name,
            "code": code,
            "redeem_until": redeem_until,
            "expires": end,
        }

    def redeem(self, name, code):
        session = secrets.token_urlsafe(32)
        with self.tx() as sql:
            now = int(time.time())
            sql("DELETE FROM attempts WHERE ts<=?", (now - 60,))
            if sql("SELECT COUNT(*) FROM attempts").scalar() >= 10:
                raise Conflict("Too many attempts")
            sql("INSERT INTO attempts VALUES (?)", (now,))
            ok = sql(
                "UPDATE guests SET session=?,code=NULL WHERE name=? AND code=? AND revoked=0 AND redeem_until>? AND expires>? RETURNING id",
                (fingerprint(session), name, fingerprint(code), now, now),
            ).scalar()
            self.event(sql, "operator", "redeemed" if ok else "denied", ok or "invalid invitation")
        if not ok:
            raise Conflict("Invalid or expired invitation")
        return session

    def denied(self, action, status):
        with self.tx() as sql:
            self.event(sql, "operator", "access denied", f"{status} {action}")

    def principal(self, session):
        with self.read_only() as sql:
            row = sql(
                "SELECT g.id, o.guest FROM guests g LEFT JOIN owners o ON o.guest=g.id WHERE g.session=? AND g.revoked=0 AND g.expires>?",
                (fingerprint(session), int(time.time())),
            ).first()
            if not row:
                return None
            return {"id": row[0], "role": "operator" if row[1] else "guest"}

    def visitors(self):
        with self.tx() as sql:
            return [
                dict(x)
                for x in sql(
                    "SELECT id,name,redeem_until,expires,revoked,session IS NOT NULL AS enrolled "
                    "FROM guests WHERE id NOT IN (SELECT guest FROM owners) ORDER BY rowid DESC"
                ).mappings()
            ]

    def revoke(self, uid):
        with self.tx() as sql:
            if not sql(
                "UPDATE guests SET revoked=1,session=NULL,code=NULL WHERE id=?", (uid,)
            ).rowcount:
                raise Conflict("Unknown visitor")
            self.event(sql, "operator", "guest revoked", uid)
