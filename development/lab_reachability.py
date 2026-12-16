"""Report which SR Linux lab nodes answer on their gNMI and NETCONF ports.

Runs inside the Nautobot container (the same network path Nautobot uses). With `--wait`,
retries until every port answers or the timeout expires, and exits non-zero on timeout.
"""

import argparse
import socket
import sys
import time

NODES = {"srl1": "172.24.24.11", "srl2": "172.24.24.12"}
PORTS = {"gNMI": 57400, "NETCONF": 830}


def _answers(host, port):
    try:
        with socket.create_connection((host, port), timeout=3):
            return True
    except OSError:
        return False


def _check():
    return {node: {name: _answers(host, port) for name, port in PORTS.items()} for node, host in NODES.items()}


def _main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait", type=int, default=0, help="Seconds to wait for every port to answer.")
    args = parser.parse_args()

    deadline = time.monotonic() + args.wait
    while True:
        results = _check()
        ready = all(all(ports.values()) for ports in results.values())
        if ready or time.monotonic() >= deadline:
            break
        print("Waiting for lab nodes to answer on gNMI and NETCONF ...", flush=True)
        time.sleep(10)

    for node, ports in results.items():
        status = ", ".join(f"{name} {'up' if up else 'DOWN'}" for name, up in ports.items())
        print(f"{node} ({NODES[node]}): {status}")
    if args.wait and not ready:
        sys.exit(1)


if __name__ == "__main__":
    _main()
