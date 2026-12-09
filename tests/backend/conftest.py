"""Offline fixtures: no workspace, no Lakebase, no warehouse. Identity comes from the X-Forwarded-Email header."""
import pytest

from backend import data, identity, lakebase, notify, settings, warehouse, ws

ADMIN = "admin.person@example.com"
VIEWER = "viewer.person@example.com"


class NoWorkspace(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    settings.reset_for_tests(disable_lakebase=True, disable_warehouse=True, bootstrap_admins=(ADMIN,), local_user=None,
                             on_apps=True, refresh_job_id=None, warehouse_id=None, host=None)

    def no_ws():
        raise NoWorkspace("offline tests have no workspace")
    monkeypatch.setattr(ws, "client", no_ws)
    monkeypatch.setattr(identity, "_creator_cache", None)
    monkeypatch.setattr(notify, "_url_cache", None)
    monkeypatch.setattr(lakebase, "_last_error", None)
    data.mark_serving(None)
    warehouse.clear_cache()
    yield
    settings.reset_for_tests()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    import app as app_module
    return TestClient(app_module.app, raise_server_exceptions=False)


def as_user(email):
    return {"X-Forwarded-Email": email}
