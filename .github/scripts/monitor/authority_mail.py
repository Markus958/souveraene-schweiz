"""Public-original-only handoff from the hourly connected-mailbox check."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from config import REPO_ROOT
from url_identity import canonical_url

HANDOFF = REPO_ROOT / "data/monitor/state/authority_mail.json"
OFFICIAL_DOMAINS = ("admin.ch", "parlament.ch", "finma.ch", "snb.ch", "europa.eu", "efk.admin.ch")


def _time(value):
    t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("authority handoff timestamp requires timezone")
    return t.astimezone(timezone.utc)


def load_handoff(path=HANDOFF, now=None):
    now = now or datetime.now(timezone.utc)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 1 or not isinstance(payload.get("findings"), list):
        raise ValueError("invalid authority handoff schema")
    checked = _time(payload["checked_at"])
    last_success = _time(payload["last_successful_check_at"])
    if checked > now or last_success > checked:
        raise ValueError("invalid authority check chronology")
    revision = str(payload.get("revision") or "")
    if not revision or len(revision) > 80:
        raise ValueError("missing authority handoff revision")
    stale = payload.get("status") != "success" or (now-last_success).total_seconds() > 2*3600
    records, seen = [], set()
    for row in payload["findings"]:
        if not isinstance(row, dict) or set(row) - {"url", "title", "summary", "published_at", "updated_at", "source_id"}:
            raise ValueError("unexpected authority handoff fields")
        url = row["url"]
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443) or not any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS):
            raise ValueError("not an official HTTPS source")
        if canonical_url(url) != url:
            raise ValueError("noncanonical authority URL")
        if url in seen:
            raise ValueError("duplicate authority URL")
        seen.add(url)
        for key, limit in (("title", 300), ("summary", 700), ("source_id", 80)):
            if not isinstance(row.get(key), str) or not row[key].strip() or len(row[key]) > limit:
                raise ValueError("invalid authority handoff " + key)
        pub = _time(row["published_at"])
        if pub > now:
            raise ValueError("future authority publication date")
        if row.get("updated_at"):
            upd = _time(row["updated_at"])
            if upd < pub or upd > now:
                raise ValueError("invalid update timestamp")
        records.append(row)
    return records, {
        "handoff_revision": revision,
        "last_successful_gmail_fetch_at": last_success.isoformat(),
        "feed_age_seconds": int((now-last_success).total_seconds()),
        "feed_stale": stale,
        "stale_after_seconds": 7200,
    }
