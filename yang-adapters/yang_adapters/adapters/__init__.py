"""Device protocol adapters; every device I/O path goes through the `Adapter` protocol."""

from yang_adapters.adapters.gnmi import GnmiAdapter
from yang_adapters.adapters.netconf import NetconfAdapter
from yang_adapters.adapters.restconf import RestconfAdapter
from yang_adapters.types import (
    Adapter,
    CanonicalPath,
    Change,
    DiscoveredModule,
    DiscoveredModules,
    Encoding,
    ProtocolName,
    RawResponse,
    SetResult,
)

__all__ = [
    "Adapter",
    "CanonicalPath",
    "Change",
    "DiscoveredModule",
    "DiscoveredModules",
    "Encoding",
    "GnmiAdapter",
    "NetconfAdapter",
    "RestconfAdapter",
    "ProtocolName",
    "RawResponse",
    "SetResult",
]
