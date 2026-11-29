"""Changing the snapshot encryption key: old keys stay readable, rekey moves every snapshot."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from cyberlab.cli import main as cli
from cyberlab.config import Settings, get_settings
from cyberlab.db import AuditEvent, Snapshot
from cyberlab.execution import EnvState
from cyberlab.main import create_app
from cyberlab.storage import build_store
from cyberlab.storage.crypto import file_key_id, generate_key, key_id, parse_key
from cyberlab.storage.rekey import rekey

from .conftest import auth
from .test_environments_api import MINIMAL, YAML
from .test_snapshots import SnapshotProvider

A, B = generate_key(), generate_key()


@pytest.fixture
def base(settings, tmp_path):
    return settings.model_copy(update={"database_url": f"sqlite:///{tmp_path}/cyberlab.db"})


def with_keys(base, key=None, old=None):
    return base.model_copy(
        update={
            "snapshot_encryption_key": SecretStr(key) if key else None,
            "snapshot_old_encryption_keys": SecretStr(old) if old else None,
        }
    )


class Server:
    """One run of the server with some settings, sharing the database and snapshot folder."""

    def __init__(self, settings, provider):
        self.app = create_app(settings)
        self.app.state.provider = provider
        self.client = TestClient(self.app).__enter__()

    def close(self):
        self.client.__exit__(None, None, None)


@pytest.fixture
def provider():
    return SnapshotProvider()


def setup_env(server):
    c = server.client
    ws = c.post("/v1/workspaces", json={"name": "k"}, headers=auth()).json()["id"]
    c.put(f"/v1/workspaces/{ws}/manifest", content=MINIMAL, headers=YAML | auth())
    (e,) = c.post(f"/v1/workspaces/{ws}/environments", json={}, headers=auth()).json()[
        "environments"
    ]
    return ws, e["id"]


def take(server, ws, env_id, label):
    r = server.client.post(
        f"/v1/workspaces/{ws}/environments/{env_id}/snapshots",
        json={"label": label},
        headers=auth(),
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def restore(server, provider, ws, env_id, snap_id):
    provider.states["c0"] = EnvState.stopped
    provider.volume = b"something else"
    return server.client.post(
        f"/v1/workspaces/{ws}/environments/{env_id}/restore",
        json={"snapshotId": snap_id},
        headers=auth(),
    )


def stored(base, snap_id):
    with Server(base, SnapshotProvider()).app.state.db.new_session() as db:
        s = db.get(Snapshot, snap_id)
        return s.store, Path(base.snapshot_dir) / s.storage_key


def test_change_the_key_without_losing_a_snapshot(base, provider):
    # 1. no encryption yet, 2. key A, 3. new key B with A kept as an old key
    s = Server(with_keys(base), provider)
    ws, env_id = setup_env(s)
    provider.volume = b"plain one"
    plain = take(s, ws, env_id, "before encryption")
    s.close()

    s = Server(with_keys(base, A), provider)
    provider.volume = b"on key A"
    on_a = take(s, ws, env_id, "key A")
    s.close()

    s = Server(with_keys(base, B, old=A), provider)
    assert restore(s, provider, ws, env_id, on_a).status_code == 200  # old key still reads
    assert provider.volume == b"on key A"
    with s.app.state.db.new_session() as db:
        report = rekey(db, s.app.state.snapshot_store, Path(base.snapshot_dir) / ".tmp")
        assert report.ok and report.rekeyed == [on_a] and report.encrypted == [plain]
        assert [e.target_id for e in db.query(AuditEvent).filter_by(action="snapshot.rekey")]
        again = rekey(db, s.app.state.snapshot_store, Path(base.snapshot_dir) / ".tmp")
        assert sorted(again.current) == sorted([plain, on_a]) and not again.rekeyed
    s.close()

    for sid in (plain, on_a):
        store, path = stored(base, sid)
        assert store == "local+aes256gcm" and file_key_id(path) == key_id(parse_key(B))

    s = Server(with_keys(base, B), provider)  # old key removed: both still restore
    assert restore(s, provider, ws, env_id, plain).status_code == 200
    assert provider.volume == b"plain one"
    assert restore(s, provider, ws, env_id, on_a).status_code == 200
    assert provider.volume == b"on key A"
    s.close()


def test_dry_run_changes_nothing(base, provider):
    s = Server(with_keys(base, A), provider)
    ws, env_id = setup_env(s)
    sid = take(s, ws, env_id, "x")
    s.close()
    s = Server(with_keys(base, B, old=A), provider)
    with s.app.state.db.new_session() as db:
        r = rekey(db, s.app.state.snapshot_store, Path(base.snapshot_dir) / ".tmp", dry_run=True)
    assert r.rekeyed == [sid]
    assert file_key_id(stored(base, sid)[1]) == key_id(parse_key(A))
    s.close()


def test_failures_are_reported_and_leave_the_data_untouched(base, provider):
    s = Server(with_keys(base, A), provider)
    ws, env_id = setup_env(s)
    lost = take(s, ws, env_id, "old key forgotten")
    s.close()
    path = stored(base, lost)[1]
    before = path.read_bytes()

    s = Server(with_keys(base, B), provider)  # A not given: can't be read
    with s.app.state.db.new_session() as db:
        r = rekey(db, s.app.state.snapshot_store, Path(base.snapshot_dir) / ".tmp")
    assert not r.ok and r.failed[0][0] == lost and "different key" in r.failed[0][1]
    assert path.read_bytes() == before
    s.close()

    # a stored file that no longer matches its recorded checksum
    s = Server(with_keys(base, B, old=A), provider)
    with s.app.state.db.new_session() as db:
        db.get(Snapshot, lost).sha256 = "0" * 64
        db.commit()
        r = rekey(db, s.app.state.snapshot_store, Path(base.snapshot_dir) / ".tmp")
    assert r.failed and "checksum" in r.failed[0][1] and path.read_bytes() == before
    s.close()


def test_settings_and_build_store(base):
    with pytest.raises(ValueError, match="needs CYBERLAB_SNAPSHOT_ENCRYPTION_KEY"):
        Settings(snapshot_old_encryption_keys=SecretStr(A))
    with pytest.raises(ValueError, match="separated by commas"):
        Settings(snapshot_encryption_key=SecretStr(B), snapshot_old_encryption_keys="nope")
    store = build_store(with_keys(base, B, old=f"{A}, {generate_key()}"))
    assert len(store._old_keys) == 2


def test_cli(base, provider, monkeypatch, capsys):
    s = Server(with_keys(base, A), provider)
    ws, env_id = setup_env(s)
    take(s, ws, env_id, "x")
    s.close()
    env = {
        "CYBERLAB_DATABASE_URL": base.database_url,
        "CYBERLAB_SNAPSHOT_DIR": str(base.snapshot_dir),
        "CYBERLAB_SNAPSHOT_ENCRYPTION_KEY": B,
        "CYBERLAB_SNAPSHOT_OLD_ENCRYPTION_KEYS": A,
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    try:
        assert cli(["snapshots", "rekey", "--dry-run"]) == 0
        assert "to do, re-encrypted with the new key: 1" in capsys.readouterr().out
        assert cli(["snapshots", "rekey"]) == 0
        out = capsys.readouterr().out
        assert "re-encrypted with the new key: 1" in out and "remove the old key" in out
        monkeypatch.delenv("CYBERLAB_SNAPSHOT_ENCRYPTION_KEY")
        monkeypatch.delenv("CYBERLAB_SNAPSHOT_OLD_ENCRYPTION_KEYS")
        get_settings.cache_clear()
        assert cli(["snapshots", "rekey"]) == 2
        assert "encryption is off" in capsys.readouterr().err
    finally:
        get_settings.cache_clear()
