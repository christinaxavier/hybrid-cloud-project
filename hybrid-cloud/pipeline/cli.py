"""Commands run by the Jenkins pipeline.

    python -m pipeline.cli vm-up <virtualbox>    create or start the private VM
    python -m pipeline.cli vm-status <provider>  show the VM and its Docker version
    python -m pipeline.cli vm-destroy <provider> delete the VM
"""
from __future__ import annotations

import sys

from . import private
from .remote import PipelineError, log


def main(argv: list[str]) -> int:
    commands = {
        "vm-up": lambda p: log(f"VM ready at {private.vm_up(p).address}"),
        "vm-status": lambda p: private.connect(p).run(
            "hostname; nproc; free -m | head -2; df -h / | tail -1; docker --version"),
        "vm-destroy": lambda p: private.vagrant(p, "destroy", "-f"),
    }
    if len(argv) != 2 or argv[0] not in commands:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        commands[argv[0]](argv[1])
    except PipelineError as exc:
        log(f"CIRRUS_ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
