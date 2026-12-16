"""Diff two RFC 7951 (JSON_IETF) config snapshots into canonical-path changes.

The lab mapping tool snapshots a device, applies a control's CLI, snapshots again, and uses `diff` to find
which YANG nodes the CLI touched. Paths use the canonical form from `yang_adapters.paths`: RFC 7951 member
names are already module-qualified exactly where the module changes, so they are used as path nodes as-is.
"""

from dataclasses import dataclass
from typing import Any, Literal

ChangeKind = Literal["added", "removed", "changed"]


@dataclass(frozen=True)
class TreeChange:
    """One node that differs between two snapshots; added or removed subtrees are reported once, at their root."""

    path: str
    kind: ChangeKind
    before: Any = None
    after: Any = None


def _is_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(entry, dict) for entry in value)


def _list_keys(*entry_lists: list[dict]) -> tuple[str, ...]:
    """Infer the key leaves of a YANG list from its entries.

    JSON_IETF snapshots carry no schema. Servers emit key leaves first (RFC 7950 requires keys to be defined
    first in YANG, and SR Linux follows that order), so the key is the shortest run of leading members whose
    values identify every entry. A mapping is reviewed by a person and later verified by a probe, so a wrong
    guess is caught before a path is used.
    """
    entries = [entry for entries in entry_lists for entry in entries]
    names = list(entries[0])
    for size in range(1, len(names) + 1):
        candidate = tuple(names[:size])
        for entries_ in entry_lists:
            identities = [tuple(entry.get(name) for name in candidate) for entry in entries_]
            if len(set(identities)) != len(identities) or any(None in identity for identity in identities):
                break
        else:
            if not any(isinstance(entries[0].get(name), (dict, list)) for name in candidate):
                return candidate
    return tuple(names[:1])


def _entry_path(path: str, keys: tuple[str, ...], entry: dict) -> str:
    return path + "".join(f"[{key.rpartition(':')[2]}={entry.get(key)}]" for key in keys)


def _join(path: str, member: str) -> str:
    return f"{path}/{member}" if path else member


def diff(before: Any, after: Any, path: str = "") -> list[TreeChange]:
    """Return the changes from `before` to `after`, ordered by path.

    Members whose names start with `_` (server annotations such as SR Linux `_annotate`) are skipped.
    """
    changes: list[TreeChange] = []
    if isinstance(before, dict) and isinstance(after, dict):
        for member in sorted(m for m in before.keys() | after.keys() if not m.startswith("_")):
            child = _join(path, member)
            if member not in before:
                changes.append(TreeChange(child, "added", after=after[member]))
            elif member not in after:
                changes.append(TreeChange(child, "removed", before=before[member]))
            else:
                changes.extend(diff(before[member], after[member], child))
    elif _is_list(before) and _is_list(after):
        keys = _list_keys(before, after)
        old = {tuple(entry.get(key) for key in keys): entry for entry in before}
        new = {tuple(entry.get(key) for key in keys): entry for entry in after}
        for identity in sorted(old.keys() | new.keys(), key=str):
            if identity not in old:
                changes.append(TreeChange(_entry_path(path, keys, new[identity]), "added", after=new[identity]))
            elif identity not in new:
                changes.append(TreeChange(_entry_path(path, keys, old[identity]), "removed", before=old[identity]))
            else:
                changes.extend(diff(old[identity], new[identity], _entry_path(path, keys, new[identity])))
    elif before != after:
        changes.append(TreeChange(path, "changed", before=before, after=after))
    return changes
