"""Turn device schema advertisements into `DiscoveredModules` and fingerprint them.

A device advertises its modules in one of three standard forms, newest first: the RFC 8525 `/yang-library`, the
RFC 7895 `/modules-state` it replaced, and, over NETCONF only, the module capabilities of the `<hello>`
(RFC 6020 and RFC 7950 section 5.6.4). gNMI has its own CapabilityResponse.
"""

import hashlib
import json
from urllib.parse import parse_qs

from lxml import etree

from yang_adapters import xmlsafe
from yang_adapters.constants import YANG_LIBRARY_NS
from yang_adapters.types import DiscoveredModule, DiscoveredModules

RUNNING_DATASTORE = "running"
_NS = {"yl": YANG_LIBRARY_NS}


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


def _netconf_capabilities(capabilities: list[str]) -> str:
    return ",".join(sorted(c for c in capabilities if c.startswith("urn:ietf:params:netconf:capability:")))


def parse_yang_library(xml: str | bytes, capabilities: list[str] | None = None) -> DiscoveredModules:
    """Build `DiscoveredModules` for the running datastore from an RFC 8525 `/yang-library` reply."""
    root = xmlsafe.fromstring(xml)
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
    server_info = {
        "inventory": "yang-library",
        "content_id": library.findtext("yl:content-id", namespaces=_NS, default=""),
    }
    if capabilities is not None:
        server_info["capabilities"] = _netconf_capabilities(capabilities)
    return DiscoveredModules(protocol="netconf", modules=tuple(modules), server_info=server_info)


def _modules_state(xml: str | bytes):
    root = xmlsafe.fromstring(xml)
    if root.tag == f"{{{YANG_LIBRARY_NS}}}modules-state":
        return root
    return root.find(".//yl:modules-state", _NS)


def parse_modules_state(xml: str | bytes, capabilities: list[str] | None = None) -> DiscoveredModules:
    """Build `DiscoveredModules` from an RFC 7895 `/modules-state` reply.

    A module with `conformance-type` `import` is import-only. Each deviation is a list entry with the deviating
    module's name and revision; only the name is kept, as in `parse_yang_library`.
    """
    state = _modules_state(xml)
    if state is None:
        raise ValueError("No ietf-yang-library `modules-state` container in the reply.")
    modules = [
        DiscoveredModule(
            name=element.findtext("yl:name", namespaces=_NS),
            revision=element.findtext("yl:revision", namespaces=_NS) or None,
            namespace=element.findtext("yl:namespace", namespaces=_NS) or None,
            features=_texts(element, "feature"),
            deviations=tuple(
                sorted(
                    name
                    for deviation in element.findall("yl:deviation", _NS)
                    if (name := deviation.findtext("yl:name", namespaces=_NS))
                )
            ),
            import_only=element.findtext("yl:conformance-type", namespaces=_NS) == "import",
        )
        for element in state.findall("yl:module", _NS)
    ]
    server_info = {
        "inventory": "modules-state",
        "module_set_id": state.findtext("yl:module-set-id", namespaces=_NS, default=""),
    }
    if capabilities is not None:
        server_info["capabilities"] = _netconf_capabilities(capabilities)
    return DiscoveredModules(protocol="netconf", modules=tuple(modules), server_info=server_info)


def parse_netconf_hello(capabilities: list[str]) -> DiscoveredModules:
    """Build `DiscoveredModules` from the module capabilities of a NETCONF `<hello>`.

    Each module is advertised as `<namespace>?module=<name>&revision=<date>&features=<a,b>&deviations=<m1,m2>`.
    The `<hello>` has no import-only modules: every module listed is implemented.

    Raises:
        ValueError: When no capability advertises a module.
    """
    modules = []
    for capability in capabilities:
        namespace, _, query = capability.partition("?")
        params = parse_qs(query.replace("&amp;", "&"))
        name = params.get("module", [""])[0]
        if not name:
            continue
        modules.append(
            DiscoveredModule(
                name=name,
                revision=params.get("revision", [""])[0] or None,
                namespace=namespace or None,
                features=tuple(sorted(filter(None, params.get("features", [""])[0].split(",")))),
                deviations=tuple(sorted(filter(None, params.get("deviations", [""])[0].split(",")))),
            )
        )
    if not modules:
        raise ValueError("The NETCONF hello advertises no modules.")
    server_info = {"inventory": "hello", "capabilities": _netconf_capabilities(capabilities)}
    return DiscoveredModules(protocol="netconf", modules=tuple(modules), server_info=server_info)


# The list entries that describe one module or submodule, in either YANG library form.
_SOURCE_ENTRIES = {f"{{{YANG_LIBRARY_NS}}}{tag}" for tag in ("module", "import-only-module", "submodule")}


def source_locations(xml: str | bytes) -> dict[tuple[str, str], str]:
    """Return where the device serves each module and submodule source, keyed by `(name, revision)`.

    The URLs are the `location` leaves of an RFC 8525 `/yang-library` reply or the `schema` leaves of an RFC 7895
    `/modules-state` reply. Entries without one are left out; the revision is empty when the entry has none.
    """
    locations = {}
    for element in xmlsafe.fromstring(xml).iter():
        if element.tag not in _SOURCE_ENTRIES:
            continue
        name = element.findtext("yl:name", namespaces=_NS)
        url = element.findtext("yl:location", namespaces=_NS) or element.findtext("yl:schema", namespaces=_NS)
        if name and url:
            locations.setdefault((name, element.findtext("yl:revision", namespaces=_NS, default="")), url.strip())
    return locations


def library_xml(reply: str | bytes) -> str | bytes:
    """Return a YANG library reply as XML, converting an RFC 7951 JSON reply; an XML reply is returned as is.

    RFC 8040 lets a RESTCONF server support only one encoding, and some (SONiC) answer JSON whatever is asked.
    Each JSON member becomes an element in the YANG library namespace and each list entry a repeated element,
    under a `data` root, so the XML parsers read either encoding.
    """
    text = reply.decode() if isinstance(reply, bytes) else reply
    if not text.lstrip().startswith("{"):
        return reply
    root = etree.Element("data")
    for member, value in json.loads(text).items():
        _json_elements(root, member, value)
    return etree.tostring(root)


def _json_elements(parent, member: str, value) -> None:
    for item in value if isinstance(value, list) else [value]:
        # A member is named `module:node` where its namespace changes; the library is all one namespace.
        element = etree.SubElement(parent, f"{{{YANG_LIBRARY_NS}}}{member.rpartition(':')[2]}")
        if isinstance(item, dict):
            for child, inner in item.items():
                _json_elements(element, child, inner)
        else:
            element.text = str(item)


def fingerprint(discovered: DiscoveredModules) -> str:
    """Return a stable sha256 over the protocol and each module's revision, features, deviations and role."""
    entries = sorted(
        (module.name, module.revision or "", list(module.features), list(module.deviations), module.import_only)
        for module in discovered.modules
    )
    payload = json.dumps([discovered.protocol, entries], separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()
