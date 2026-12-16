"""Record raw gNMI and NETCONF responses from the SR Linux lab as test fixtures.

Run inside the Nautobot dev container while the lab is up (`invoke lab-up`):

    python yang-adapters/tests/fixtures/record_srlinux.py

Credentials come from `NAUTOBOT_YANG_LAB_USERNAME` / `NAUTOBOT_YANG_LAB_PASSWORD`. Only device
responses are written, with secret values (passwords, keys, SNMP communities) redacted; nothing here talks to devices outside the lab
topology. The YANG library response is stored gzip-compressed because of its size.
"""

import gzip
import json
import os
import re
from pathlib import Path

from ncclient import manager
from pygnmi.client import gNMIclient

FIXTURES = Path(__file__).parent / "srlinux"
NODES = {"172.24.24.11": "SRL_TAG_PREVIOUS", "172.24.24.12": "SRL_TAG"}
YANG_LIBRARY_FILTER = '<yang-library xmlns="urn:ietf:params:xml:ns:yang:ietf-yang-library"/>'
SCHEMAS = ("srl_nokia-system", "srl_nokia-ntp", "openconfig-system")
GNMI_PATHS = {"root": "/", "openconfig_system": "openconfig:/system"}


REDACTED = "REDACTED"
_SECRET_LEAVES = "password|secret-key|key-value|community"
_SECRET_JSON = re.compile(rf'("(?:[\w-]+:)?(?:{_SECRET_LEAVES})": )"[^"]*"')
_SECRET_XML = re.compile(rf"(<({_SECRET_LEAVES})(?: [^>]*)?>)[^<]*(</\2>)")
# Encrypted or hashed values (`$aes1$...`, `$y$...`) wherever they appear, such as a TLS profile `key`.
_SECRET_VALUE = re.compile(r"\$[a-z0-9]{1,5}\$[^\"<\s]+")


def _redact(content):
    content = _SECRET_JSON.sub(rf'\1"{REDACTED}"', content)
    content = _SECRET_XML.sub(rf"\g<1>{REDACTED}\g<3>", content)
    return _SECRET_VALUE.sub(REDACTED, content)


def _write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    content = _redact(content if content.endswith("\n") else content + "\n")
    if path.suffix == ".gz":
        path.write_bytes(gzip.compress(content.encode("utf-8"), mtime=0))
    else:
        path.write_text(content, encoding="utf-8")
    print(f"wrote {path.relative_to(FIXTURES.parent)}")


def _record(host, version, username, password):
    out = FIXTURES / version
    with gNMIclient(target=(host, 57400), username=username, password=password, skip_verify=True) as client:
        _write(out / "gnmi" / "capabilities.json", json.dumps(client.capabilities(), indent=2, sort_keys=True))
        for name, path in GNMI_PATHS.items():
            response = client.get(path=[path], datatype="config", encoding="json_ietf")
            _write(out / "gnmi" / f"get_config_{name}.json", json.dumps(response, indent=2, sort_keys=True))
    with manager.connect(
        host=host,
        port=830,
        username=username,
        password=password,
        hostkey_verify=False,
        look_for_keys=False,
        allow_agent=False,
        timeout=60,
    ) as session:
        _write(out / "netconf" / "hello_capabilities.json", json.dumps(sorted(session.server_capabilities), indent=2))
        _write(out / "netconf" / "yang_library.xml.gz", session.get(filter=("subtree", YANG_LIBRARY_FILTER)).data_xml)
        _write(out / "netconf" / "get_config_running.xml", session.get_config(source="running").data_xml)
        for module in SCHEMAS:
            _write(out / "netconf" / "schema" / f"{module}.yang", session.get_schema(module).data)


def _main():
    username = os.environ["NAUTOBOT_YANG_LAB_USERNAME"]
    password = os.environ["NAUTOBOT_YANG_LAB_PASSWORD"]
    versions = {variable: os.environ[variable] for variable in NODES.values()}
    for host, variable in NODES.items():
        version = versions[variable]
        if not re.fullmatch(r"[\w.-]+", version):
            raise ValueError(f"Unexpected SR Linux version string: {version!r}")
        _record(host, version, username, password)


if __name__ == "__main__":
    _main()
