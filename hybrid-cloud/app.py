"""Cirrus - hybrid cloud console.

Deployments and firewall changes are carried out by Jenkins (see Jenkinsfile).
When JENKINS_URL is not set, deployments are simulated and labelled as such.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

from cirrus import jenkins_client as jenkins
from cirrus.rules import clean_rule, ufw_commands

BASE = Path(__file__).parent
DATA_FILE = Path(os.environ.get("CIRRUS_DATA_FILE", BASE / "data.json"))
load_dotenv(BASE / ".env")
LOCK = threading.Lock()

app = Flask(__name__)

PROVIDERS = {
    "private": [
        {"id": "virtualbox", "label": "VirtualBox", "note": "Vagrant \u00b7 Ubuntu VM"},
        {"id": "hyperv", "label": "Hyper-V", "note": "Vagrant \u00b7 Windows Pro or Enterprise"},
    ],
    "public": [
        {"id": "ec2", "label": "AWS EC2", "note": "Virtual server \u00b7 Docker"},
        {"id": "lambda", "label": "AWS Lambda", "note": "Serverless function"},
    ],
}
RUNTIMES = [
    {"id": "docker", "label": "Docker"},
    {"id": "k3s", "label": "K3s (Kubernetes)"},
]
STAGES = jenkins.STAGES
STEP_SECONDS = 1.1  # simulated time per stage

DEFAULT_RULES = [
    {"id": "r-http", "name": "Web traffic", "port": 80, "protocol": "tcp",
     "source": "0.0.0.0/0", "action": "allow", "scope": "both"},
    {"id": "r-https", "name": "Secure web traffic", "port": 443, "protocol": "tcp",
     "source": "0.0.0.0/0", "action": "allow", "scope": "both"},
    # The pipeline always keeps SSH open for its own address as well.
    {"id": "r-ssh", "name": "Admin access", "port": 22, "protocol": "tcp",
     "source": "192.168.0.0/16", "action": "allow", "scope": "both"},
]


# ---------- storage ----------
def load() -> dict:
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text())
        except json.JSONDecodeError:
            pass
    return {"rules": [dict(r) for r in DEFAULT_RULES], "deployments": []}


def save(data: dict) -> None:
    tmp = DATA_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(DATA_FILE)


# ---------- deployments ----------
def hyperv_available() -> bool:
    """Hyper-V's management service only exists where the feature is installed."""
    if sys.platform != "win32":
        return False
    return (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "vmms.exe").exists()


def simulate(d: dict) -> dict:
    elapsed = time.time() - d["started"]
    done = min(len(STAGES), int(elapsed // STEP_SECONDS))
    stages = []
    for i, label in enumerate(STAGES):
        state = "done" if i < done else ("active" if i == done else "pending")
        stages.append({"label": label, "state": state})
    return {"status": "success" if done >= len(STAGES) else "running",
            "stages": stages, "message": "", "url": None, "log": None}


def view(d: dict) -> dict:
    """A stored deployment plus its current progress. Final results from
    Jenkins are kept in the record, so they survive Jenkins being offline."""
    if not d.get("jenkins"):
        progress = simulate(d)
    elif d.get("result"):
        progress = d["result"]
    else:
        try:
            progress = jenkins.progress(d["jenkins"])
        except jenkins.JenkinsError as exc:
            progress = {"status": "running", "message": str(exc), "url": None, "log": None,
                        "stages": [{"label": s, "state": "pending"} for s in STAGES]}
        if progress["status"] in ("success", "failed"):
            d["result"] = progress
    return {"id": d["id"], "target": d["target"], "provider": d["provider"],
            "runtime": d.get("runtime", "docker"), "label": d["label"], "started": d["started"],
            "simulated": not d.get("jenkins"), **progress}


def remember(records: list[dict]) -> None:
    """Save results found by view() without holding the lock during network calls."""
    found = {d["id"]: d for d in records if d.get("jenkins")}
    with LOCK:
        data = load()
        changed = False
        for stored in [*data["deployments"], data.get("firewall") or {}]:
            fresh = found.get(stored.get("id"))
            if fresh and fresh != stored:
                stored["jenkins"] = fresh["jenkins"]
                if fresh.get("result"):
                    stored["result"] = fresh["result"]
                changed = True
        if changed:
            save(data)


# ---------- routes ----------
@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/config")
def config():
    providers = {env: [dict(p) for p in items] for env, items in PROVIDERS.items()}
    if not hyperv_available():
        providers["private"][1]["warning"] = (
            "Hyper-V is not available on this computer. It needs Windows Pro, Enterprise or Education.")
    return jsonify({"providers": providers, "runtimes": RUNTIMES, "stages": STAGES,
                    "simulated": not jenkins.configured()})


@app.get("/api/rules")
def list_rules():
    with LOCK:
        rules = load()["rules"]
    return jsonify({"rules": rules, "ufw": ufw_commands(rules)})


@app.post("/api/rules")
def add_rule():
    rule, err = clean_rule(request.get_json(silent=True) or {})
    if err:
        return jsonify({"error": err}), 400
    rule["id"] = "r-" + uuid.uuid4().hex[:8]
    with LOCK:
        data = load()
        data["rules"].append(rule)
        save(data)
    return jsonify(rule), 201


@app.put("/api/rules/<rule_id>")
def update_rule(rule_id):
    rule, err = clean_rule(request.get_json(silent=True) or {})
    if err:
        return jsonify({"error": err}), 400
    with LOCK:
        data = load()
        for i, existing in enumerate(data["rules"]):
            if existing["id"] == rule_id:
                rule["id"] = rule_id
                data["rules"][i] = rule
                save(data)
                return jsonify(rule)
    return jsonify({"error": "Rule not found."}), 404


@app.delete("/api/rules/<rule_id>")
def delete_rule(rule_id):
    with LOCK:
        data = load()
        kept = [r for r in data["rules"] if r["id"] != rule_id]
        if len(kept) == len(data["rules"]):
            return jsonify({"error": "Rule not found."}), 404
        data["rules"] = kept
        save(data)
    return "", 204


@app.get("/api/myip")
def my_ip():
    """This computer's public address, as AWS sees it."""
    try:
        res = requests.get("https://checkip.amazonaws.com", timeout=5)
        res.raise_for_status()
    except requests.RequestException:
        return jsonify({"error": "Could not look up your public IP address."}), 502
    return jsonify({"ip": res.text.strip()})


@app.post("/api/deploy")
def deploy():
    body = request.get_json(silent=True) or {}
    target, provider = body.get("target"), body.get("provider")
    options = {p["id"]: p["label"] for p in PROVIDERS.get(str(target), [])}
    if provider not in options:
        return jsonify({"error": "Choose a valid environment and provider."}), 400
    runtime = body.get("runtime", "docker") if target == "private" else "docker"
    if runtime not in [r["id"] for r in RUNTIMES]:
        return jsonify({"error": "Choose a valid runtime."}), 400
    record = {"id": uuid.uuid4().hex[:8], "target": target, "provider": provider,
              "runtime": runtime, "label": options[provider], "started": time.time()}
    if jenkins.configured():
        with LOCK:
            rules = load()["rules"]
        try:
            record["jenkins"] = jenkins.start("cirrus-deploy", {
                "PROVIDER": provider, "RUNTIME": runtime,
                "DEPLOY_ID": record["id"], "RULES_JSON": json.dumps(rules)})
        except jenkins.JenkinsError as exc:
            return jsonify({"error": str(exc)}), 502
    with LOCK:
        data = load()
        data["deployments"] = ([record] + data["deployments"])[:15]
        save(data)
    return jsonify(view(record)), 202


@app.get("/api/deployments")
def deployments():
    with LOCK:
        items = load()["deployments"]
    views = [view(d) for d in items]
    remember(items)
    return jsonify({"deployments": views})


@app.post("/api/firewall/apply")
def apply_firewall():
    provider = (request.get_json(silent=True) or {}).get("provider")
    labels = {"virtualbox": "VirtualBox", "hyperv": "Hyper-V", "ec2": "AWS EC2"}
    if provider not in labels:
        return jsonify({"error": "Firewall rules apply to a server. Choose VirtualBox, Hyper-V or EC2."}), 400
    if not jenkins.configured():
        return jsonify({"error": "Connect Jenkins to apply rules. They are saved here until then."}), 409
    with LOCK:
        rules = load()["rules"]
    record = {"id": uuid.uuid4().hex[:8], "target": "firewall", "provider": provider,
              "label": labels[provider], "started": time.time()}
    try:
        record["jenkins"] = jenkins.start("cirrus-firewall", {
            "PROVIDER": provider, "DEPLOY_ID": record["id"], "RULES_JSON": json.dumps(rules)})
    except jenkins.JenkinsError as exc:
        return jsonify({"error": str(exc)}), 502
    with LOCK:
        data = load()
        data["firewall"] = record
        save(data)
    return jsonify(view(record)), 202


@app.get("/api/firewall/status")
def firewall_status():
    with LOCK:
        record = load().get("firewall")
    if not record:
        return jsonify({"last": None})
    current = view(record)
    remember([record])
    return jsonify({"last": current})


if __name__ == "__main__":
    app.run(debug=os.environ.get("CIRRUS_DEBUG") == "1", port=5000)
