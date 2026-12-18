"""NETCONF adapter."""

import base64
import hmac
from contextlib import contextmanager
from pathlib import Path

from ncclient import manager
from ncclient.operations.rpc import RPCError
from ncclient.transport.errors import SSHError

from yang_adapters import discovery, paths, remediation
from yang_adapters.constants import NETCONF_BASE_NS, YANG_LIBRARY_NS
from yang_adapters.schema import CompiledSchema
from yang_adapters.types import CanonicalPath, Change, DiscoveredModules, RawResponse, SetResult

YANG_LIBRARY_FILTER = f'<yang-library xmlns="{YANG_LIBRARY_NS}"/>'
MODULES_STATE_FILTER = f'<modules-state xmlns="{YANG_LIBRARY_NS}"/>'
# Host key types to pin, most preferred first; any other type in the file comes after these.
HOST_KEY_PREFERENCE = ("ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521")


def _host_matches(entry: str, names: set[str]) -> bool:
    """Whether one `known_hosts` host entry, plain or OpenSSH-hashed (`|1|salt|hash`), names a host in `names`."""
    if not entry.startswith("|1|"):
        return entry in names
    salt, _, digest = entry[3:].partition("|")
    salt_bytes = base64.b64decode(salt)
    # OpenSSH defines hashed host names as HMAC-SHA1; the hash only hides the name, it does not protect the key.
    return any(
        hmac.compare_digest(base64.b64encode(hmac.new(salt_bytes, name.encode(), "sha1").digest()).decode(), digest)
        for name in names
    )


def known_host_key(known_hosts_file: str, host: str, port: int) -> str:
    """Return the base64 host key recorded for `host` in an OpenSSH `known_hosts` file.

    OpenSSH records a host on a port other than 22 as `[host]:port`; a bare `host` entry is accepted too.

    Raises:
        SSHError: When the file has no key for the host.
    """
    names = {host, f"[{host}]:{port}"}
    found: dict[str, str] = {}
    for line in Path(known_hosts_file).read_text(encoding="utf-8").splitlines():
        fields = line.split()
        # Comments, and `@cert-authority` or `@revoked` lines, are not plain host keys.
        if len(fields) < 3 or fields[0].startswith(("#", "@")):
            continue
        hosts, key_type, key = fields[:3]
        if any(_host_matches(entry, names) for entry in hosts.split(",")):
            found.setdefault(key_type, key)
    for key_type in (*HOST_KEY_PREFERENCE, *found):
        if key_type in found:
            return found[key_type]
    raise SSHError(f"{known_hosts_file} has no host key for {host}.")


def _roots(changes: list[Change]) -> list[CanonicalPath]:
    """The top-level container of each change, read back to prove the session works after a commit."""
    roots = {paths.parse(change.path)[0] for change in changes}
    return [CanonicalPath(f"{root.module}:{root.name}") for root in sorted(roots, key=lambda root: root.name)]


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
        hostkey_verify: bool = True,
        known_hosts_file: str | None = None,
        timeout: int = 60,
        schema: CompiledSchema | None = None,
        confirm_timeout: int = 120,
    ):
        """Store connection settings.

        With `hostkey_verify`, the device's SSH host key must be in `known_hosts_file`, or in the user's
        `~/.ssh/known_hosts` when no file is given. `set_config` needs the device's compiled `schema` to render XML.
        """
        self.host = host
        self.schema = schema
        self.confirm_timeout = confirm_timeout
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
        self._known_hosts_file = known_hosts_file if hostkey_verify else None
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
        connect_args = self._connect_args
        if self._known_hosts_file:
            # ncclient reads only `~/.ssh/known_hosts`; pinning the key from the given file makes it accept that key
            # and no other.
            host_key = known_host_key(self._known_hosts_file, connect_args["host"], connect_args["port"])
            connect_args = {**connect_args, "hostkey_b64": host_key}
        return manager.connect(**connect_args)

    def discover(self) -> DiscoveredModules:
        """Return the running datastore's modules, from the first inventory form the server gives.

        `/yang-library` (RFC 8525) first, then `/modules-state` (RFC 7895), then the module capabilities of the
        `<hello>`, which servers without `ietf-yang-library`, such as Arista EOS, advertise instead.

        Raises:
            ValueError: When the server gives none of the three.
        """
        with self._session() as session:
            capabilities = list(session.server_capabilities)
            discovered = None
            for filter_, parse in (
                (YANG_LIBRARY_FILTER, discovery.parse_yang_library),
                (MODULES_STATE_FILTER, discovery.parse_modules_state),
            ):
                try:
                    discovered = parse(session.get(filter=("subtree", filter_)).data_xml, capabilities)
                    break
                # The server rejects a library it does not implement, or answers with no data for it.
                except (RPCError, ValueError):
                    continue
        if discovered is None:
            try:
                discovered = discovery.parse_netconf_hello(capabilities)
            except ValueError as error:
                raise ValueError(
                    "The server answers neither /yang-library nor /modules-state, and its hello advertises no modules."
                ) from error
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
        """Get the running configuration with one subtree-filtered `get-config` per path, on one session.

        One filter for all paths would be one request, but SR Linux answers a filter with an empty `<data>` when
        any of its selection nodes matches nothing, losing the paths that do match. The replies are returned
        inside one `<replies>` element and merged against the schema by `normalize.response_tree`.
        """
        if self._namespaces is None:
            self.discover()
        replies = []
        with self._session() as session:
            for path in paths_:
                # A complete `<filter>` element, so the subtree keeps its module namespaces.
                subtree = paths.to_netconf_subtree([path], self._namespaces)
                filter_ = f'<filter xmlns="{NETCONF_BASE_NS}" type="subtree">{subtree}</filter>'
                replies.append(_without_declaration(session.get_config(source="running", filter=filter_).data_xml))
        return RawResponse(encoding="xml", data=f"<replies>{''.join(replies)}</replies>".encode())

    def set_config(self, changes: list[Change], dry_run: bool = True) -> SetResult:
        """Apply `changes` through the candidate datastore with a confirmed commit (RFC 6241 sections 8.3, 8.4).

        The candidate is locked and cleared, every change is edited in, and the candidate is validated and
        committed with a confirm timeout. The changed paths are then read back over the same session; only if
        that works is the commit confirmed, so a change that cuts management access rolls back on the device
        when the timeout expires. Any error before the confirming commit discards the candidate, and cancels
        the pending commit, leaving the running configuration unchanged.

        With `dry_run`, or without changes, only the `<config>` elements are returned in `payload`.
        """
        if self.schema is None:
            raise remediation.RemediationError("The NETCONF adapter needs the device's compiled schema to push.")
        configs = remediation.netconf_configs(self.schema, changes)
        payload = "\n".join(configs)
        if dry_run or not changes:
            return SetResult(dry_run=dry_run, payload=payload)
        with self._session() as session, session.locked("candidate"):
            pending = False
            try:
                session.discard_changes()
                for config in configs:
                    session.edit_config(target="candidate", config=config)
                session.validate(source="candidate")
                session.commit(confirmed=True, timeout=str(self.confirm_timeout))
                pending = True
                self.get_config(_roots(changes))
                session.commit()
            except Exception:
                if pending:
                    session.cancel_commit()
                session.discard_changes()
                raise
        return SetResult(dry_run=False, payload=payload, committed=True, detail="Confirmed commit completed.")


def _without_declaration(xml: str) -> str:
    """`xml` without its `<?xml ...?>` declaration, so several replies can share one document."""
    return xml.split("?>", 1)[1] if xml.lstrip().startswith("<?xml") else xml
