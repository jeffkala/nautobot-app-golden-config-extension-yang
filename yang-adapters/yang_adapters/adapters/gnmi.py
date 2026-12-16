"""gNMI adapter (read-only until remediation is implemented)."""

import json

from pygnmi.client import gNMIclient

from yang_adapters import discovery, paths
from yang_adapters.adapters.base import CanonicalPath, Change, DiscoveredModules, RawResponse, SetResult


class GnmiAdapter:
    """`Adapter` for gNMI servers."""

    protocol = "gnmi"

    def __init__(  # pylint: disable=too-many-arguments  # connection settings, all keyword-only
        self,
        host: str,
        username: str,
        password: str,
        *,
        port: int = 57400,
        skip_verify: bool = True,
        timeout: int = 30,
        origin: str | None = None,
    ):
        """Store connection settings; `origin` overrides the per-path default gNMI origin."""
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.skip_verify = skip_verify
        self.timeout = timeout
        self.origin = origin

    def __enter__(self):
        """Return the adapter; each call opens its own gNMI channel."""
        return self

    def __exit__(self, *exc_info):
        """Nothing to close."""

    def _client(self) -> gNMIclient:
        return gNMIclient(
            target=(self.host, self.port),
            username=self.username,
            password=self.password,
            skip_verify=self.skip_verify,
            gnmi_timeout=self.timeout,
        )

    def discover(self) -> DiscoveredModules:
        """Return the models from the gNMI CapabilityResponse."""
        with self._client() as client:
            return discovery.parse_gnmi_capabilities(client.capabilities())

    def fetch_schema(self, name: str, revision: str | None) -> str | None:  # pylint: disable=unused-argument
        """Return `None`: gNMI cannot serve YANG source, which comes from public catalogs instead."""
        return None

    def get_config(self, paths_: list[CanonicalPath]) -> RawResponse:
        """Get configuration (no state) for all paths as JSON_IETF, in one request per gNMI origin.

        Servers such as SR Linux reject a Get that mixes origins, so OpenConfig and native paths go in separate
        requests on one connection; their notifications are returned together, each with the `origin` it was
        requested with.
        """
        by_origin: dict[str, list[str]] = {}
        for path in paths_:
            gnmi_path = paths.to_gnmi(path, self.origin)
            origin = gnmi_path.split(":/", 1)[0] if ":/" in gnmi_path else ""
            by_origin.setdefault(origin, []).append(gnmi_path)
        notifications = []
        with self._client() as client:
            for origin, gnmi_paths in by_origin.items():
                response = client.get(path=gnmi_paths, datatype="config", encoding="json_ietf")
                # Replies leave the origin out of their paths; keep it so the first node's module can be resolved.
                notifications.extend(
                    {**notification, "origin": origin} for notification in response.get("notification") or []
                )
        return RawResponse(
            encoding="json_ietf", data=json.dumps({"notification": notifications}, sort_keys=True).encode()
        )

    def set_config(self, changes: list[Change], dry_run: bool = True) -> SetResult:
        """Not implemented: configuration changes arrive with remediation."""
        raise NotImplementedError("gNMI Set is not implemented; remediation is a later feature.")
