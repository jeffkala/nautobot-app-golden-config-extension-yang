"""Device protocol adapters; every device I/O path goes through the `Adapter` protocol."""

from yang_adapters.adapters.base import (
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
from yang_adapters.adapters.gnmi import GnmiAdapter
from yang_adapters.adapters.netconf import NetconfAdapter

__all__ = [
    "Adapter",
    "CanonicalPath",
    "Change",
    "DiscoveredModule",
    "DiscoveredModules",
    "Encoding",
    "GnmiAdapter",
    "NetconfAdapter",
    "ProtocolName",
    "RawResponse",
    "SetResult",
]
