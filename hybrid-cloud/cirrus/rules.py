"""Firewall rules: validation, and translation to UFW and AWS Security Groups."""
from __future__ import annotations

import ipaddress

EVERYONE = ("0.0.0.0/0", "::/0")
ADMIN = "cirrus-admin"  # marks the SSH rule that keeps the pipeline connected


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
        network = ipaddress.ip_network(str(payload.get("source", "")).strip(), strict=False)
    except ValueError:
        return None, "Source must be an IP or CIDR range, e.g. 203.0.113.7/32."
    action = str(payload.get("action", "allow")).lower()
    if action not in ("allow", "deny"):
        return None, "Action must be allow or deny."
    scope = str(payload.get("scope", "both")).lower()
    if scope not in ("private", "public", "both"):
        return None, "Scope must be private, public or both."
    # Anything broader than a /8 (or an IPv6 /16) counts as "everyone".
    if port == 22 and action == "allow" and network.prefixlen < (8 if network.version == 4 else 16):
        return None, "SSH can't be open to everyone. Use your own IP address, e.g. 203.0.113.7/32."
    if action == "deny" and scope != "private":
        return None, ("AWS Security Groups can't deny traffic; they block everything that isn't allowed. "
                      "Set this deny rule to private only.")
    return {"name": name, "port": port, "protocol": protocol,
            "source": str(network), "action": action, "scope": scope}, None


def ufw_commands(rules: list[dict]) -> list[str]:
    """UFW commands for the private server. UFW stops at the first matching
    rule, so deny rules go first."""
    out = []
    for r in sorted(rules, key=lambda r: r["action"] != "deny"):
        if r["scope"] == "public":
            continue
        if r["source"] in EVERYONE:
            out.append(f"sudo ufw {r['action']} {r['port']}/{r['protocol']}")
        else:
            out.append(f"sudo ufw {r['action']} from {r['source']} to any port {r['port']} proto {r['protocol']}")
    return out


def sg_permissions(rules: list[dict], admin_ip: str) -> set[tuple[str, int, int, str]]:
    """Security Group ingress entries: (protocol, from port, to port, source).
    SSH from admin_ip is always included so the pipeline can still deploy."""
    wanted = {("tcp", 22, 22, f"{admin_ip}/32")}
    for r in rules:
        if r["scope"] != "private" and r["action"] == "allow":
            wanted.add((r["protocol"], r["port"], r["port"], r["source"]))
    return wanted
