"""Record the SR Linux lab nodes' NETCONF host keys in the lab's `known_hosts` file.

Runs inside the Nautobot container after `invoke lab-up`. The lab devices verify NETCONF host keys against this file
(`lab/connection_options.yml`). Like `ssh-keyscan`, it trusts the key each node presents now, which is
acceptable only because the nodes were just deployed on an isolated lab network.
"""

from pathlib import Path

import paramiko

NODES = {"srl1": "172.24.24.11", "srl2": "172.24.24.12"}
NETCONF_PORT = 830
KNOWN_HOSTS = Path(__file__).resolve().parent.parent / "lab" / "clab-gcyang" / "known_hosts"


def _host_key(host: str) -> paramiko.PKey:
    transport = paramiko.Transport((host, NETCONF_PORT))
    try:
        transport.start_client(timeout=15)
        return transport.get_remote_server_key()
    finally:
        transport.close()


def _main():
    lines = []
    for node, host in NODES.items():
        key = _host_key(host)
        lines.append(f"[{host}]:{NETCONF_PORT} {key.get_name()} {key.get_base64()}")
        print(f"{node} ({host}): {key.get_name()} {key.fingerprint}")
    KNOWN_HOSTS.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {KNOWN_HOSTS}.")


if __name__ == "__main__":
    _main()
