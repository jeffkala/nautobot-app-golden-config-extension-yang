"""Lab integration tests; skipped unless GC_EXTENSION_YANG_LAB=1."""

from pathlib import Path

# containerlab's state directory for the lab: its CA signs each node's certificate, and `invoke lab-up` writes the
# nodes' NETCONF host keys next to it (development/lab_known_hosts.py).
LAB_STATE = Path(__file__).resolve().parents[3] / "lab" / "clab-gcyang"
GNMI_TRUST = {"ca_file": str(LAB_STATE / ".tls" / "ca" / "ca.pem")}
NETCONF_TRUST = {"known_hosts_file": str(LAB_STATE / "known_hosts")}
