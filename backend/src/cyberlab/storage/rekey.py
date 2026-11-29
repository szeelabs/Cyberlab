"""Change the snapshot encryption key: ``cyberlab snapshots rekey``.

How to change the key without losing anything:

1. ``python -m cyberlab.storage.keygen`` makes a new key.
2. Set ``CYBERLAB_SNAPSHOT_ENCRYPTION_KEY`` to the new key and put the old one in
   ``CYBERLAB_SNAPSHOT_OLD_ENCRYPTION_KEYS``. Restart: everything still restores (old
   snapshots are read with the old key, new ones are written with the new key).
3. ``cyberlab snapshots rekey`` re-encrypts every snapshot still on an old key. Each one is
   decrypted, checked against the SHA-256 recorded when it was taken, encrypted with the new
   key, stored, then read back and checked again. Nothing is deleted.
4. When it reports nothing left on an old key, remove the old key from the settings.

It also encrypts snapshots taken before encryption was turned on (same storage, e.g.
``local`` → ``local+aes256gcm``), so turning encryption on later covers old snapshots too.
"""

from __future__ import annotations

import hashlib
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from cyberlab.db import Snapshot, record_audit
from cyberlab.storage import EncryptedSnapshotStore, StorageError

ACTOR = "system:rekey"
SUFFIX = "+aes256gcm"


@dataclass
class RekeyReport:
    rekeyed: list[str] = field(default_factory=list)
    encrypted: list[str] = field(default_factory=list)  # were stored without encryption
    current: list[str] = field(default_factory=list)  # already on the new key
    failed: list[tuple[str, str]] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failed


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def rekey(
    db: Session, store: EncryptedSnapshotStore, workdir: Path, *, dry_run: bool = False
) -> RekeyReport:
    from cyberlab.storage.crypto import DecryptionError, decrypt_file

    report = RekeyReport()
    inner = store.inner
    plain_name = inner.name
    workdir.mkdir(parents=True, exist_ok=True, mode=0o700)
    for snap in list(db.scalars(select(Snapshot).order_by(Snapshot.created_at))):
        if snap.store not in (store.name, plain_name):
            report.skipped.append((snap.id, f"in the {snap.store!r} store, not {store.name!r}"))
            continue
        was_plain = snap.store == plain_name
        with tempfile.TemporaryDirectory(dir=workdir) as d:
            raw, plain, check = Path(d, "raw"), Path(d, "plain"), Path(d, "check")
            try:
                inner.get(snap.storage_key, raw)
                if not was_plain and store.is_current(raw):
                    report.current.append(snap.id)
                    continue
                if was_plain:
                    raw.rename(plain)
                else:
                    decrypt_file(store.key_for(raw), raw, plain)
                if snap.sha256 and _sha256(plain) != snap.sha256:
                    raise StorageError("its contents don't match the checksum taken with it")
                if dry_run:
                    (report.encrypted if was_plain else report.rekeyed).append(snap.id)
                    continue
                store.put(snap.storage_key, plain)  # encrypts with the current key
                store.inner.get(snap.storage_key, raw)
                if not store.is_current(raw):
                    raise StorageError("the stored copy is still not on the new key")
                store.get(snap.storage_key, check)  # decrypts and authenticates it
                if _sha256(check) != _sha256(plain):
                    raise StorageError("the re-encrypted copy failed its check")
            except (StorageError, DecryptionError, OSError) as exc:
                report.failed.append((snap.id, str(exc)[:300]))
                continue
        if was_plain:
            snap.store = store.name
            report.encrypted.append(snap.id)
        else:
            report.rekeyed.append(snap.id)
        record_audit(
            db,
            actor=ACTOR,
            action="snapshot.rekey",
            target_type="snapshot",
            target_id=snap.id,
            detail={"wasEncrypted": not was_plain},
        )
        db.commit()
    return report
