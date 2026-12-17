"""Discover the YANG schema a device runs, store it, and bind it to the device's software version (SPEC 6.1)."""

import hashlib
import json
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils.module_loading import import_string
from nautobot.dcim.models import Device
from nautobot_plugin_nornir.constants import NORNIR_SETTINGS
from yang_adapters import discovery as yang_discovery
from yang_adapters import paths as canonical_paths
from yang_adapters import schema
from yang_adapters.adapters import GnmiAdapter, NetconfAdapter, RestconfAdapter
from yang_adapters.types import DiscoveredModule, DiscoveredModules

from nautobot_golden_config_extension_yang.choices import (
    AdoptionStatusChoices,
    CompileStatusChoices,
    ModuleOriginChoices,
    ProtocolChoices,
)
from nautobot_golden_config_extension_yang.models import (
    ModuleAdoption,
    SchemaBinding,
    SchemaMember,
    SchemaSet,
    TrackedPath,
    YangModule,
    YangPlatformSetting,
)
from nautobot_golden_config_extension_yang.rules import YangSetupError, scope_paths

logger = logging.getLogger(__name__)

# NETCONF runs first: it serves module source and reports features and deviations, which gNMI cannot.
DISCOVERY_ORDER = (ProtocolChoices.NETCONF, ProtocolChoices.GNMI, ProtocolChoices.RESTCONF)
# Preferred protocol for rules when a platform supports several (MH-8).
PROTOCOL_PREFERENCE = (ProtocolChoices.GNMI, ProtocolChoices.NETCONF, ProtocolChoices.RESTCONF)
# Verification settings per protocol, as adapter arguments; connection options can turn verification on.
VERIFICATION_DEFAULTS = {
    ProtocolChoices.GNMI: {"verify": False, "ca_file": None},
    ProtocolChoices.NETCONF: {"hostkey_verify": False, "known_hosts_file": None},
    ProtocolChoices.RESTCONF: {"verify": False, "ca_file": None},
}
REVIEWED = (AdoptionStatusChoices.ADOPTED, AdoptionStatusChoices.IGNORED, AdoptionStatusChoices.NEEDS_REVIEW)
# A review diff is for people; beyond this many changes it lists the first ones and the total.
MAX_REVIEW_CHANGES = 200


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


def representative_devices(devices: Iterable[Device]) -> list[Device]:
    """Return the first device, by name, per software version among devices discovery can reach."""
    chosen: dict = {}
    reachable = (
        Device.objects.filter(pk__in=[device.pk for device in devices], software_version__isnull=False)
        .filter(Q(primary_ip4__isnull=False) | Q(primary_ip6__isnull=False))
        .exclude(platform__network_driver="")
        .select_related("software_version", "platform", "primary_ip4", "primary_ip6")
        .order_by("name")
    )
    for device in reachable:
        chosen.setdefault(device.software_version_id, device)
    return list(chosen.values())


def compile_schema_set(schema_set: SchemaSet) -> schema.CompiledSchema:
    """Compile a SchemaSet's stored in-scope sources with the features its members report."""
    members = schema_set.members.select_related("module")
    sources = {member.module.name: member.module.source for member in members if member.in_scope}
    sources = {name: source for name, source in sources.items() if source}
    features = {feature for member in members for feature in member.features}
    return schema.compile_modules(sources, dict.fromkeys(sources, features))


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


@dataclass
class _Scope:
    """The catalog's modules as fetched for one SchemaSet."""

    fetched: dict[str, YangModule]
    sources: dict[str, str]
    missing: set[str]
    fingerprint: str


@dataclass
class ProtocolOutcome:  # pylint: disable=too-few-public-methods
    """What discovery found for one device over one protocol."""

    protocol: str
    schema_set: SchemaSet | None = None
    created: bool = False
    error: str = ""


class SchemaDiscovery:  # pylint: disable=too-few-public-methods  # one entry point, `run`
    """Discover, compile and bind schema sets for representative devices."""

    def __init__(
        self,
        job_logger: logging.Logger = logger,
        *,
        force: bool = False,
        adapter_factory: Callable[[Device, str], object] = open_adapter,
    ):
        """`force` re-fetches and recompiles even when the module set is already stored."""
        self.logger = job_logger
        self.force = force
        self.adapter_factory = adapter_factory
        self._catalog_indexes: dict = {}
        self._device_modules: dict[str, YangModule] = {}

    def run(self, device: Device) -> list[ProtocolOutcome]:
        """Discover `device` over every protocol, then set its platform's default protocol.

        The scope is the catalog's paths plus the paths of the platform's YANG rules (`rules.scope_paths`).
        """
        catalog = scope_paths(device.platform.network_driver)
        if not catalog:
            self.logger.warning(
                "No catalog paths for network driver `%s`; only the module inventory is stored.",
                device.platform.network_driver,
                extra={"object": device},
            )
        outcomes = []
        metadata = None
        self._device_modules = {}
        for protocol in DISCOVERY_ORDER:
            outcome = ProtocolOutcome(protocol)
            # Rows created in a rolled-back attempt must not leak into the next protocol.
            device_modules, catalog_indexes = dict(self._device_modules), dict(self._catalog_indexes)
            try:
                with self.adapter_factory(device, protocol) as adapter:
                    inventory = adapter.discover()
                    if protocol == ProtocolChoices.NETCONF:
                        metadata = inventory
                    with transaction.atomic():
                        outcome.schema_set, outcome.created = self._schema_set(
                            device, adapter, inventory, metadata, catalog
                        )
                        previous = self._bind(device, protocol, outcome.schema_set)
                        self._adopt(outcome.schema_set, previous, catalog)
            # Device I/O raises transport-specific errors (gRPC, SSH, RPC); one protocol failing must not stop the other.
            except Exception as error:  # pylint: disable=broad-exception-caught
                self._device_modules, self._catalog_indexes = device_modules, catalog_indexes
                outcome.schema_set, outcome.created = None, False
                outcome.error = str(error) or type(error).__name__
                self.logger.warning("%s discovery failed: %s", protocol, outcome.error, extra={"object": device})
            outcomes.append(outcome)
        self._set_platform_default(device, outcomes)
        return outcomes

    def _schema_set(
        self,
        device: Device,
        adapter,
        inventory: DiscoveredModules,
        metadata: DiscoveredModules | None,
        catalog: list[str],
    ) -> tuple[SchemaSet, bool]:
        """Return the SchemaSet for `inventory`, creating (or with `force`, rebuilding) it.

        A version already bound to a set with the same inventory is not fetched again. Otherwise the in-scope
        sources are fetched and hashed into the fingerprint, so a source changed under an unchanged revision
        yields a new SchemaSet (MH-7) instead of reusing another version's.
        """
        inventory_fingerprint = yang_discovery.fingerprint(inventory)
        existing = None if self.force else self._unchanged(device, inventory.protocol, inventory_fingerprint, catalog)
        if existing is not None:
            self.logger.info("%s is unchanged.", existing, extra={"object": existing})
            return existing, False

        log = []
        if inventory.protocol == ProtocolChoices.GNMI:
            if metadata is None:
                log.append("gNMI reports no features or deviations and NETCONF failed; compiled without them.")
            else:
                log.append("gNMI reports no features or deviations; used those NETCONF reported for this device.")
        reported = metadata or inventory
        scope = self._fetch_scope(adapter, inventory, reported, catalog, log, inventory_fingerprint)
        existing = SchemaSet.objects.filter(fingerprint=scope.fingerprint).first()
        if existing and not self.force:
            self.logger.info("Reused %s: same modules and sources.", existing, extra={"object": existing})
            return existing, False

        schema_set = existing or SchemaSet(
            fingerprint=scope.fingerprint,
            inventory_fingerprint=inventory_fingerprint,
            protocol=inventory.protocol,
            discovered_from=device,
        )
        features = dict.fromkeys(scope.sources, {f for module in reported.modules for f in module.features})
        with schema.compile_modules(scope.sources, features) as compiled:
            schema_set.missing_imports = sorted(scope.missing | set(compiled.missing))
            schema_set.compile_status = _compile_status(schema_set.missing_imports, compiled.errors)
            schema_set.compile_log = "\n".join([*log, *compiled.warnings, *compiled.errors])
            schema_set.validated_save()
            schema_set.members.all().delete()
            schema_set.tracked_paths.all().delete()
            self._members(schema_set, inventory, reported, scope.fetched)
            self._tracked_paths(schema_set, compiled.index(), catalog)
            self._catalog_indexes[schema_set.pk] = compiled.paths_under(catalog)
        self.logger.info(
            "%s %s: %s modules, %s in scope, compile %s.",
            "Rebuilt" if existing else "Created",
            schema_set,
            len(inventory.modules),
            len(scope.fetched),
            schema_set.compile_status,
            extra={"object": schema_set},
        )
        return schema_set, existing is None

    def _unchanged(
        self, device: Device, protocol: str, inventory_fingerprint: str, catalog: list[str]
    ) -> SchemaSet | None:
        """Return the SchemaSet the device's version is bound to, if the device still advertises the same set.

        A set that lacks a module the scope now names (a new rule path) is not reused, so the module is fetched.
        """
        binding = (
            SchemaBinding.objects.filter(
                software_version=device.software_version, protocol=protocol, device_type__isnull=True
            )
            .select_related("schema_set")
            .first()
        )
        if binding is None or binding.schema_set.inventory_fingerprint != inventory_fingerprint:
            return None
        in_scope = set(binding.schema_set.members.filter(in_scope=True).values_list("module__name", flat=True))
        advertised = set(binding.schema_set.members.values_list("module__name", flat=True))
        needed = {segment.module for path in catalog for segment in canonical_paths.parse(path)} & advertised
        if not needed <= in_scope:
            self.logger.info(
                "%s: new paths in scope need %s; fetching.",
                binding.schema_set,
                ", ".join(sorted(needed - in_scope)),
                extra={"object": binding.schema_set},
            )
            return None
        return binding.schema_set

    def _fetch_scope(  # pylint: disable=too-many-arguments  # all inputs of one fetch
        self,
        adapter,
        inventory: DiscoveredModules,
        reported: DiscoveredModules,
        catalog: list[str],
        log: list[str],
        inventory_fingerprint: str,
    ) -> _Scope:
        """Fetch the catalog's modules and their import closure, and fingerprint them with the inventory."""
        fetched: dict[str, YangModule] = {}
        revisions = {name: module.revision for name, module in _by_name(inventory.modules, reported.modules).items()}

        def get_source(name: str) -> str | None:
            module = self._source(adapter, name, revisions.get(name), log)
            if module is None:
                return None
            fetched[name] = module
            return module.source

        sources, missing = schema.closure(schema.scope_roots(catalog, reported.modules), get_source)
        hashes = sorted((name, module.sha256) for name, module in fetched.items())
        fingerprint = hashlib.sha256(json.dumps([inventory_fingerprint, hashes]).encode()).hexdigest()
        return _Scope(fetched, sources, missing, fingerprint)

    def _source(self, adapter, name: str, revision: str | None, log: list[str]) -> YangModule | None:
        """Return the module with source for `name`.

        Fetched from the device when the protocol serves source; otherwise the module this device served over
        another protocol in this run, else one stored by an earlier run.
        """
        text = adapter.fetch_schema(name, revision)
        if text is None:
            if name in self._device_modules:
                return self._device_modules[name]
            stored = YangModule.objects.filter(name=name).exclude(source="")
            if revision:
                stored = stored.filter(revision=revision)
            return stored.order_by("-revision", "-created").first()
        revision = revision or schema.source_revision(text) or ""
        sha256 = hashlib.sha256(text.encode()).hexdigest()
        module = YangModule.objects.filter(name=name, revision=revision, sha256=sha256).first()
        if module is None:
            module = YangModule(
                name=name, revision=revision, sha256=sha256, source=text, origin=ModuleOriginChoices.DEVICE
            )
            module.validated_save()
            if module.conflicting_revisions.exists():
                message = f"{module}: same revision as a stored module, different source (MH-7)."
                log.append(message)
                self.logger.warning(message, extra={"object": module})
        self._device_modules[name] = module
        return module

    @staticmethod
    def _inventory_module(module: DiscoveredModule) -> YangModule:
        """Return the stored row for an advertised module outside the catalog scope."""
        revision = module.revision or ""
        stored = YangModule.objects.filter(name=module.name, revision=revision).order_by("-sha256").first()
        if stored is None:
            stored = YangModule(
                name=module.name,
                revision=revision,
                namespace=module.namespace or "",
                organization=module.organization or "",
            )
            stored.validated_save()
        return stored

    def _members(
        self,
        schema_set: SchemaSet,
        inventory: DiscoveredModules,
        reported: DiscoveredModules,
        fetched: dict[str, YangModule],
    ) -> None:
        """Store every advertised module; the revision that was fetched points at the module with source."""
        reported_by_name = _by_name(reported.modules)
        rows = []
        used = set()
        for advertised in inventory.modules:
            details = reported_by_name.get(advertised.name, advertised)
            module = fetched.get(advertised.name)
            in_scope = module is not None and (not advertised.revision or module.revision == advertised.revision)
            if not in_scope:
                module = self._inventory_module(advertised)
            if module.pk in used:
                continue
            used.add(module.pk)
            if not module.namespace and advertised.namespace:
                module.namespace = advertised.namespace
                module.organization = advertised.organization or ""
                module.validated_save()
            rows.append(
                SchemaMember(
                    schema_set=schema_set,
                    module=module,
                    features=list(details.features),
                    deviations=list(details.deviations),
                    is_import_only=advertised.import_only,
                    in_scope=in_scope,
                )
            )
        # Submodules, and modules served under another revision than advertised, are in scope too.
        rows.extend(
            SchemaMember(schema_set=schema_set, module=module, in_scope=True)
            for module in fetched.values()
            if module.pk not in used
        )
        # Hundreds of inventory rows per SchemaSet; they are discovery output, not user changes to log.
        SchemaMember.objects.bulk_create(rows)

    def _tracked_paths(self, schema_set: SchemaSet, index: dict, catalog: list[str]) -> None:
        """Track each scope path (catalog and rule paths) the compiled schema has."""
        for path in catalog:
            info = index.get(path)
            if info is None:
                self.logger.info("%s does not support %s.", schema_set, path, extra={"object": schema_set})
                continue
            TrackedPath(
                schema_set=schema_set,
                canonical_path=path,
                node_kind=info.kind,
                config=info.config,
                leaf_type=info.type or "",
            ).validated_save()

    def _bind(self, device: Device, protocol: str, schema_set: SchemaSet) -> SchemaSet | None:
        """Bind the device's software version to `schema_set`; return the SchemaSet to carry adoptions from."""
        binding = SchemaBinding.objects.filter(
            software_version=device.software_version, protocol=protocol, device_type__isnull=True
        ).first()
        if binding is None:
            previous = (
                SchemaSet.objects.filter(
                    bindings__software_version__platform=device.platform, bindings__protocol=protocol
                )
                .exclude(pk=schema_set.pk)
                .order_by("-discovered_at")
                .first()
            )
            SchemaBinding(
                software_version=device.software_version, protocol=protocol, schema_set=schema_set
            ).validated_save()
            return previous
        if binding.schema_set_id == schema_set.pk:
            return None
        previous = binding.schema_set
        binding.schema_set = schema_set
        binding.validated_save()
        self.logger.info("Rebound %s from %s to %s.", binding, previous, schema_set, extra={"object": binding})
        return previous

    def _adopt(self, schema_set: SchemaSet, previous: SchemaSet | None, catalog: list[str]) -> None:
        """Create adoptions for the catalog's modules; carry reviewed ones forward from `previous`."""
        members = list(schema_set.members.filter(in_scope=True).select_related("module"))
        reported = [DiscoveredModule(m.module.name, deviations=tuple(m.deviations)) for m in members]
        roots = schema.scope_roots(catalog, reported)
        existing = set(schema_set.adoptions.values_list("module_id", flat=True))
        prior = {}
        if previous is not None:
            prior = {
                adoption.module.name: adoption
                for adoption in previous.adoptions.select_related("module", "adopted_by")
                if adoption.status in REVIEWED
            }
        for member in members:
            if member.module.name not in roots or member.module_id in existing:
                continue
            adoption = ModuleAdoption(schema_set=schema_set, module=member.module)
            before = prior.get(member.module.name)
            if before is not None and before.module_id == member.module_id:
                adoption.status = before.status
                adoption.note = before.note
                adoption.adopted_by = before.adopted_by
                adoption.adopted_at = before.adopted_at
                adoption.review_detail = before.review_detail
            elif before is not None:
                adoption.status = AdoptionStatusChoices.NEEDS_REVIEW
                adoption.review_detail = self._review_detail(previous, schema_set, before.module, catalog)
            adoption.validated_save()

    def _catalog_index(self, schema_set: SchemaSet, catalog: list[str]) -> dict:
        if schema_set.pk not in self._catalog_indexes:
            with compile_schema_set(schema_set) as compiled:
                self._catalog_indexes[schema_set.pk] = compiled.paths_under(catalog)
        return self._catalog_indexes[schema_set.pk]

    def _review_detail(self, previous: SchemaSet, current: SchemaSet, before: YangModule, catalog: list[str]) -> dict:
        """Catalog-scope path changes for a module between two SchemaSets."""
        old = schema.module_paths(self._catalog_index(previous, catalog), before.name)
        new = schema.module_paths(self._catalog_index(current, catalog), before.name)
        changes = schema.compare(old, new)
        return {
            "previous": str(before),
            "previous_schema_set": str(previous.pk),
            "total": len(changes),
            "changes": [
                {"path": c.path, "change": c.change, "before": c.before, "after": c.after}
                for c in changes[:MAX_REVIEW_CHANGES]
            ],
        }

    def _set_platform_default(self, device: Device, outcomes: list[ProtocolOutcome]) -> None:
        """Set the platform's default protocol to the preferred one that worked, unless a user chose it."""
        working = {outcome.protocol for outcome in outcomes if outcome.schema_set is not None}
        best = next((protocol for protocol in PROTOCOL_PREFERENCE if protocol in working), None)
        if best is None:
            return
        setting = YangPlatformSetting.objects.filter(platform=device.platform).first()
        if setting is None:
            setting = YangPlatformSetting(platform=device.platform, default_protocol=best)
        elif setting.overridden or setting.default_protocol == best:
            return
        setting.default_protocol = best
        setting.validated_save()
        self.logger.info("Default protocol for %s is %s.", device.platform, best, extra={"object": setting})
