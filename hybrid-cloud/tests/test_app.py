import pytest
from conftest import make_rule

from cirrus import jenkins_client


def test_page_and_config(client):
    assert client.get("/").status_code == 200
    config = client.get("/api/config").get_json()
    assert config["simulated"] is True
    assert [p["id"] for p in config["providers"]["public"]] == ["ec2", "lambda"]


def test_rule_can_be_added_edited_and_deleted(client):
    made = client.post("/api/rules", json=make_rule(port=8080))
    assert made.status_code == 201
    url = f"/api/rules/{made.get_json()['id']}"
    assert client.put(url, json=make_rule(port=9090)).get_json()["port"] == 9090
    assert "sudo ufw allow 9090/tcp" in client.get("/api/rules").get_json()["ufw"]
    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 404


def test_deploy_is_simulated_without_jenkins(client):
    made = client.post("/api/deploy", json={"target": "private", "provider": "virtualbox"})
    assert made.status_code == 202
    assert made.get_json()["simulated"] is True


@pytest.mark.parametrize("body", [{}, {"target": "public", "provider": "virtualbox"},
                                  {"target": ["x"], "provider": "ec2"},
                                  {"target": "private", "provider": "virtualbox", "runtime": "podman"}])
def test_bad_selection_is_rejected(client, body):
    assert client.post("/api/deploy", json=body).status_code == 400


def test_deploy_reports_unreachable_jenkins_and_records_nothing(client, monkeypatch):
    monkeypatch.setenv("JENKINS_URL", "http://127.0.0.1:9")
    res = client.post("/api/deploy", json={"target": "public", "provider": "ec2"})
    assert res.status_code == 502 and "not reachable" in res.get_json()["error"]
    assert client.get("/api/deployments").get_json()["deployments"] == []


def test_final_result_is_remembered(client, monkeypatch):
    monkeypatch.setenv("JENKINS_URL", "http://jenkins.test")
    monkeypatch.setattr(jenkins_client, "start", lambda job, params: {"job": job, "queue": 1, "build": None})
    answer = {"status": "failed", "stages": [], "message": "boom", "url": None, "log": None}
    calls = []
    monkeypatch.setattr(jenkins_client, "progress", lambda ref: calls.append(1) or dict(answer))
    client.post("/api/deploy", json={"target": "public", "provider": "lambda"})
    client.get("/api/deployments")
    before = len(calls)
    assert client.get("/api/deployments").get_json()["deployments"][0]["message"] == "boom"
    assert len(calls) == before


def test_firewall_apply(client):
    assert client.post("/api/firewall/apply", json={"provider": "lambda"}).status_code == 400
    assert client.post("/api/firewall/apply", json={"provider": "ec2"}).status_code == 409
