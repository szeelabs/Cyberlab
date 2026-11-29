"""Storage limits: /workspace is measured and a machine far over its storageGiB is stopped."""

import pytest
from fastapi.testclient import TestClient

from cyberlab.db import AuditEvent, EnvironmentRecord
from cyberlab.diskwatch import GIB, check_once
from cyberlab.execution import ProviderError
from cyberlab.execution.docker import DockerAdapter, RunResult
from cyberlab.main import create_app, reap_now

from .conftest import auth
from .test_reaper import TrackingProvider, manifest, provision, state


class DiskProvider(TrackingProvider):
    def __init__(self):
        super().__init__()
        self.used: dict[str, int] = {}
        self.measured = 0

    def workspace_usage(self, ref):
        self.measured += 1
        if ref not in self.used:
            raise ProviderError("du failed")
        return self.used[ref]


@pytest.fixture
def app(settings):
    a = create_app(settings)
    a.state.provider = DiskProvider()
    return a


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def check(app):
    with app.state.db.new_session() as db:
        return check_once(db, app.state.provider)


def record(app, env_id):
    with app.state.db.new_session() as db:
        return db.get(EnvironmentRecord, env_id)


def audits(app, action):
    with app.state.db.new_session() as db:
        return db.query(AuditEvent).filter(AuditEvent.action == action).all()


def test_under_the_limit_is_recorded_and_shown(app, client):
    ws, env = provision(client, manifest())  # storageGiB: 2
    app.state.provider.used[env["resources"]["container"]] = GIB
    (c,) = check(app)
    assert c.action == "ok" and c.limit_bytes == 2 * GIB
    out = client.get(f"/v1/workspaces/{ws}/environments", headers=auth()).json()
    storage = out[0]["resources"]["storage"]
    assert storage["usedBytes"] == GIB and storage["limitBytes"] == 2 * GIB
    assert storage["over"] is False


def test_over_the_limit_warns_once_then_stops_past_the_grace(app, client):
    ws, env = provision(client, manifest())
    ref = env["resources"]["container"]
    app.state.provider.used[ref] = int(2.1 * GIB)  # over 2 GiB, inside the 10% grace
    assert check(app)[0].action == "warn"
    assert check(app)[0].action == "warn"
    assert len(audits(app, "environment.storage_warning")) == 1  # not every check
    assert "storage almost full" in record(app, env["id"]).last_error
    assert state(app, env["id"]) == "running"

    app.state.provider.used[ref] = int(2.5 * GIB)
    assert check(app)[0].action == "stop"
    assert state(app, env["id"]) == "stopped"
    rec = record(app, env["id"])
    assert "more than its 2.0 GiB limit" in rec.last_error
    (stop,) = audits(app, "environment.stop")
    assert stop.actor_subject == "system:storage" and stop.detail["reason"] == "storage"
    assert check(app) == []  # stopped machines are not measured


def test_back_under_the_limit_clears_the_warning(app, client):
    _, env = provision(client, manifest())
    ref = env["resources"]["container"]
    app.state.provider.used[ref] = int(2.1 * GIB)
    check(app)
    app.state.provider.used[ref] = GIB
    check(app)
    assert record(app, env["id"]).last_error is None


def test_a_failed_measurement_or_stop_never_breaks_the_check(app, client):
    _, env = provision(client, manifest())
    assert check(app) == []  # du failed: logged, skipped
    app.state.provider.used[env["resources"]["container"]] = 5 * GIB
    app.state.provider.fail = True  # stop fails
    (c,) = check(app)
    assert c.action == "warn" and "stopping failed" in record(app, env["id"]).last_error


def test_runs_from_the_reaper_loop_at_its_own_interval(app, client):
    provision(client, manifest())
    reap_now(app)
    reap_now(app)
    assert app.state.provider.measured == 1  # default: every 10 minutes
    app.state.settings = app.state.settings.model_copy(update={"storage_check_interval_seconds": 0})
    reap_now(app)
    assert app.state.provider.measured == 1  # 0 turns it off


def test_providers_without_measuring_are_skipped(settings):
    from .test_environments_api import FakeProvider

    a = create_app(settings)
    a.state.provider = FakeProvider()
    with a.state.db.new_session() as db:
        assert check_once(db, a.state.provider) == []


def test_docker_adapter_measures_inside_the_machine():
    calls = []

    def runner(args, timeout, input=None):
        calls.append(args)
        return RunResult(1, "2048\t/workspace\n", "du: cannot read 'x': Permission denied")

    d = DockerAdapter(runner=runner)
    assert d.workspace_usage("abc123def456") == 2048 * 1024  # a total despite one error
    assert calls[-1][-4:] == ["abc123def456", "du", "-sxk", "/workspace"]
    d = DockerAdapter(runner=lambda *a, **k: RunResult(126, "", "no such container"))
    with pytest.raises(ProviderError, match="could not measure"):
        d.workspace_usage("abc123def456")
