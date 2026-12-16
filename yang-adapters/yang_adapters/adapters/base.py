"""The `Adapter` protocol and the data types it exchanges (SPEC section 7)."""

from dataclasses import dataclass, field
from typing import Literal, NewType, Protocol, runtime_checkable

ProtocolName = Literal["gnmi", "netconf", "restconf"]
Encoding = Literal["xml", "json_ietf", "json"]

CanonicalPath = NewType("CanonicalPath", str)
"""Module-qualified schema path, for example `openconfig-system:system/ntp`."""


@dataclass(frozen=True)
class DiscoveredModule:
    """One YANG module as advertised by a device."""

    name: str
    revision: str | None = None
    namespace: str | None = None
    organization: str | None = None
    features: tuple[str, ...] = ()
    deviations: tuple[str, ...] = ()
    import_only: bool = False


@dataclass(frozen=True)
class DiscoveredModules:
    """The full module inventory a device advertises over one protocol."""

    protocol: ProtocolName
    modules: tuple[DiscoveredModule, ...]
    server_info: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RawResponse:
    """Unparsed configuration data as returned by the device."""

    encoding: Encoding
    data: bytes


@dataclass(frozen=True)
class Change:
    """One configuration change at a canonical path."""

    operation: Literal["update", "replace", "delete"]
    path: CanonicalPath
    data: dict | None = None


@dataclass(frozen=True)
class SetResult:
    """Outcome of `Adapter.set_config`."""

    dry_run: bool
    payload: str
    committed: bool = False
    detail: str = ""


@runtime_checkable
class Adapter(Protocol):
    """Transport-specific access to one device's YANG schemas and configuration."""

    protocol: ProtocolName

    def discover(self) -> DiscoveredModules:
        """Return the modules, revisions, features and deviations the device advertises."""

    def fetch_schema(self, name: str, revision: str | None) -> str | None:
        """Return the YANG source text if the device can serve it, else `None`."""

    def get_config(self, paths: list[CanonicalPath]) -> RawResponse:
        """Return configuration only (no state) for `paths`, in one round trip where possible."""

    def set_config(self, changes: list[Change], dry_run: bool = True) -> SetResult:
        """Apply `changes`; with `dry_run` only build and return the payload."""
