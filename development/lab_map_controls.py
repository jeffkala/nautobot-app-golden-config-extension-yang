"""Map catalog controls to YANG paths on the lab's srl2 node (SPEC Phase 1.5, step 3).

For each control in `lab/mapping/controls.yml`: apply its precondition, snapshot the config over gNMI (native
and OpenConfig origins), apply its CLI, snapshot again, diff, then revert srl2 to a checkpoint and confirm the
config matches the baseline. Results go to `lab/mapping/results/srlinux-<SRL_TAG>.yml` for review.

Runs in the Nautobot dev container through `invoke lab-map-controls`. It only ever talks to srl2.
"""

import json
import os
import re
import secrets
import sys
from pathlib import Path

import requests
import urllib3
import yaml
from pygnmi.client import gNMIclient
from yang_adapters.mapping import TreeChange, diff

LAB_HOST = "172.24.24.12"  # srl2 only: the mapping tool must never touch another device.
CHECKPOINT = "gcyang-mapping"
ROOT = Path(__file__).resolve().parent.parent / "lab" / "mapping"
ORIGINS = {"native": "/", "openconfig": "openconfig:/"}
SECRET_LEAVES = {"password", "secret-key", "key-value", "community", "authentication-password", "privacy-password"}
REDACTED = "REDACTED"
# Encrypted or hashed values (`$aes1$...`, `$y$...`) under any leaf name, such as a TLS profile `key`.
SECRET_VALUE = re.compile(r"\$[a-z0-9]{1,5}\$\S+")

# srl2 serves JSON-RPC with the lab's self-signed containerlab certificate.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


class MappingError(RuntimeError):
    """Raised when srl2 rejects a command or does not return to its baseline config."""


class Lab:
    """CLI over JSON-RPC (HTTPS) and config snapshots over gNMI, for srl2 only."""

    def __init__(self, username: str, password: str):
        """Store the lab credentials."""
        self.auth = (username, password)

    def cli(self, *commands: str) -> list:
        """Run CLI commands in one JSON-RPC session and return the results."""
        response = requests.post(
            f"https://{LAB_HOST}/jsonrpc",
            json={"jsonrpc": "2.0", "id": 1, "method": "cli", "params": {"commands": list(commands)}},
            auth=self.auth,
            verify=False,  # noqa: S501 -- lab node with a self-signed certificate
            timeout=120,
        ).json()
        if "error" in response:
            raise MappingError(response["error"]["message"])
        return response["result"]

    def commit(self, commands: list[str]) -> None:
        """Apply `set`/`delete` commands in a private candidate and commit them."""
        if commands:
            self.cli("enter candidate private", *commands, "commit now")

    def snapshot(self) -> dict[str, dict]:
        """Return the running config as RFC 7951 JSON, per gNMI origin."""
        result = {}
        with gNMIclient(
            target=(LAB_HOST, 57400), username=self.auth[0], password=self.auth[1], skip_verify=True
        ) as client:
            for origin, path in ORIGINS.items():
                notification = client.get(path=[path], datatype="config", encoding="json_ietf")["notification"][0]
                result[origin] = notification["update"][0]["val"] if notification.get("update") else {}
        return result


def _is_secret(name: str, value) -> bool:
    """Secret leaves hold scalars; SR Linux also has a `password` container (lockout and complexity policy)."""
    if isinstance(value, str) and SECRET_VALUE.fullmatch(value):
        return True
    return name.rpartition(":")[2] in SECRET_LEAVES and not isinstance(value, (dict, list))


def _redact(value):
    if isinstance(value, dict):
        return {key: REDACTED if _is_secret(key, item) else _redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def _record(change: TreeChange) -> dict:
    entry = {"path": change.path, "change": change.kind}
    name = change.path.rpartition("/")[2].partition("[")[0]
    for side in ("before", "after"):
        value = getattr(change, side)
        if value is not None:
            entry[side] = REDACTED if _is_secret(name, value) else _redact(value)
    return entry


class _Dumper(yaml.SafeDumper):
    """Double-quote every string, as the repository's yamllint config requires."""


def _represent_dict(dumper: yaml.SafeDumper, data: dict) -> yaml.MappingNode:
    """Leave keys plain; only values are double-quoted."""
    items = [
        (dumper.represent_scalar("tag:yaml.org,2002:str", key), dumper.represent_data(value))
        for key, value in data.items()
    ]
    return yaml.MappingNode("tag:yaml.org,2002:map", items, flow_style=False)


_Dumper.add_representer(str, lambda dumper, data: dumper.represent_scalar("tag:yaml.org,2002:str", data, style='"'))
_Dumper.add_representer(dict, _represent_dict)


def _dump(document: dict) -> str:
    return yaml.dump(json.loads(json.dumps(document)), Dumper=_Dumper, sort_keys=False, width=120)


def _fill(commands: list[str]) -> list[str]:
    return [command.replace("{secret}", "Gc" + secrets.token_hex(12)) for command in commands]


def _map_control(lab: Lab, control: dict, baseline: dict) -> dict:
    result = {"id": control["id"], "title": control["title"]}
    if control.get("na"):
        return {**result, "status": "not-applicable", "reason": control["na"]}
    result["cli"] = control["cli"]
    try:
        lab.commit(_fill(control.get("precondition", [])))
        before = lab.snapshot()
        lab.commit(_fill(control["cli"]))
        after = lab.snapshot()
    except MappingError as error:
        result.update(status="error", error=str(error))
    else:
        for origin in ORIGINS:
            result[origin] = [_record(change) for change in diff(before[origin], after[origin])]
        result["status"] = "mapped" if result["native"] or result["openconfig"] else "no-change"
    finally:
        lab.cli(f"tools system configuration checkpoint {CHECKPOINT} revert")
        if lab.snapshot() != baseline:
            raise MappingError(f"srl2 did not return to its baseline config after `{control['id']}`; stopping.")
    if control.get("notes"):
        result["notes"] = control["notes"]
    return result


def main() -> int:
    """Map every control and write the results file."""
    version = os.environ["SRL_TAG"]
    lab = Lab(os.environ["NAUTOBOT_YANG_LAB_USERNAME"], os.environ["NAUTOBOT_YANG_LAB_PASSWORD"])
    controls = yaml.safe_load((ROOT / "controls.yml").read_text(encoding="utf-8"))["controls"]
    only = set(sys.argv[1:])

    lab.cli(f"tools system configuration generate-checkpoint name {CHECKPOINT} comment gcyang-lab-mapping")
    try:
        baseline = lab.snapshot()
        results = []
        for control in controls:
            if only and control["id"] not in only:
                continue
            results.append(_map_control(lab, control, baseline))
            print(f"{results[-1]['status']:>15}  {control['id']}")
    finally:
        lab.cli(f"tools system configuration checkpoint {CHECKPOINT} revert")
        lab.cli(f"tools system configuration checkpoint {CHECKPOINT} clear")

    output = ROOT / "results" / f"srlinux-{version}.yml"
    output.parent.mkdir(parents=True, exist_ok=True)
    document = {"platform": "nokia_srl", "software_version": version, "device": "srl2", "controls": results}
    output.write_text("---\n" + _dump(document), encoding="utf-8")
    print(f"wrote {output.relative_to(ROOT.parent.parent)}")
    return 1 if any(result["status"] == "error" for result in results) else 0


if __name__ == "__main__":
    sys.exit(main())
