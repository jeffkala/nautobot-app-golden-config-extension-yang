"""Discover the YANG schema of a software version from one of its devices (ADR-0044).

Discovery asks each protocol for its module inventory, picks the preferred protocol that answered, fetches the
sources of the modules the scope paths need, compiles them, and reads each scope path once to record whether
the device has data there. Only the chosen protocol's inventory is stored.
"""

import hashlib
import json
import logging
from collections.abc import Callable, Iterable
from contextlib import ExitStack
from dataclasses import dataclass, field

from django.conf import settings
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone
from django.utils.module_loading import import_string
from nautobot.dcim.models import Device
from nautobot_plugin_nornir.constants import NORNIR_SETTINGS
from yang_adapters import discovery as yang_discovery
from yang_adapters import paths as canonical_paths
from yang_adapters import schema
from yang_adapters.adapters import GnmiAdapter, NetconfAdapter, RestconfAdapter
from yang_adapters.probe import has_data
from yang_adapters.types import DiscoveredModule, DiscoveredModules

from nautobot_golden_config_extension_yang.choices import CompileStatusChoices, PathStatusChoices, ProtocolChoices
from nautobot_golden_config_extension_yang.compiled import using_schema
from nautobot_golden_config_extension_yang.models import YangModule, YangSchema
from nautobot_golden_config_extension_yang.rules import YangSetupError, scope_paths

logger = logging.getLogger(__name__)

# The protocol a schema uses for backups and remediation: the first of these that answers.
PROTOCOL_PREFERENCE = (ProtocolChoices.GNMI, ProtocolChoices.NETCONF, ProtocolChoices.RESTCONF)
# Verification settings per protocol, as adapter arguments; connection options can turn verification on.
VERIFICATION_DEFAULTS = {
    ProtocolChoices.GNMI: {"verify": False, "ca_file": None},
    ProtocolChoices.NETCONF: {"hostkey_verify": False, "known_hosts_file": None},
    ProtocolChoices.RESTCONF: {"verify": False, "ca_file": None},
}


def device_credentials(device: Device) -> tuple[str, str]:
    """Return the username and password for `device` from the nautobot-plugin-nornir credentials class."""
    credentials_class = import_string(NORNIR_SETTINGS["credentials"])
    params = NORNIR_SETTINGS.get("credentials_params")
    credentials = credentials_class(params=params) if params else credentials_class()
    username, password, _ = credentials.get_device_creds(device)
    return username, password


def connection_options(device: Device, protocol: str) -> dict:
    """Return the verification settings for `device` over `protocol`, with verification off unless they turn it on.

    They are the protocol's `extras` in nautobot-plugin-nornir's `connection_options`, read the way its inventory
    reads them: from `PLUGINS_CONFIG`, overridden per protocol by the device's config context when
    `use_config_context.connection_options` is on (ADR-0041).

    Raises:
        YangSetupError: When the `extras` hold a key the adapter does not take.
    """
    plugin_config = settings.PLUGINS_CONFIG.get("nautobot_plugin_nornir", {})
    options = plugin_config.get("connection_options") or {}
    if plugin_config.get("use_config_context", {}).get("connection_options"):
        context = device.get_config_context().get("nautobot_plugin_nornir", {}).get("connection_options") or {}
        options = {**options, **context}
    extras = (options.get(protocol) or {}).get("extras") or {}
    defaults = VERIFICATION_DEFAULTS[protocol]
    unknown = sorted(set(extras) - set(defaults))
    if unknown:
        raise YangSetupError(
            f"Unknown {protocol} connection option for {device}: {', '.join(unknown)}. "
            f"Use {', '.join(sorted(defaults))}."
        )
    return {**defaults, **extras}


def open_adapter(device: Device, protocol: str, gnmi_origin: str | None = None, compiled=None):
    """Return an adapter for `device` over `protocol`.

    `gnmi_origin` overrides the per-path default gNMI origin. `compiled` is the device's schema, which the NETCONF
    adapter needs to render configuration XML for `set_config`.

    Raises:
        YangSetupError: When the device has no primary IP address.
    """
    address = device.primary_ip4 or device.primary_ip6
    if address is None:
        raise YangSetupError(f"{device} has no primary IP address.")
    host = str(address.host)
    username, password = device_credentials(device)
    options = connection_options(device, protocol)
    if protocol == ProtocolChoices.GNMI:
        return GnmiAdapter(host, username, password, origin=gnmi_origin, **options)
    if protocol == ProtocolChoices.NETCONF:
        return NetconfAdapter(host, username, password, schema=compiled, **options)
    if protocol == ProtocolChoices.RESTCONF:
        return RestconfAdapter(host, username, password, **options)
    raise ValueError(f"No adapter for protocol {protocol}.")


def representative_devices(devices: Iterable[Device], per_device_type: bool = False) -> list[Device]:
    """Return the first device, by name, per software version (and device type) among devices discovery can reach."""
    chosen: dict = {}
    # A queryset filters as a subquery; a list of devices is reduced to its primary keys.
    selected = devices if isinstance(devices, QuerySet) else [device.pk for device in devices]
    reachable = (
        Device.objects.filter(pk__in=selected, software_version__isnull=False)
        .filter(Q(primary_ip4__isnull=False) | Q(primary_ip6__isnull=False))
        .exclude(platform__network_driver="")
        .select_related("software_version", "platform", "primary_ip4", "primary_ip6")
        .order_by("name")
    )
    for device in reachable:
        key = (device.software_version_id, device.device_type_id if per_device_type else None)
        chosen.setdefault(key, device)
    return list(chosen.values())


def _by_name(*module_lists: Iterable[DiscoveredModule]) -> dict[str, DiscoveredModule]:
    """Map module names to modules; an implemented revision wins over an import-only one of the same name."""
    modules = [module for modules in module_lists for module in modules]
    return {module.name: module for module in sorted(modules, key=lambda module: not module.import_only)}


def _compile_status(missing_imports: list[str], errors: Iterable[str]) -> str:
    """A missing import also makes libyang reject the importing module, so it is reported as the cause."""
    if missing_imports:
        return CompileStatusChoices.MISSING_IMPORTS
    if errors:
        return CompileStatusChoices.ERROR
    return CompileStatusChoices.OK


def _error_text(error: Exception) -> str:
    return str(error) or type(error).__name__


@dataclass
class DiscoveryOutcome:
    """What discovery did for one device."""

    schema: YangSchema | None = None
    created: bool = False
    answered: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)


class SchemaDiscovery:  # pylint: disable=too-few-public-methods  # one entry point, `run`
    """Discover, compile and verify the YANG schema of representative devices' software versions."""

    def __init__(
        self,
        job_logger: logging.Logger = logger,
        *,
        force: bool = False,
        per_device_type: bool = False,
        adapter_factory: Callable[[Device, str], object] = open_adapter,
    ):
        """`force` re-fetches and recompiles even when the module inventory is unchanged.

        `per_device_type` stores the schema for the device's software version and device type, for hardware whose
        deviations differ; otherwise the schema is the software version's.
        """
        self.logger = job_logger
        self.force = force
        self.per_device_type = per_device_type
        self.adapter_factory = adapter_factory

    def run(self, device: Device) -> DiscoveryOutcome:
        """Discover the schema of the device's software version from `device`.

        The scope is the catalog's paths plus the paths of the platform's JSON rules (`rules.scope_paths`).
        """
        outcome = DiscoveryOutcome()
        inventories = self._inventories(device, outcome)
        if not inventories:
            return outcome
        protocol = next(protocol for protocol in PROTOCOL_PREFERENCE if protocol in inventories)
        scope = self._parseable(scope_paths(device.platform), device)
        if not scope:
            self.logger.warning(
                "No catalog or rule paths for network driver `%s`; only the module inventory is stored.",
                device.platform.network_driver,
                extra={"object": device},
            )
        try:
            # Sources come from the chosen protocol, else from NETCONF, which serves them on SR Linux.
            source_protocols = list(dict.fromkeys(p for p in (protocol, ProtocolChoices.NETCONF) if p in inventories))
            with ExitStack() as stack:
                adapters = {p: stack.enter_context(self.adapter_factory(device, p)) for p in source_protocols}
                with transaction.atomic():
                    outcome.schema, outcome.created = self._store(
                        device, protocol, inventories, outcome.answered, adapters, scope
                    )
        # Device I/O raises transport-specific errors (gRPC, SSH, RPC); the job reports them per device.
        except Exception as error:  # pylint: disable=broad-exception-caught
            outcome.errors[protocol] = _error_text(error)
            self.logger.error(
                "Discovery over %s failed: %s", protocol, outcome.errors[protocol], extra={"object": device}
            )
        return outcome

    def _inventories(self, device: Device, outcome: DiscoveryOutcome) -> dict[str, DiscoveredModules]:
        """Ask every protocol for its module inventory; the ones that answer are kept in memory only."""
        inventories = {}
        for protocol in PROTOCOL_PREFERENCE:
            try:
                with self.adapter_factory(device, protocol) as adapter:
                    inventories[protocol] = adapter.discover()
                outcome.answered.append(protocol)
            # One protocol not answering (not enabled, refused, timed out) is normal; the others are still tried.
            except Exception as error:  # pylint: disable=broad-exception-caught
                outcome.errors[protocol] = _error_text(error)
                self.logger.info("%s did not answer: %s", protocol, outcome.errors[protocol], extra={"object": device})
        if not inventories:
            self.logger.error("No YANG protocol answered.", extra={"object": device})
        return inventories

    def _store(  # pylint: disable=too-many-arguments,too-many-locals  # one discovery's inputs
        self,
        device: Device,
        protocol: str,
        inventories: dict[str, DiscoveredModules],
        answered: list[str],
        adapters: dict,
        scope: list[str],
    ) -> tuple[YangSchema, bool]:
        """Create or update the version's schema, then verify the scope paths on `device`."""
        inventory = inventories[protocol]
        # gNMI reports no features or deviations; NETCONF on the same device does.
        reported = inventories.get(ProtocolChoices.NETCONF, inventory)
        log = []
        if protocol == ProtocolChoices.GNMI:
            if ProtocolChoices.NETCONF in inventories:
                log.append("gNMI reports no features or deviations; used those NETCONF reported for this device.")
            else:
                log.append("gNMI reports no features or deviations and NETCONF did not answer; compiled without them.")
        modules = self._module_entries(inventory, reported)
        device_type = device.device_type if self.per_device_type else None
        yang_schema = YangSchema.objects.filter(
            software_version=device.software_version, device_type=device_type
        ).first()
        created = yang_schema is None
        if created:
            yang_schema = YangSchema(software_version=device.software_version, device_type=device_type)
        yang_schema.protocols = list(answered)
        yang_schema.discovered_from = device
        yang_schema.discovered_at = timezone.now()

        if not created and not self.force and self._unchanged(yang_schema, protocol, modules, scope):
            self.logger.info("%s: modules unchanged.", yang_schema, extra={"object": yang_schema})
            yang_schema.validated_save()
            self._verify(yang_schema, adapters[protocol], scope)
            return yang_schema, False

        fetched: dict[str, YangModule] = {}
        revisions = {name: module.revision for name, module in _by_name(inventory.modules, reported.modules).items()}

        def get_source(name: str) -> str | None:
            module = self._source(adapters, name, revisions.get(name), log)
            if module is None:
                return None
            fetched[name] = module
            return module.source

        sources, missing = schema.closure(schema.scope_roots(scope, reported.modules), get_source)
        yang_schema.protocol = protocol
        yang_schema.modules = self._with_sources(modules, fetched)
        hashes = sorted((name, module.sha256) for name, module in fetched.items())
        inventory_fingerprint = yang_discovery.fingerprint(inventory)
        yang_schema.fingerprint = hashlib.sha256(json.dumps([inventory_fingerprint, hashes]).encode()).hexdigest()
        features = {feature for module in reported.modules for feature in module.features}
        with schema.compile_modules(sources, dict.fromkeys(sources, features)) as compiled:
            yang_schema.missing_imports = sorted(missing | set(compiled.missing))
            yang_schema.compile_status = _compile_status(yang_schema.missing_imports, compiled.errors)
            yang_schema.compile_log = "\n".join([*log, *compiled.warnings, *compiled.errors])
            index = compiled.index()
        yang_schema.validated_save()
        self.logger.info(
            "%s %s over %s: %s modules, %s in scope, compile %s.",
            "Created" if created else "Updated",
            yang_schema,
            protocol,
            len(inventory.modules),
            len(fetched),
            yang_schema.compile_status,
            extra={"object": yang_schema},
        )
        self._verify(yang_schema, adapters[protocol], scope, index)
        return yang_schema, created

    @staticmethod
    def _module_entries(inventory: DiscoveredModules, reported: DiscoveredModules) -> list[dict]:
        """Return the stored inventory: each advertised module with the features and deviations the device reports."""
        details = _by_name(reported.modules)
        entries = []
        for advertised in inventory.modules:
            module = details.get(advertised.name, advertised)
            entries.append(
                {
                    "name": advertised.name,
                    "revision": advertised.revision or "",
                    "features": sorted(module.features),
                    "deviations": sorted(module.deviations),
                    "import_only": advertised.import_only,
                }
            )
        return entries

    @staticmethod
    def _with_sources(entries: list[dict], fetched: dict[str, YangModule]) -> list[dict]:
        """Mark the in-scope modules with their source's hash; submodules and other fetched modules are added."""
        result, used = [], set()
        for entry in entries:
            module = fetched.get(entry["name"])
            matches = module is not None and (not entry["revision"] or module.revision == entry["revision"])
            if matches and entry["name"] not in used:
                entry = {**entry, "revision": module.revision, "sha256": module.sha256}
                used.add(entry["name"])
            result.append(entry)
        result.extend(
            {"name": name, "revision": module.revision, "sha256": module.sha256}
            for name, module in sorted(fetched.items())
            if name not in used
        )
        return result

    def _parseable(self, scope: list[str], device: Device) -> list[str]:
        """Return the scope paths that parse; a malformed rule path is logged and left out, not a failed run."""
        parseable = []
        for path in scope:
            try:
                canonical_paths.parse(path)
            except canonical_paths.PathError as error:
                self.logger.warning("Skipping rule path `%s`: %s", path, error, extra={"object": device})
                continue
            parseable.append(path)
        return parseable

    def _unchanged(self, yang_schema: YangSchema, protocol: str, modules: list[dict], scope: list[str]) -> bool:
        """Return whether the stored schema has the same inventory and every module the scope needs.

        A schema that lacks a module the scope now names (a new rule path) is rebuilt, so the module is fetched.
        """
        if yang_schema.protocol != protocol:
            return False
        # Entries without `features` are fetched modules the device does not advertise, such as submodules.
        stored = [
            {key: value for key, value in entry.items() if key != "sha256"}
            for entry in yang_schema.modules
            if "features" in entry
        ]
        if stored != modules:
            return False
        advertised = {entry["name"] for entry in modules}
        in_scope = {name for name, _, _ in yang_schema.module_keys}
        needed = {segment.module for path in scope for segment in canonical_paths.parse(path)} & advertised
        if not needed <= in_scope:
            self.logger.info(
                "%s: new paths need %s; fetching.",
                yang_schema,
                ", ".join(sorted(needed - in_scope)),
                extra={"object": yang_schema},
            )
            return False
        return True

    def _source(self, adapters: dict, name: str, revision: str | None, log: list[str]) -> YangModule | None:
        """Return the module with source for `name`: fetched from the device, else one an earlier run stored."""
        text = None
        for adapter in adapters.values():
            text = adapter.fetch_schema(name, revision)
            if text is not None:
                break
        if text is None:
            stored = YangModule.objects.filter(name=name)
            if revision:
                stored = stored.filter(revision=revision)
            return stored.order_by("-revision", "-created").first()
        revision = revision or schema.source_revision(text) or ""
        sha256 = hashlib.sha256(text.encode()).hexdigest()
        module = YangModule.objects.filter(name=name, revision=revision, sha256=sha256).first()
        if module is None:
            module = YangModule(name=name, revision=revision, sha256=sha256, source=text)
            module.validated_save()
            if module.conflicting_revisions.exists():
                message = f"`{module}` has the same revision as a stored module but a different source."
                log.append(message)
                self.logger.warning(message, extra={"object": module})
        return module

    def _verify(self, yang_schema: YangSchema, adapter, scope: list[str], index: dict | None = None) -> None:
        """Read each scope path through `adapter` and store what was there."""
        if index is None:
            with using_schema(yang_schema) as compiled:
                index = compiled.index()
        statuses = {}
        now = timezone.now().isoformat()
        for path in scope:
            info = index.get(canonical_paths.keyless(path))
            entry = {"status": PathStatusChoices.NOT_IN_SCHEMA, "kind": "", "type": "", "detail": "", "checked": now}
            if info is None:
                entry["detail"] = f"{yang_schema} does not have this path."
            else:
                entry.update(kind=info.kind, type=info.type or "")
                try:
                    response = adapter.get_config([path])
                    entry["status"] = PathStatusChoices.VERIFIED if has_data(response) else PathStatusChoices.EMPTY
                # A path the device rejects is a result to record, not a reason to stop reading the others.
                except Exception as error:  # pylint: disable=broad-exception-caught
                    entry.update(status=PathStatusChoices.ERROR, detail=_error_text(error))
            statuses[path] = entry
        yang_schema.path_status = statuses
        yang_schema.validated_save()
        counts = {}
        for entry in statuses.values():
            counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        self.logger.info(
            "%s paths: %s.",
            yang_schema,
            ", ".join(f"{count} {status}" for status, count in sorted(counts.items())) or "none in scope",
            extra={"object": yang_schema},
        )
