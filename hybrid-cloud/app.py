"""Cirrus - hybrid cloud console (Phase 1: interface + simulated deployments).

Later phases replace the simulated parts:
  * /api/deploy        -> triggers the Jenkins pipeline (Phase 5)
  * firewall rules     -> applied with UFW / AWS Security Groups (Phase 4)
"""
from __future__ import annotations

import ipaddress
import json
import threading
import time
import uuid
from pathlib import Path

from flask import Flask, jsonify, render_template, request

BASE = Path(__file__).parent
DATA_FILE = BASE / "data.json"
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
STAGES = ["Selection received", "Build", "Tests", "Docker image", "Deploy", "Status check"]
STEP_SECONDS = 1.1  # simulated time per stage (Phase 1 only)

DEFAULT_RULES = [
    {"id": "r-http", "name": "Web traffic", "port": 80, "protocol": "tcp",
     "source": "0.0.0.0/0", "action": "allow", "scope": "both"},
    {"id": "r-https", "name": "Secure web traffic", "port": 443, "protocol": "tcp",
     "source": "0.0.0.0/0", "action": "allow", "scope": "both"},
    # Replace with your own public IP (x.x.x.x/32) in Phase 4.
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


# ---------- validation ----------
def clean_rule(payload: dict) -> tuple[dict | None, str | None]:
    name = str(payload.get("name", "")).strip()
    if not name or len(name) > 40:
        return None, "Give the rule a name (up to 40 characters)."
    try:
        port = int(payload.get("port"))
    except (TypeError, ValueError):
        return None, "Port must be a number."
    if not 1 <= port <= 65535:
        return None, "Port must be between 1 and 65535."
    protocol = str(payload.get("protocol", "tcp")).lower()
    if protocol not in ("tcp", "udp"):
        return None, "Protocol must be TCP or UDP."
    try:
        source = str(ipaddress.ip_network(str(payload.get("source", "")).strip(), strict=False))
    except ValueError:
        return None, "Source must be an IP or CIDR range, e.g. 203.0.113.7/32."
    action = str(payload.get("action", "allow")).lower()
    if action not in ("allow", "deny"):
        return None, "Action must be allow or deny."
    scope = str(payload.get("scope", "both")).lower()
    if scope not in ("private", "public", "both"):
        return None, "Scope must be private, public or both."
    return {"name": name, "port": port, "protocol": protocol,
            "source": source, "action": action, "scope": scope}, None


def ufw_commands(rules: list[dict]) -> list[str]:
    out = []
    for r in rules:
        if r["scope"] == "public":
            continue
        if r["source"] in ("0.0.0.0/0", "::/0"):
            out.append(f"sudo ufw {r['action']} {r['port']}/{r['protocol']}")
        else:
            out.append(f"sudo ufw {r['action']} from {r['source']} to any port {r['port']} proto {r['protocol']}")
    return out


# ---------- deployments (simulated) ----------
def render_deployment(d: dict) -> dict:
    elapsed = time.time() - d["started"]
    done = min(len(STAGES), int(elapsed // STEP_SECONDS))
    stages = []
    for i, label in enumerate(STAGES):
        state = "done" if i < done else ("active" if i == done else "pending")
        stages.append({"label": label, "state": state})
    status = "success" if done >= len(STAGES) else "running"
    return {"id": d["id"], "target": d["target"], "provider": d["provider"],
            "label": d["label"], "started": d["started"], "status": status,
            "stages": stages, "simulated": True}


# ---------- routes ----------
@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/config")
def config():
    return jsonify({"providers": PROVIDERS, "stages": STAGES})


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
    return jsonify({"ip": request.remote_addr})


@app.post("/api/deploy")
def deploy():
    body = request.get_json(silent=True) or {}
    target, provider = body.get("target"), body.get("provider")
    options = {p["id"]: p["label"] for p in PROVIDERS.get(target, [])}
    if provider not in options:
        return jsonify({"error": "Choose a valid environment and provider."}), 400
    record = {"id": uuid.uuid4().hex[:8], "target": target, "provider": provider,
              "label": options[provider], "started": time.time()}
    with LOCK:
        data = load()
        data["deployments"] = ([record] + data["deployments"])[:15]
        save(data)
    return jsonify(render_deployment(record)), 202


@app.get("/api/deployments")
def deployments():
    with LOCK:
        items = load()["deployments"]
    return jsonify({"deployments": [render_deployment(d) for d in items]})


if __name__ == "__main__":
    app.run(debug=True, port=5000)
