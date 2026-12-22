"""Commands run by the Jenkins pipeline.

Deployment stages (settings come from Jenkins as environment variables):
    python -m pipeline.cli select | image | deploy | verify | firewall

Managing the private VM by hand (provider: virtualbox or hyperv):
    python -m pipeline.cli vm-up | vm-status | vm-destroy <provider>
"""
from __future__ import annotations

import os
import re
import sys

from . import ec2, firewall, k3s, private, serverless
from .remote import PipelineError, build_image, check_http, log, run_docker

TARGETS = {"virtualbox": "private", "hyperv": "private", "ec2": "public", "lambda": "public"}


class Settings:
    """The user's selection. Checked strictly: values end up in commands."""

    def __init__(self) -> None:
        env = os.environ
        self.provider = env.get("PROVIDER", "")
        self.runtime = env.get("RUNTIME") or "docker"
        self.tag = env.get("DEPLOY_ID", "")
        if self.provider not in TARGETS:
            raise PipelineError(f"Unknown provider '{self.provider}'.")
        if self.runtime not in ("docker", "k3s"):
            raise PipelineError(f"Unknown runtime '{self.runtime}'.")
        if self.runtime == "k3s" and TARGETS[self.provider] != "private":
            raise PipelineError("K3s is only available on the private cloud.")
        if not re.fullmatch(r"[a-z0-9]{1,32}", self.tag):
            raise PipelineError("The deployment ID is missing or malformed.")
        self.rules = firewall.parse_rules(env.get("RULES_JSON") or "[]")
        self.private = TARGETS[self.provider] == "private"

    def host(self):
        return private.connect(self.provider) if self.private else ec2.connect()


def select() -> None:
    s = Settings()
    log(f"Deployment {s.tag}: {TARGETS[s.provider]} cloud, {s.provider}, "
        f"{'serverless' if s.provider == 'lambda' else s.runtime}, {len(s.rules)} firewall rules")
    if s.private:
        private.preflight(s.provider)


def image() -> None:
    s = Settings()
    if s.private:
        host = private.vm_up(s.provider)
    else:
        firewall.apply_security_group(s.rules)  # also opens SSH for this computer
        host = ec2.connect()
        ec2.prepare(host)
    build_image(host, s.tag)


def deploy() -> None:
    s = Settings()
    if s.provider == "lambda":
        serverless.deploy()
        return
    host = s.host()
    if s.runtime == "k3s":
        k3s.deploy(host, s.tag, s.provider)
    else:
        if s.private:
            k3s.stop(host)
        run_docker(host, s.tag, s.provider)
    if s.private:
        firewall.apply_ufw(host, s.rules)


def verify() -> None:
    s = Settings()
    if s.provider == "lambda":
        serverless.verify(s.tag)
    else:
        log(f"CIRRUS_URL: {check_http(s.host().address, s.tag)}")


def apply_firewall() -> None:
    s = Settings()
    if s.provider == "lambda":
        raise PipelineError("Lambda has no ports, so firewall rules don't apply to it.")
    if s.private:
        firewall.apply_ufw(private.connect(s.provider), s.rules)
    else:
        firewall.apply_security_group(s.rules)


def vm_status(provider: str) -> None:
    private.connect(provider).run(
        "hostname; nproc; free -m | head -2; df -h / | tail -1; docker --version\n")


STAGE_COMMANDS = {"select": select, "image": image, "deploy": deploy,
                  "verify": verify, "firewall": apply_firewall}
VM_COMMANDS = {
    "vm-up": lambda p: log(f"VM ready at {private.vm_up(p).address}"),
    "vm-status": vm_status,
    "vm-destroy": lambda p: private.vagrant(p, "destroy", "-f"),
}


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 1 and argv[0] in STAGE_COMMANDS:
            STAGE_COMMANDS[argv[0]]()
        elif len(argv) == 2 and argv[0] in VM_COMMANDS and argv[1] in ("virtualbox", "hyperv"):
            VM_COMMANDS[argv[0]](argv[1])
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except PipelineError as exc:
        log(f"CIRRUS_ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
