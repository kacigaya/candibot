"""Réseau du conteneur Podman système `gluetun` pour tout le processus."""

import os
import pwd
import subprocess
import sys
from pathlib import Path


def enter() -> None:
    sudo = ["/usr/bin/sudo", "-n"]
    try:
        network = subprocess.check_output(
            [
                *sudo,
                "/usr/bin/podman",
                "inspect",
                "--type",
                "container",
                "-f",
                "{{if .State.Running}}{{.NetworkSettings.SandboxKey}}{{end}}",
                "gluetun",
            ],
            text=True,
        ).strip()
        if not network.startswith("/run/netns/netns-"):
            raise SystemExit("Réseau Gluetun indisponible")
        if Path(network).samefile("/proc/self/ns/net"):
            return
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"Réseau Gluetun inaccessible : {exc}") from exc
    user = pwd.getpwuid(os.getuid()).pw_name
    os.execv(
        sudo[0],
        [
            *sudo,
            "/usr/bin/nsenter",
            f"--net={network}",
            "--",
            "/usr/sbin/runuser",
            "-u",
            user,
            "--",
            "/usr/bin/env",
            f"PATH={os.environ['PATH']}",
            sys.executable,
            *sys.argv,
        ],
    )
