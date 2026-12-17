"""Remediation payloads: make the configuration at a rule path match its intended document (SPEC 10, Phase 3).

`changes_for` turns one path's normalized intended and actual documents into `Change`s; `gnmi_set` renders
them as one gNMI SetRequest and `netconf_configs` as one NETCONF `<config>` per change, which the NETCONF adapter
edits into the candidate datastore and commits once.
"""

import json
from typing import Any

import libyang
from libyang.util import c2str
from lxml import etree

from yang_adapters import paths, xmlsafe
from yang_adapters.constants import NETCONF_BASE_NS
from yang_adapters.normalize import (
    MASKED_VALUE,
    NormalizeError,
    canonical_to_restconf,
    embed,
    list_keys,
    top_level_key,
)
from yang_adapters.schema import CompiledSchema
from yang_adapters.types import CanonicalPath, Change


class RemediationError(ValueError):
    """Raised when no safe payload can be built for a path."""


def _contains_masked(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_contains_masked(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_masked(item) for item in value)
    return value == MASKED_VALUE


def _schema_path(path: CanonicalPath | str) -> str:
    return "/" + paths.keyless(path)


def _is_keyless_list(compiled: CompiledSchema, path: CanonicalPath | str) -> bool:
    info = compiled.index().get(paths.keyless(path))
    if info is None:
        raise RemediationError(f"`{paths.keyless(path)}` is not in the compiled schema.")
    return info.kind == "list" and not paths.parse(path)[-1].keys


def _entry_path(path: CanonicalPath | str, keys: list[str], entry: dict) -> str:
    try:
        return str(path) + "".join(f"[{key}={entry[key]}]" for key in keys)
    except KeyError as error:
        raise RemediationError(f"An entry of `{path}` has no value for its key {error}.") from error


def changes_for(compiled: CompiledSchema, path: CanonicalPath | str, intended: dict, actual: dict) -> list[Change]:
    """Changes that make the configuration at `path` equal `intended`; both are normalized RESTCONF documents.

    A container or leaf is replaced as a whole. A list path without keys gets one replace per intended entry
    and one delete per entry only `actual` has, because gNMI and NETCONF replace single entries, not a whole
    list. An empty `intended` deletes the node.

    Raises:
        RemediationError: When `intended` holds masked secrets, which cannot be pushed, or a list entry lacks a key.
    """
    if _contains_masked(intended):
        raise RemediationError(
            # Avoids the words "secret" and "password": Nautobot's job log sanitizer would hide the rest of the message.
            f"The intended data for `{path}` holds masked values ({MASKED_VALUE}), which cannot be pushed. "
            "Configure those credentials on the device directly."
        )
    if intended == actual:
        return []
    if not intended:
        return [Change(operation="delete", path=CanonicalPath(str(path)))]
    if not _is_keyless_list(compiled, path):
        return [Change(operation="replace", path=CanonicalPath(str(path)), data=intended)]
    keys = list_keys(compiled, _schema_path(path), str(path))
    member = top_level_key(path)
    wanted = {_entry_path(path, keys, entry): entry for entry in intended[member]}
    present = {_entry_path(path, keys, entry): entry for entry in actual.get(member, [])}
    changes = [
        Change(operation="replace", path=CanonicalPath(entry_path), data={member: [entry]})
        for entry_path, entry in wanted.items()
        if present.get(entry_path) != entry
    ]
    changes += [
        Change(operation="delete", path=CanonicalPath(entry_path)) for entry_path in present if entry_path not in wanted
    ]
    return changes


def _gnmi_value(change: Change) -> Any:
    value = change.data[top_level_key(change.path)]
    # A keyed list path addresses one entry; its value is the entry itself.
    return value[0] if paths.parse(change.path)[-1].keys and isinstance(value, list) else value


def gnmi_set(changes: list[Change], origin: str | None = None) -> dict:
    """The arguments of one gNMI SetRequest: `delete` paths and `replace`/`update` `(path, value)` pairs."""
    request: dict = {"delete": [], "replace": [], "update": []}
    for change in changes:
        gnmi_path = paths.to_gnmi(change.path, origin)
        if change.operation == "delete":
            request["delete"].append(gnmi_path)
        else:
            request[change.operation].append((gnmi_path, _gnmi_value(change)))
    return request


def yang_patch(changes: list[Change], patch_id: str = "nautobot-remediation") -> dict:
    """One RFC 8072 YANG Patch with an edit per change, which a RESTCONF server applies completely or not at all."""
    edits = []
    for index, change in enumerate(changes, start=1):
        edit = {"edit-id": str(index), "target": canonical_to_restconf(change.path, root="")}
        if change.operation == "delete":
            edit["operation"] = "remove"
        else:
            edit["operation"] = change.operation
            edit["value"] = change.data
        edits.append(edit)
    return {"ietf-yang-patch:yang-patch": {"patch-id": patch_id, "edit": edits}}


def _namespaces(compiled: CompiledSchema) -> dict[str, str]:
    # libyang-python does not wrap a module's namespace; it is on the C struct.
    return {module.name(): c2str(module.cdata.ns) for module in compiled.context}


def _data_xml(compiled: CompiledSchema, change: Change) -> str:
    """The configuration tree down to the change's data, as XML siblings."""
    try:
        top = compiled.context.parse_data_mem(
            json.dumps(embed(change.data, change.path)), "json", strict=True, parse_only=True
        )
    except libyang.LibyangError as error:
        raise NormalizeError(str(error)) from error
    try:
        return top.print_mem("xml", with_siblings=True, pretty=False)
    finally:
        top.free()


def _target(element: etree._Element, path: CanonicalPath | str) -> etree._Element:
    """The element `path` names in a tree whose root is `element`'s first child."""
    current = element
    for segment in paths.parse(path):
        for child in current:
            if etree.QName(child).localname != segment.name:
                continue
            if all(child.findtext(f"{{*}}{key}") == value for key, value in segment.keys):
                current = child
                break
        else:
            raise RemediationError(f"`{segment.name}` of `{path}` is not in the rendered payload.")
    return current


def netconf_configs(compiled: CompiledSchema, changes: list[Change]) -> list[str]:
    """One NETCONF `<config>` element per change, with the change's `operation` on its target node.

    Separate elements keep two changes under one root from becoming duplicate sibling containers; the adapter
    edits them all into the candidate datastore before a single commit.
    """
    namespaces = _namespaces(compiled)
    configs = []
    for change in changes:
        if change.operation == "delete":
            xml = paths.to_netconf_subtree([change.path], namespaces)
        else:
            xml = _data_xml(compiled, change)
        config = xmlsafe.fromstring(f'<config xmlns="{NETCONF_BASE_NS}" xmlns:nc="{NETCONF_BASE_NS}">{xml}</config>')
        # `remove`, unlike `delete`, does not fail when the node is already gone.
        operation = "remove" if change.operation == "delete" else change.operation
        _target(config, change.path).set(f"{{{NETCONF_BASE_NS}}}operation", operation)
        configs.append(etree.tostring(config, encoding="unicode"))
    return configs
