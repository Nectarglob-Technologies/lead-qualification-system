"""crm_check, dataverse_setup and dataverse_seed: previews change nothing, refusals are clear."""

import pytest
from tests.crm.conftest import make_settings
from tests.crm.fake_dataverse import FakeDataverse, StaticTokens


@pytest.fixture
def wire(monkeypatch):
    """Point the scripts at an in-memory Dataverse with the given settings."""

    def _wire(server=None, **overrides):
        import app.core.config
        import app.integrations.crm.dataverse as dv

        settings = make_settings(**overrides)
        server = server or FakeDataverse()
        real = dv.DataverseClient

        def fake_client(_settings, **_):
            return real(
                settings.dataverse_url, StaticTokens(), transport=server, sleep=lambda s: None
            )

        monkeypatch.setattr(app.core.config, "get_settings", lambda: settings)
        monkeypatch.setattr(dv, "build_client", fake_client)
        return server

    return _wire


def run(script, *args):
    import importlib

    return importlib.import_module(f"scripts.{script}").main(list(args))


def test_crm_check_without_crm(wire, capsys):
    wire(crm_provider="none")
    assert run("crm_check") == 0
    assert "file imports only" in capsys.readouterr().out


def test_crm_check_refuses_write_back(wire, capsys):
    wire(crm_write_back_enabled=True)
    assert run("crm_check") == 1
    assert "CRM_WRITE_BACK_ENABLED" in capsys.readouterr().out


def test_full_sandbox_flow(wire, capsys):
    server = wire()
    assert run("crm_check") == 1  # tables not created yet
    assert "dataverse_setup" in capsys.readouterr().out

    assert run("dataverse_setup") == 0  # preview
    assert server.writes() == [] and "Preview only" in capsys.readouterr().out
    assert run("dataverse_setup", "--apply") == 0
    assert run("dataverse_setup") == 0
    assert "Nothing to create" in capsys.readouterr().out

    writes = len(server.writes())
    assert run("dataverse_seed") == 0  # preview
    assert len(server.writes()) == writes
    assert run("dataverse_seed", "--apply") == 0
    capsys.readouterr()

    assert run("crm_check", "--validate") == 0
    out = capsys.readouterr().out
    assert "would be imported  53" in out and "would be rejected  1" in out
    assert "Nothing was saved" in out

    writes = len(server.writes())
    assert run("dataverse_seed", "--cleanup") == 0  # preview
    assert len(server.writes()) == writes
    assert run("dataverse_seed", "--cleanup", "--apply") == 0
    assert server.rows["yp_enquiry"] == {}


def test_seed_refused_without_the_sandbox_switch(wire, capsys):
    server = wire(dataverse_test_data_allowed=False)
    assert run("dataverse_seed", "--apply") == 1
    assert "DATAVERSE_TEST_DATA_ALLOWED" in capsys.readouterr().out
    assert server.calls == []  # not even a login


def test_setup_needs_dataverse(wire, capsys):
    wire(crm_provider="fake")
    assert run("dataverse_setup", "--apply") == 1
    assert "CRM_PROVIDER=dataverse" in capsys.readouterr().out
