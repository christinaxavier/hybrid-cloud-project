"""Applies the dashboard's firewall rules to a server."""
from __future__ import annotations

import json

from botocore.exceptions import BotoCoreError, ClientError

from cirrus.rules import clean_rule, sg_permissions, ufw_commands

from . import ec2
from .remote import Host, PipelineError, log


def parse_rules(text: str) -> list[dict]:
    """Validate again: these rules turn into root commands on a server."""
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise PipelineError("The firewall rules are not valid JSON.") from exc
    if not isinstance(raw, list):
        raise PipelineError("The firewall rules must be a list.")
    rules = []
    for item in raw:
        rule, error = clean_rule(item if isinstance(item, dict) else {})
        if error:
            raise PipelineError(f"Firewall rule {item.get('name') if isinstance(item, dict) else item!r}: {error}")
        rules.append(rule)
    return rules


def ufw_script(rules: list[dict]) -> str:
    return "\n".join([
        "set -e",
        # Keep SSH open for the machine running this pipeline.
        "admin=${SSH_CONNECTION%% *}",
        "sudo ufw --force reset >/dev/null",
        "sudo ufw default deny incoming >/dev/null",
        "sudo ufw default allow outgoing >/dev/null",
        'sudo ufw allow from "$admin" to any port 22 proto tcp comment cirrus-admin',
        *ufw_commands(rules),
        "sudo ufw --force enable",
        "sudo ufw status verbose",
    ]) + "\n"


def apply_ufw(host: Host, rules: list[dict]) -> None:
    log(f"Applying UFW rules on {host.address}")
    host.run(ufw_script(rules))


def _flatten(permissions: list[dict]) -> set[tuple]:
    out = set()
    for p in permissions:
        base = (p["IpProtocol"], p.get("FromPort", -1), p.get("ToPort", -1))
        out |= {(*base, r["CidrIp"]) for r in p.get("IpRanges", [])}
        out |= {(*base, r["CidrIpv6"]) for r in p.get("Ipv6Ranges", [])}
    return out


def _permission(entry: tuple) -> dict:
    protocol, start, end, source = entry
    out = {"IpProtocol": protocol}
    if protocol != "-1":
        out |= {"FromPort": start, "ToPort": end}
    if ":" in source:
        out["Ipv6Ranges"] = [{"CidrIpv6": source}]
    else:
        out["IpRanges"] = [{"CidrIp": source}]
    return out


def apply_security_group(rules: list[dict]) -> None:
    """Make the EC2 server's Security Group match the rules exactly."""
    server = ec2.find_server()
    group_id = server["SecurityGroups"][0]["GroupId"]
    api = ec2.client("ec2")
    try:
        group = api.describe_security_groups(GroupIds=[group_id])["SecurityGroups"][0]
        have, want = _flatten(group["IpPermissions"]), sg_permissions(rules, ec2.public_ip())
        # Add before removing, so access is never interrupted.
        if want - have:
            api.authorize_security_group_ingress(
                GroupId=group_id, IpPermissions=[_permission(e) for e in sorted(want - have)])
        if have - want:
            api.revoke_security_group_ingress(
                GroupId=group_id, IpPermissions=[_permission(e) for e in sorted(have - want)])
    except (BotoCoreError, ClientError) as exc:
        raise PipelineError(f"AWS refused the firewall change: {exc}") from exc
    for protocol, start, _, source in sorted(want):
        log(f"  allow {protocol}/{start} from {source}")
    log(f"Security Group {group_id}: {len(want - have)} added, {len(have - want)} removed")
