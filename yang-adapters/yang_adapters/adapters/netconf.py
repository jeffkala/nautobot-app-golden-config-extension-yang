"""NETCONF adapter (read-only until remediation is implemented)."""

from contextlib import contextmanager

from ncclient import manager
from ncclient.operations.rpc import RPCError

from yang_adapters import discovery, paths
from yang_adapters.adapters.base import CanonicalPath, Change, DiscoveredModules, RawResponse, SetResult

YANG_LIBRARY_FILTER = f'<yang-library xmlns="{discovery.YANG_LIBRARY_NS}"/>'
NETCONF_BASE_NS = "urn:ietf:params:xml:ns:netconf:base:1.0"


class NetconfAdapter:
    """`Adapter` for NETCONF servers with an RFC 8525 YANG library."""

    protocol = "netconf"

    def __init__(  # pylint: disable=too-many-arguments  # connection settings, all keyword-only
        self,
        host: str,
        username: str,
        password: str,
        *,
        port: int = 830,
        hostkey_verify: bool = False,
        timeout: int = 60,
    ):
        """Store connection settings."""
        self.host = host
        self._connect_args = {
            "host": host,
            "port": port,
            "username": username,
            "password": password,
            "hostkey_verify": hostkey_verify,
            "look_for_keys": False,
            "allow_agent": False,
            "timeout": timeout,
        }
        self._namespaces: dict[str, str] | None = None
        self._open: manager.Manager | None = None

    def __enter__(self):
        """Hold one NETCONF session open for every call until the block exits."""
        self._open = self._connect()
        return self

    def __exit__(self, *exc_info):
        """Close the held session."""
        self._open.close_session()
        self._open = None

    @contextmanager
    def _session(self):
        if self._open is not None:
            yield self._open
        else:
            with self._connect() as session:
                yield session

    def _connect(self) -> manager.Manager:
        return manager.connect(**self._connect_args)

    def discover(self) -> DiscoveredModules:
        """Return the running datastore's modules from `/yang-library`."""
        with self._session() as session:
            reply = session.get(filter=("subtree", YANG_LIBRARY_FILTER))
            discovered = discovery.parse_yang_library(reply.data_xml, list(session.server_capabilities))
        self._namespaces = {module.name: module.namespace for module in discovered.modules if module.namespace}
        return discovered

    def fetch_schema(self, name: str, revision: str | None) -> str | None:
        """Return YANG source through `get-schema`, or `None` if the server cannot serve it."""
        with self._session() as session:
            try:
                return session.get_schema(name, version=revision).data
            except RPCError:
                return None

    def get_config(self, paths_: list[CanonicalPath]) -> RawResponse:
        """Get the running configuration for all paths with one subtree-filtered `get-config`."""
        if self._namespaces is None:
            self.discover()
        # A complete `<filter>` element, because paths from several modules give several roots.
        subtree = paths.to_netconf_subtree(paths_, self._namespaces)
        filter_ = f'<filter xmlns="{NETCONF_BASE_NS}" type="subtree">{subtree}</filter>'
        with self._session() as session:
            reply = session.get_config(source="running", filter=filter_)
        return RawResponse(encoding="xml", data=reply.data_xml.encode())

    def set_config(self, changes: list[Change], dry_run: bool = True) -> SetResult:
        """Not implemented: configuration changes arrive with remediation."""
        raise NotImplementedError("NETCONF edit-config is not implemented; remediation is a later feature.")
