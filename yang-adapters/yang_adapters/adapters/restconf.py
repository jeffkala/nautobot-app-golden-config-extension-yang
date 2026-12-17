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

from yang_adapters import discovery, normalize, remediation
from yang_adapters.types import CanonicalPath, Change, DiscoveredModules, RawResponse, SetResult

YANG_DATA_JSON = "application/yang-data+json"
YANG_DATA_XML = "application/yang-data+xml"
YANG_PATCH_JSON = "application/yang-patch+json"


class RestconfAdapter:
    """`Adapter` for RESTCONF servers with an RFC 8525 YANG library."""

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

    def __enter__(self):
        """Return the adapter; each call is its own HTTPS request."""
        return self

    def __exit__(self, *exc_info):
        """Nothing to close."""

    def _request(self, method: str, resource: str, *, accept: str, body: bytes | None = None, content_type: str = ""):
        headers = {"Accept": accept, "Authorization": self._authorization}
        if content_type:
            headers["Content-Type"] = content_type
        # S310: the URL is always `https://<device>:<port>/<root>/...`, built in `__init__`; no caller-supplied
        # scheme (such as `file:`) can reach the request.
        req = urlrequest.Request(self.base_url + resource, data=body, method=method, headers=headers)  # noqa: S310
        with urlrequest.urlopen(req, timeout=self.timeout, context=self._context) as response:  # noqa: S310
            return response.read()

    def discover(self) -> DiscoveredModules:
        """Return the running datastore's modules from `/data/ietf-yang-library:yang-library`."""
        reply = self._request("GET", "/data/ietf-yang-library:yang-library", accept=YANG_DATA_XML)
        return replace(discovery.parse_yang_library(reply), protocol="restconf")

    def fetch_schema(self, name: str, revision: str | None) -> str | None:  # pylint: disable=unused-argument
        """Return `None`: module sources come from public catalogs, as for gNMI."""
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
