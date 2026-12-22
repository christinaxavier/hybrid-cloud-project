"""Private cloud: a Vagrant-managed VM on this computer."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from .remote import ROOT, Host, PipelineError, log

STATE = Path.home() / ".cirrus"
VAGRANT_DIR = ROOT / "infra" / "vagrant"
VIRTUALBOX_IP = "192.168.56.10"


def vagrant_exe() -> str:
    exe = shutil.which("vagrant") or r"C:\Program Files\Vagrant\bin\vagrant.exe"
    if not Path(exe).exists():
        raise PipelineError("Vagrant is not installed.")
    return exe


def vagrant(provider: str, *args: str, capture: bool = False) -> str:
    # VM state lives outside the project so that Jenkins and the command line
    # share one VM, and each hypervisor keeps its own.
    dotfiles = STATE / f"vagrant-{provider}"
    dotfiles.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "VAGRANT_DOTFILE_PATH": str(dotfiles),
           "VAGRANT_DEFAULT_PROVIDER": provider}
    result = subprocess.run([vagrant_exe(), *args], cwd=VAGRANT_DIR, env=env,
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE if capture else None)
    if result.returncode:
        raise PipelineError(f"'vagrant {args[0]}' failed for {provider}. See the log above.")
    return (result.stdout or b"").decode()


def hyperv_installed() -> bool:
    return (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "vmms.exe").exists()


def preflight(provider: str) -> None:
    vagrant_exe()
    if provider == "hyperv" and not hyperv_installed():
        raise PipelineError("Hyper-V is not available on this computer. It needs Windows Pro, "
                            "Enterprise or Education with the Hyper-V feature turned on.")


def vm_up(provider: str) -> Host:
    preflight(provider)
    log(f"Making sure the {provider} VM is running (the first run downloads Ubuntu)")
    vagrant(provider, "up", "--provider", provider)
    return connect(provider)


def connect(provider: str) -> Host:
    config = vagrant(provider, "ssh-config", capture=True)
    path = STATE / f"ssh-{provider}.conf"
    path.write_text(config)
    if provider == "virtualbox":
        address = VIRTUALBOX_IP
    else:
        address = re.search(r"^\s*HostName\s+(\S+)", config, re.M).group(1)
    return Host(["ssh", "-F", str(path), "-o", "BatchMode=yes", "default"], address)
