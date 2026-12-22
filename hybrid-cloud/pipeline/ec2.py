"""Public cloud: the EC2 server created by infra/aws/cirrus-stack.yaml."""
from __future__ import annotations

import os
import urllib.request
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from .remote import ROOT, Host, PipelineError, log


def region() -> str:
    return os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"


def client(service: str):
    return boto3.client(service, region_name=region())


def public_ip() -> str:
    with urllib.request.urlopen("https://checkip.amazonaws.com", timeout=10) as res:
        return res.read().decode().strip()


def find_server() -> dict:
    try:
        pages = client("ec2").describe_instances(Filters=[
            {"Name": "tag:Project", "Values": ["cirrus"]},
            {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]},
        ])
    except (BotoCoreError, ClientError) as exc:
        raise PipelineError(f"AWS refused the request: {exc}") from exc
    found = [i for r in pages["Reservations"] for i in r["Instances"]]
    if not found:
        raise PipelineError(f"No Cirrus EC2 server exists in {region()}. Create the CloudFormation stack first.")
    server = found[0]
    if server["State"]["Name"] != "running" or not server.get("PublicIpAddress"):
        raise PipelineError(f"The EC2 server is {server['State']['Name']}. Start it in the AWS console, then try again.")
    return server


def connect() -> Host:
    """Reach the server over SSH using the key file named by EC2_SSH_KEY."""
    key = os.environ.get("EC2_SSH_KEY", "")
    if not Path(key).is_file():
        raise PipelineError("The EC2 SSH key is missing. Add the 'cirrus-ec2-ssh' credential in Jenkins.")
    address = find_server()["PublicIpAddress"]
    known = Path.home() / ".cirrus" / "known_hosts"
    known.parent.mkdir(exist_ok=True)
    return Host(["ssh", "-i", key, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
                 "-o", "ConnectTimeout=20", "-o", "StrictHostKeyChecking=accept-new",
                 "-o", f'UserKnownHostsFile="{known.as_posix()}"', f"ubuntu@{address}"], address)


def prepare(host: Host) -> None:
    """Install Docker on first use."""
    log("Preparing the EC2 server")
    host.run("cloud-init status --wait >/dev/null || true", data=b"")
    script = (ROOT / "infra" / "vagrant" / "bootstrap.sh").read_bytes().replace(b"\r\n", b"\n")
    host.run("sudo bash -s", data=script)
