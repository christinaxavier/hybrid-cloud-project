import json

import pytest

import app as cirrus_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(cirrus_app, "DATA_FILE", tmp_path / "data.json")
    monkeypatch.delenv("JENKINS_URL", raising=False)
    return cirrus_app.app.test_client()


@pytest.fixture
def settings(monkeypatch):
    """Set the variables Jenkins passes to the pipeline."""
    def apply(provider="virtualbox", runtime="docker", tag="abc12345", rules=()):
        for key, value in {"PROVIDER": provider, "RUNTIME": runtime, "DEPLOY_ID": tag,
                           "RULES_JSON": json.dumps(list(rules))}.items():
            monkeypatch.setenv(key, value)
    return apply


def make_rule(**changes):
    return {"name": "Web", "port": 80, "protocol": "tcp", "source": "0.0.0.0/0",
            "action": "allow", "scope": "both", **changes}
