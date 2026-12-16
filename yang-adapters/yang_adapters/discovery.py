"""Turn device schema advertisements into `DiscoveredModules` and fingerprint them."""

import hashlib
import json

from lxml import etree

from yang_adapters.adapters.base import DiscoveredModule, DiscoveredModules

YANG_LIBRARY_NS = "urn:ietf:params:xml:ns:yang:ietf-yang-library"
RUNNING_DATASTORE = "running"
_NS = {"yl": YANG_LIBRARY_NS}

# Device responses are parsed with entity resolution and network access disabled.
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True, remove_blank_text=True)


def parse_gnmi_capabilities(capabilities: dict) -> DiscoveredModules:
    """Build `DiscoveredModules` from a gNMI CapabilityResponse (as returned by pygnmi).

    Some servers (SR Linux) report `name` as `<namespace>:<module>`; the module is the part after the
    last `:`. gNMI carries no features or deviations.
    """
    modules = []
    for model in capabilities.get("supported_models", []):
        namespace, _, name = model["name"].rpartition(":")
        modules.append(
            DiscoveredModule(
                name=name,
                revision=model.get("version") or None,
                namespace=namespace or None,
                organization=model.get("organization") or None,
            )
        )
    server_info = {
        "gnmi_version": str(capabilities.get("gnmi_version", "")),
        "encodings": ",".join(sorted(set(capabilities.get("supported_encodings", [])))),
    }
    return DiscoveredModules(protocol="gnmi", modules=tuple(modules), server_info=server_info)


def _texts(element, tag: str) -> tuple[str, ...]:
    return tuple(sorted(child.text for child in element.findall(f"yl:{tag}", _NS) if child.text))


def _module(element, import_only: bool) -> DiscoveredModule:
    return DiscoveredModule(
        name=element.findtext("yl:name", namespaces=_NS),
        revision=element.findtext("yl:revision", namespaces=_NS) or None,
        namespace=element.findtext("yl:namespace", namespaces=_NS) or None,
        features=_texts(element, "feature"),
        deviations=_texts(element, "deviation"),
        import_only=import_only,
    )


def parse_yang_library(xml: str | bytes, capabilities: list[str] | None = None) -> DiscoveredModules:
    """Build `DiscoveredModules` for the running datastore from an RFC 8525 `/yang-library` reply."""
    root = etree.fromstring(xml.encode() if isinstance(xml, str) else xml, parser=_PARSER)  # noqa: S320
    library = root if root.tag == f"{{{YANG_LIBRARY_NS}}}yang-library" else root.find(".//yl:yang-library", _NS)
    if library is None:
        raise ValueError("No ietf-yang-library `yang-library` container in the reply.")

    schema_name = None
    for datastore in library.findall("yl:datastore", _NS):
        if datastore.findtext("yl:name", namespaces=_NS, default="").rpartition(":")[2] == RUNNING_DATASTORE:
            schema_name = datastore.findtext("yl:schema", namespaces=_NS)
    set_names = {
        node.text
        for schema in library.findall("yl:schema", _NS)
        if schema.findtext("yl:name", namespaces=_NS) == schema_name
        for node in schema.findall("yl:module-set", _NS)
    }
    if not set_names:
        raise ValueError("The yang-library reply does not map the running datastore to a module-set.")

    modules = []
    for module_set in library.findall("yl:module-set", _NS):
        if module_set.findtext("yl:name", namespaces=_NS) in set_names:
            modules += [_module(element, import_only=False) for element in module_set.findall("yl:module", _NS)]
            modules += [
                _module(element, import_only=True) for element in module_set.findall("yl:import-only-module", _NS)
            ]
    server_info = {"content_id": library.findtext("yl:content-id", namespaces=_NS, default="")}
    if capabilities is not None:
        server_info["capabilities"] = ",".join(
            sorted(c for c in capabilities if c.startswith("urn:ietf:params:netconf:capability:"))
        )
    return DiscoveredModules(protocol="netconf", modules=tuple(modules), server_info=server_info)


def fingerprint(discovered: DiscoveredModules) -> str:
    """Return a stable sha256 over the protocol and each module's revision, features, deviations and role."""
    entries = sorted(
        (module.name, module.revision or "", list(module.features), list(module.deviations), module.import_only)
        for module in discovered.modules
    )
    payload = json.dumps([discovered.protocol, entries], separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()
