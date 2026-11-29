"""Storage limits: each machine's ``resources.storageGiB`` for its /workspace.

Docker volumes have no size limit of their own on most servers, so CyberLab measures them.
Every ``CYBERLAB_STORAGE_CHECK_INTERVAL_SECONDS`` (default 10 minutes) the reaper loop asks
each running machine how much its /workspace uses:

* above the limit: a **warning** on the machine ("delete some files");
* above the limit plus a grace of 10%: the machine is **stopped** (files are kept). Start
  it again to delete files; it is checked again at the next interval.

This is a measured limit, not a hard disk quota: a program can briefly write past it
between two checks. The server-wide disk is protected by the storage quota at creation.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from cyberlab.db import EnvironmentRecord, record_audit
from cyberlab.execution import EnvState, ProviderAdapter, ProviderError

log = logging.getLogger("cyberlab")
ACTOR = "system:storage"
GIB = 1024**3
GRACE = 1.10


@dataclass
class DiskCheck:
    environment_id: str
    name: str
    used_bytes: int
    limit_bytes: int
    action: str  # "ok" | "warn" | "stop"


def _gib(n: int) -> str:
    return f"{n / GIB:.1f} GiB"


def limit_bytes(rec: EnvironmentRecord) -> int | None:
    gib = ((rec.spec or {}).get("resources") or {}).get("storageGiB")
    return int(gib) * GIB if gib else None


def check_once(
    db: Session, provider: ProviderAdapter | None, now: datetime | None = None
) -> list[DiskCheck]:
    """Measure every running machine and act on its limit. Never raises for one machine."""
    measure = getattr(provider, "workspace_usage", None)
    if measure is None:
        return []
    now = now or datetime.now(UTC)
    out = []
    rows = db.scalars(
        select(EnvironmentRecord).where(EnvironmentRecord.state == EnvState.running.value)
    )
    for rec in list(rows):
        limit = limit_bytes(rec)
        if not rec.provider_ref or not limit:
            continue
        try:
            used = int(measure(rec.provider_ref))
        except ProviderError as exc:
            log.warning("could not measure the storage of %s: %s", rec.name, exc)
            continue
        before = (rec.resources or {}).get("storage") or {}
        action = "stop" if used > limit * GRACE else "warn" if used > limit else "ok"
        info = {
            "usedBytes": used,
            "limitBytes": limit,
            "checkedAt": now.isoformat(),
            "over": action != "ok",
        }
        rec.resources = {**(rec.resources or {}), "storage": info}  # reassign: JSON column
        if action == "warn":
            rec.last_error = (
                f"storage almost full: /workspace uses {_gib(used)} of its {_gib(limit)} "
                "limit. Delete some files, or it will be stopped"
            )
            if not before.get("over"):
                _audit(db, rec, "environment.storage_warning", used, limit)
        elif action == "stop":
            try:
                rec.state = provider.stop(rec.provider_ref).value
                rec.last_error = (
                    f"stopped: /workspace used {_gib(used)}, more than its {_gib(limit)} "
                    "limit. Start it and delete some files (or give it more storage in the "
                    "manifest)"
                )
            except ProviderError as exc:
                action = "warn"
                rec.last_error = f"storage over its limit, and stopping failed: {exc}"
            _audit(db, rec, "environment.stop", used, limit, reason="storage")
        elif before.get("over") and (rec.last_error or "").startswith("storage"):
            rec.last_error = None  # back under the limit
        db.commit()
        out.append(DiskCheck(rec.id, rec.name, used, limit, action))
    return out


def _audit(db, rec, action, used, limit, **extra) -> None:
    record_audit(
        db,
        actor=ACTOR,
        action=action,
        target_type="environment",
        target_id=rec.id,
        detail={"name": rec.name, "usedBytes": used, "limitBytes": limit, **extra},
    )
