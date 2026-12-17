"""gNMI adapter."""

import json
import ssl
from contextlib import contextmanager

from pygnmi.client import gNMIclient

from yang_adapters import discovery, paths, remediation
from yang_adapters.types import CanonicalPath, Change, DiscoveredModules, RawResponse, SetResult


class GnmiAdapter:  # pylint: disable=too-many-instance-attributes  # one attribute per connection setting
    """`Adapter` for gNMI servers."""

    protocol = "gnmi"

    def __init__(  # pylint: disable=too-many-arguments  # connection settings, all keyword-only
        self,
        host: str,
        username: str,
        password: str,
        *,
        port: int = 57400,
        verify: bool = True,
        ca_file: str | None = None,
        timeout: int = 30,
        origin: str | None = None,
    ):
        """Store connection settings.

        With `verify`, the device certificate must chain to a CA in `ca_file` (PEM), or in the system trust store
        when `ca_file` is not given, and must name `host`. `origin` overrides the per-path default gNMI origin.
        """
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.verify = verify
        self.ca_file = ca_file or ssl.get_default_verify_paths().cafile
        self.timeout = timeout
        self.origin = origin

    def __enter__(self):
        """Return the adapter; each call opens its own gNMI channel."""
        return self

    def __exit__(self, *exc_info):
        """Nothing to close."""

    def _client(self) -> gNMIclient:
        if not self.verify:
            return gNMIclient(
                target=(self.host, self.port),
                username=self.username,
                password=self.password,
                skip_verify=True,
                gnmi_timeout=self.timeout,
            )
        if not self.ca_file:
            raise ValueError("TLS verification is on, but no CA file was given and the system has no CA bundle.")
        # Without `path_cert`, pygnmi downloads the device's own certificate and trusts it, which checks nothing.
        # Given only `path_cert`, it uses that file as the root CAs for the TLS handshake.
        return gNMIclient(
            target=(self.host, self.port),
            username=self.username,
            password=self.password,
            path_cert=self.ca_file,
            gnmi_timeout=self.timeout,
        )

    @contextmanager
    def _connected(self):
        client = self._client()
        try:
            client.connect()
        # `connect` opens the channel and sends Capabilities. gRPC reports a failed TLS handshake only as a timeout,
        # so the message keeps the original error and names the checks to make.
        except Exception as error:  # pylint: disable=broad-exception-caught
            raise ConnectionError(
                f"No gNMI connection to {self.host}:{self.port} ({type(error).__name__}: {error}). "
                "Check that the port answers"
                + (
                    f" and that the device certificate is signed by a CA in {self.ca_file} and names {self.host}."
                    if self.verify
                    else "."
                )
            ) from error
        try:
            yield client
        finally:
            client.close()

    def discover(self) -> DiscoveredModules:
        """Return the models from the gNMI CapabilityResponse."""
        with self._connected() as client:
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
        with self._connected() as client:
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
        """Apply `changes` in one SetRequest, which the server applies completely or not at all.

        With `dry_run`, or without changes, only the request is returned, as JSON in `payload`.
        """
        request = remediation.gnmi_set(changes, self.origin)
        payload = json.dumps({operation: items for operation, items in request.items() if items}, indent=2)
        if dry_run or not changes:
            return SetResult(dry_run=dry_run, payload=payload)
        # pygnmi sends a `str` value as-is and JSON-encodes anything else, so values go as JSON text.
        with self._connected() as client:
            response = client.set(
                delete=request["delete"] or None,
                replace=[(path, json.dumps(value)) for path, value in request["replace"]] or None,
                update=[(path, json.dumps(value)) for path, value in request["update"]] or None,
                encoding="json_ietf",
            )
        return SetResult(
            dry_run=False, payload=payload, committed=True, detail=f"SetResponse timestamp {response.get('timestamp')}"
        )
