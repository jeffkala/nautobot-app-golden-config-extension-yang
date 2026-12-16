# yang-adapters

Plain Python library (no Django, no Nautobot) for model-driven configuration work:

- Protocol adapters (gNMI, NETCONF; RESTCONF later) behind one `Adapter` protocol.
- YANG module discovery and schema-set fingerprinting.
- libyang-based parsing, validation and normalization to RFC 7951 JSON.
- Canonical path translation between YANG schema paths, XPath, gNMI paths and RESTCONF URIs.

It is developed inside the [Golden Config – YANG Extension](https://github.com/jeffkala/nautobot-app-golden-config-extension-yang) repository and installed into the app as a path dependency, but it has its own packaging and can be used on its own.

## Requirements

- Python 3.11+
- The libyang C library and headers, version 3.x (Debian/Ubuntu: `apt install libyang-dev`). The `libyang` Python bindings build against it at install time.

## Tests

The tests use the standard library `unittest` runner:

```shell
python -m unittest discover -s tests -t .
```

Lab integration tests are skipped unless `GC_EXTENSION_YANG_LAB=1` is set and the SR Linux containerlab topology from the main repository is running:

```shell
GC_EXTENSION_YANG_LAB=1 python -m unittest discover -s tests/integration -t .
```
