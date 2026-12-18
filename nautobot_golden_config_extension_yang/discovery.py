"""Discover the YANG schema of a software version from one of its devices (ADR-0044, ADR-0048).

Discovery asks each protocol for its module inventory, picks the preferred protocol that answered, stores the source
of every module the device serves, compiles the whole release, stores its config paths as `YangPath` rows, and reads
each rule and catalog path once to record whether the device has data there. Only the chosen protocol's inventory
is stored.
"""

import hashlib
import json
import logging
from collections.abc import Callable, Iterable
from contextlib import ExitStack
from dataclasses import dataclass, field

from django.conf import settings
from django.core.cache import cache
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
from nautobot_golden_config_extension_yang.models import PATH_MAX_LENGTH, YangModule, YangPath, YangSchema
from nautobot_golden_config_extension_yang.rules import YangSetupError, checked_paths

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


def _platform_sources(platform) -> set[str]:
    """Return the hashes of the module sources the platform's schemas use."""
    return {
        entry["sha256"]
        for modules in YangSchema.objects.filter(software_version__platform=platform).values_list("modules", flat=True)
        for entry in modules
        if "sha256" in entry
    }


def _by_name(*module_lists: Iterable[DiscoveredModule]) -> dict[str, DiscoveredModule]:
    """Map module names to modules; an implemented revision wins over an import-only one of the same name."""
    modules = [module for modules in module_lists for module in modules]
    return {module.name: module for module in sorted(modules, key=lambda module: not module.import_only)}


def _unserved_note(names: list[str]) -> str:
    """Log line for advertised modules without a source, naming the first few."""
    shown = ", ".join(f"`{name}`" for name in names[:5])
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return (
        f"{len(names)} advertised module{'s' if len(names) != 1 else ''} without a source the device serves "
        f"{'were' if len(names) != 1 else 'was'} left out; nothing else imports them: {shown}{more}."
    )


def _compile_status(missing_imports: list[str], compiled) -> str:
    """Return the status of a compile: a missing import first, as the cause of the modules it takes down.

    A schema that compiled with some modules left out is partial; one where nothing compiled is an error.
    """
    if missing_imports:
        return CompileStatusChoices.MISSING_IMPORTS
    if compiled.errors:
        return CompileStatusChoices.PARTIAL if compiled.implemented else CompileStatusChoices.ERROR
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
        """Set how discovery treats stored sources and which schema it stores.

        `force` fetches every source again, checks it against stored sources of the same revision, and recompiles
        even when the module inventory is unchanged. `per_device_type` stores the schema for the device's software version and device type, for hardware whose
        deviations differ; otherwise the schema is the software version's.
        """
        self.logger = job_logger
        self.force = force
        self.per_device_type = per_device_type
        self.adapter_factory = adapter_factory

    def run(self, device: Device) -> DiscoveryOutcome:
        """Discover the schema of the device's software version from `device`.

        The paths read on the device are the catalog's paths plus the paths of the platform's JSON rules
        (`rules.checked_paths`).
        """
        outcome = DiscoveryOutcome()
        inventories = self._inventories(device, outcome)
        if not inventories:
            return outcome
        protocol = next(protocol for protocol in PROTOCOL_PREFERENCE if protocol in inventories)
        checked = self._parseable(checked_paths(device.platform), device)
        if not checked:
            self.logger.warning(
                "No catalog or rule paths for network driver `%s` to read on the device.",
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
                        device, protocol, inventories, outcome.answered, adapters, checked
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
        checked: list[str],
    ) -> tuple[YangSchema, bool]:
        """Create or update the version's schema, then read the checked paths on `device`."""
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

        if not created and not self.force and self._unchanged(yang_schema, protocol, modules):
            self.logger.info("%s: modules unchanged.", yang_schema, extra={"object": yang_schema})
            yang_schema.validated_save()
            self._verify(yang_schema, adapters[protocol], checked)
            return yang_schema, False

        fetched: dict[str, YangModule] = {}
        revisions = {name: module.revision for name, module in _by_name(inventory.modules, reported.modules).items()}
        reusable = _platform_sources(device.platform)

        def get_source(name: str) -> str | None:
            module = self._source(adapters, name, revisions.get(name), log, reusable)
            if module is None:
                return None
            fetched[name] = module
            return module.source

        # Every module the device advertises, and whatever those import or include that it does not advertise.
        sources, missing = schema.closure([module.name for module in inventory.modules], get_source)
        yang_schema.protocol = protocol
        yang_schema.modules = self._with_sources(modules, fetched)
        hashes = sorted((name, module.sha256) for name, module in fetched.items())
        inventory_fingerprint = yang_discovery.fingerprint(inventory)
        yang_schema.fingerprint = hashlib.sha256(json.dumps([inventory_fingerprint, hashes]).encode()).hexdigest()
        features = {feature for module in reported.modules for feature in module.features}
        # An advertised module that the device does not serve and nothing imports takes nothing else down with it:
        # SR Linux advertises its operational `tools` modules but serves none of them.
        imported = {name for source in sources.values() for name in schema.dependencies(source)}
        unserved = sorted(missing - imported)
        if unserved:
            log.append(_unserved_note(unserved))
        with schema.compile_modules(sources, dict.fromkeys(sources, features)) as compiled:
            yang_schema.missing_imports = sorted((missing & imported) | set(compiled.missing))
            yang_schema.compile_status = _compile_status(yang_schema.missing_imports, compiled)
            yang_schema.compile_log = "\n".join([*log, *compiled.warnings, *compiled.errors])
            config_nodes = [info for info in compiled.index().values() if info.config]
        yang_schema.validated_save()
        path_count = self._store_paths(yang_schema, config_nodes)
        self.logger.info(
            "%s %s over %s: %s modules, %s sources, %s config paths, compile %s.",
            "Created" if created else "Updated",
            yang_schema,
            protocol,
            len(inventory.modules),
            len(fetched),
            path_count,
            yang_schema.compile_status,
            extra={"object": yang_schema},
        )
        self._verify(yang_schema, adapters[protocol], checked)
        return yang_schema, created

    def _store_paths(self, yang_schema: YangSchema, config_nodes: list[schema.PathInfo]) -> int:
        """Replace the schema's `YangPath` rows with its config nodes; return how many were stored."""
        too_long = [info.path for info in config_nodes if len(info.path) > PATH_MAX_LENGTH]
        if too_long:
            self.logger.warning(
                "%s: left out %s paths longer than %s characters, starting with `%s`.",
                yang_schema,
                len(too_long),
                PATH_MAX_LENGTH,
                too_long[0],
                extra={"object": yang_schema},
            )
        # A parent's path is a prefix of its children's, so in path order every parent comes before its children;
        # MySQL checks each row's parent as it is inserted.
        rows: dict[str, YangPath] = {}
        for info in sorted(config_nodes, key=lambda info: info.path):
            if len(info.path) > PATH_MAX_LENGTH:
                continue
            rows[info.path] = YangPath(
                yang_schema=yang_schema,
                parent=rows.get(info.path.rpartition("/")[0]),
                path=info.path,
                kind=info.kind,
                type=info.type or "",
                module=info.module,
                description=info.description,
            )
        yang_schema.paths.all().delete()
        YangPath.objects.bulk_create(rows.values(), batch_size=1000)
        # Bulk creation skips the signal that clears the tree's cached depth.
        cache.delete(YangPath.objects.max_depth_cache_key)
        return len(rows)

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
        """Mark the modules with a stored source with its hash; submodules and other fetched modules are added."""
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

    def _parseable(self, checked: list[str], device: Device) -> list[str]:
        """Return the checked paths that parse; a malformed rule path is logged and left out, not a failed run."""
        parseable = []
        for path in checked:
            try:
                canonical_paths.parse(path)
            except canonical_paths.PathError as error:
                self.logger.warning("Skipping rule path `%s`: %s", path, error, extra={"object": device})
                continue
            parseable.append(path)
        return parseable

    @staticmethod
    def _unchanged(yang_schema: YangSchema, protocol: str, modules: list[dict]) -> bool:
        """Return whether the stored schema has the same inventory over the same protocol, and its paths.

        A schema stored before discovery kept paths (ADR-0048) has none, so it is rebuilt.
        """
        if yang_schema.protocol != protocol:
            return False
        # Entries without `features` are fetched modules the device does not advertise, such as submodules.
        stored = [
            {key: value for key, value in entry.items() if key != "sha256"}
            for entry in yang_schema.modules
            if "features" in entry
        ]
        return stored == modules and yang_schema.paths.exists()

    def _source(  # pylint: disable=too-many-arguments  # one module's lookup, with the platform's stored sources
        self, adapters: dict, name: str, revision: str | None, log: list[str], reusable: set[str]
    ) -> YangModule | None:
        """Return the module with source for `name`: stored, fetched, or a stored fallback.

        A stored source of the same revision comes first, then the device, then any stored revision when the device
        does not serve the module. Unless `force` is set, a stored source of the same name and revision that a schema
        of the same platform uses (`reusable`, by hash) is used without fetching it, because consecutive releases
        share most of their modules. Another platform's copy is not reused: vendors change modules such as
        OpenConfig's without changing their revision. Only a fetch can find a source changed without a new
        revision, so `force` fetches every module and checks it against the stored ones.
        """
        if revision and not self.force:
            stored = YangModule.objects.filter(name=name, revision=revision, sha256__in=reusable)
            stored = stored.order_by("-created").first()
            if stored is not None:
                return stored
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
                # Not `name@revision`: Nautobot's log sanitizer redacts what looks like an email address.
                message = f"`{module.name}` ({module.revision}) has the same revision as a stored module but a different source."
                log.append(message)
                self.logger.warning(message, extra={"object": module})
        return module

    def _verify(self, yang_schema: YangSchema, adapter, checked: list[str]) -> None:
        """Read each checked path through `adapter` and store what was there."""
        known = {
            row.path: row
            for row in yang_schema.paths.filter(path__in={canonical_paths.keyless(path) for path in checked})
        }
        statuses = {}
        now = timezone.now().isoformat()
        for path in checked:
            row = known.get(canonical_paths.keyless(path))
            entry = {"status": PathStatusChoices.NOT_IN_SCHEMA, "kind": "", "type": "", "detail": "", "checked": now}
            if row is None:
                entry["detail"] = f"{yang_schema} has no config node at this path."
            else:
                entry.update(kind=row.kind, type=row.type)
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
            ", ".join(f"{count} {status}" for status, count in sorted(counts.items())) or "none to read",
            extra={"object": yang_schema},
        )
