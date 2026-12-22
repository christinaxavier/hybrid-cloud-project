"""Runs commands on a server over SSH and manages the application container."""
from __future__ import annotations

import io
import json
import subprocess
import tarfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "sample_app"
IMAGE = "cirrus-sample"


class PipelineError(Exception):
    """A failure with a message meant for the person using the dashboard."""


def log(message: str) -> None:
    print(message, flush=True)


@dataclass
class Host:
    """A server the pipeline can reach over SSH."""
    ssh: list[str]      # full ssh command, up to and including the destination
    address: str        # where the application is served

    def run(self, script: str, data: bytes | None = None, capture: bool = False) -> str:
        """Run a bash script. `data`, when given, becomes the script's stdin."""
        if data is None:
            cmd, stdin = [*self.ssh, "bash -s"], script.encode()
        else:
            cmd, stdin = [*self.ssh, script], data
        result = subprocess.run(cmd, input=stdin, stdout=subprocess.PIPE if capture else None)
        if result.returncode == 255:
            raise PipelineError(f"Could not connect to {self.address} over SSH.")
        if result.returncode:
            raise PipelineError(f"A command failed on {self.address} (exit code {result.returncode}).")
        return (result.stdout or b"").decode()


def app_archive() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in sorted(APP_DIR.iterdir()):
            if path.is_file():
                tar.add(path, arcname=path.name)
    return buf.getvalue()


def build_image(host: Host, tag: str) -> None:
    """Build the Docker image on the server that will run it (no registry needed)."""
    log(f"Building {IMAGE}:{tag} on {host.address}")
    host.run("rm -rf ~/cirrus-src && mkdir ~/cirrus-src && tar -xz -C ~/cirrus-src",
             data=app_archive())
    host.run(f"set -e\nsudo docker build -t {IMAGE}:{tag} ~/cirrus-src </dev/null\n")


def run_docker(host: Host, tag: str, provider: str) -> None:
    log(f"Starting {IMAGE}:{tag} with Docker")
    host.run(f"""set -e
sudo docker rm -f cirrus-app >/dev/null 2>&1 || true
sudo docker run -d --name cirrus-app --restart unless-stopped --network host \\
  -e CIRRUS_PROVIDER={provider} -e CIRRUS_RUNTIME=docker -e CIRRUS_DEPLOY_ID={tag} \\
  {IMAGE}:{tag}
sudo docker image prune -f >/dev/null
""")


def check_http(address: str, tag: str, timeout: int = 90) -> str:
    """Wait until this deployment, not an older one, answers. Returns its URL."""
    url = f"http://{address}/"
    deadline, last = time.time() + timeout, "no response"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url + "health", timeout=5) as res:
                body = json.load(res)
            if body.get("deploy_id") == tag:
                log(f"Healthy: {body}")
                return url
            last = f"an older deployment ({body.get('deploy_id')}) answered"
        except (OSError, ValueError, urllib.error.URLError) as exc:
            last = str(exc)
        time.sleep(3)
    raise PipelineError(f"The app did not become healthy at {url} ({last}). "
                        "Check that a firewall rule allows port 80.")
