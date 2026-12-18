"""RESTCONF adapter (RFC 8040), with YANG Patch (RFC 8072) for changes.

It uses only the standard library's HTTP client. Configuration is read per path with `content=config` and
assembled into one RFC 7951 tree; changes go in one YANG Patch request, which the server applies completely
or not at all.
"""

import base64
import json
import ssl
from dataclasses import replace
from urllib import request as urlrequest
from urllib.error import HTTPError
from urllib.parse import urlsplit

from yang_adapters import discovery, normalize, remediation
from yang_adapters.types import CanonicalPath, Change, DiscoveredModules, RawResponse, SetResult

YANG_DATA_JSON = "application/yang-data+json"
YANG_DATA_XML = "application/yang-data+xml"
YANG_PATCH_JSON = "application/yang-patch+json"
YANG_SOURCE = "application/yang"
# What a RESTCONF server answers for a YANG library it does not implement (RFC 8040 section 7).
MISSING_RESOURCE = (400, 404)


class RestconfAdapter:
    """`Adapter` for RESTCONF servers with an RFC 8525 or RFC 7895 YANG library."""

    protocol = "restconf"

    def __init__(  # pylint: disable=too-many-arguments  # connection settings, all keyword-only
        self,
        host: str,
        username: str,
        password: str,
        *,
        port: int = 443,
        root: str = "/restconf",
        verify: bool = True,
        ca_file: str | None = None,
        timeout: int = 30,
    ):
        """Store connection settings.

        `root` is the RESTCONF root resource (RFC 8040 section 3.1). With `verify`, the device certificate must chain
        to a CA in `ca_file` (PEM), or in the system trust store when `ca_file` is not given.
        """
        self.host = host
        self.base_url = f"https://{host}:{port}{root.rstrip('/')}"
        self.timeout = timeout
        self._authorization = "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()
        self._context = ssl.create_default_context(cafile=ca_file if verify else None)
        if not verify:
            self._context.check_hostname = False
            self._context.verify_mode = ssl.CERT_NONE
        self._locations: dict[tuple[str, str], str] | None = None

    def __enter__(self):
        """Return the adapter; each call is its own HTTPS request."""
        return self

    def __exit__(self, *exc_info):
        """Nothing to close."""

    def _request(self, method: str, resource: str, *, accept: str, body: bytes | None = None, content_type: str = ""):
        return self._send(self.base_url + resource, method, accept=accept, body=body, content_type=content_type)

    def _send(self, url: str, method: str, *, accept: str, body: bytes | None = None, content_type: str = ""):
        headers = {"Accept": accept, "Authorization": self._authorization}
        if content_type:
            headers["Content-Type"] = content_type
        # S310: the URL is `https://<device>:<port>/<root>/...`, built in `__init__`, or a source URL that
        # `fetch_schema` has checked is https on this device; no other scheme (such as `file:`) or host is reached.
        req = urlrequest.Request(url, data=body, method=method, headers=headers)  # noqa: S310
        with urlrequest.urlopen(req, timeout=self.timeout, context=self._context) as response:  # noqa: S310
            return response.read()

    def discover(self) -> DiscoveredModules:
        """Return the running datastore's modules from `/yang-library` (RFC 8525), else `/modules-state` (RFC 7895).

        The source URLs the library gives are kept for `fetch_schema`.
        """
        try:
            reply = discovery.library_xml(
                self._request("GET", "/data/ietf-yang-library:yang-library", accept=YANG_DATA_XML)
            )
            discovered = discovery.parse_yang_library(reply)
        except HTTPError as error:
            if error.code not in MISSING_RESOURCE:
                raise
            reply = discovery.library_xml(
                self._request("GET", "/data/ietf-yang-library:modules-state", accept=YANG_DATA_XML)
            )
            discovered = discovery.parse_modules_state(reply)
        self._locations = discovery.source_locations(reply)
        return replace(discovered, protocol="restconf")

    def fetch_schema(self, name: str, revision: str | None) -> str | None:
        """Return the source from the URL the YANG library gives for it, or `None` when there is none.

        Without a revision, as for a submodule found through an `include`, any revision of the name is used. Only
        an https URL on this device is fetched, so the credentials never go to another host.
        """
        if self._locations is None:
            self.discover()
        url = self._locations.get((name, revision or ""))
        if url is None and not revision:
            url = next(
                (candidate for (entry, _), candidate in sorted(self._locations.items(), reverse=True) if entry == name),
                None,
            )
        if url is None:
            return None
        parts = urlsplit(url)
        # `urlsplit` lowercases the host and drops IPv6 brackets; compare the device's address the same way.
        if parts.scheme != "https" or parts.hostname != self.host.strip("[]").lower():
            return None
        try:
            return self._send(url, "GET", accept=YANG_SOURCE).decode()
        except HTTPError:
            return None

    def get_config(self, paths_: list[CanonicalPath]) -> RawResponse:
        """Get configuration (no state) for each path and return the RFC 7951 trees, one per path with data.

        A path the server has no data for (404) is left out, the same as an empty NETCONF or gNMI reply. The trees
        are merged against the schema by `normalize.response_tree`.
        """
        trees = []
        for path in paths_:
            resource = normalize.canonical_to_restconf(path, root="/data") + "?content=config"
            try:
                reply = self._request("GET", resource, accept=YANG_DATA_JSON)
            except HTTPError as error:
                if error.code == 404:
                    continue
                raise
            if reply:
                trees.append(normalize.embed(json.loads(reply), path))
        return RawResponse(encoding="json", data=json.dumps(trees, sort_keys=True).encode())

    def set_config(self, changes: list[Change], dry_run: bool = True) -> SetResult:
        """Apply `changes` in one YANG Patch; with `dry_run`, or without changes, only return the patch."""
        patch = remediation.yang_patch(changes)
        payload = json.dumps(patch, indent=2)
        if dry_run or not changes:
            return SetResult(dry_run=dry_run, payload=payload)
        self._request("PATCH", "/data", accept=YANG_DATA_JSON, body=payload.encode(), content_type=YANG_PATCH_JSON)
        return SetResult(dry_run=False, payload=payload, committed=True, detail="YANG Patch applied.")
