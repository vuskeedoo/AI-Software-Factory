"""Localize timestamps at the presentation boundary. Storage and deadlines stay in UTC."""

import json
from datetime import datetime
from functools import cache
from zoneinfo import ZoneInfo, available_timezones

from .budget import Conflict

PACIFIC = "America/Los_Angeles"
DATE_FIELDS = {"updated", "ts", "redeem_until", "expires"}


@cache
def zones() -> tuple[str, ...]:
    return tuple(sorted(available_timezones()))


def time_zone(name: str) -> ZoneInfo:
    name = name.strip()
    if name.upper() in {"PT", "PST", "PDT"}:
        name = PACIFIC
    if name not in zones():
        raise Conflict("Choose an IANA time zone such as America/Los_Angeles or UTC")
    return ZoneInfo(name)


def stamp(instant: float | str, zone: ZoneInfo) -> str:
    if isinstance(instant, str):
        local = datetime.fromisoformat(instant).astimezone(zone)
    else:
        local = datetime.fromtimestamp(instant, zone)
    offset = local.strftime("%z")
    return f"{local:%Y-%m-%d %H:%M:%S %Z} (UTC{offset[:3]}:{offset[3:]})"


def invitation_detail(value):
    # Legacy events stored a plain ID. Only newer events have JSON deadlines.
    if isinstance(value, str) and value.lstrip().startswith("{"):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            pass
    return value


def readable(data, zone: ZoneInfo, *, keep_raw=False):
    """Localize CLI fields or add display labels alongside the original API fields."""
    if isinstance(data, list):
        return [readable(item, zone, keep_raw=keep_raw) for item in data]
    if not isinstance(data, dict):
        return data
    result = {}
    for key, value in data.items():
        if (key in DATE_FIELDS and type(value) in (int, float)) or (
            key == "trivy_db" and isinstance(value, str)
        ):
            if keep_raw:
                result[key] = value
            result[key + "_display" if keep_raw else key] = stamp(value, zone)
        else:
            invitation = data.get("kind") in ("operator login issued", "invited")
            if not keep_raw and key == "detail" and invitation:
                value = invitation_detail(value)
            result[key] = readable(value, zone, keep_raw=keep_raw)
    return result
