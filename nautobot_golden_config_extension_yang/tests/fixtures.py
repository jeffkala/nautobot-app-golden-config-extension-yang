"""Create fixtures for tests: records for the model, filter, API and view tests, and a small YANG lab."""

import copy
import hashlib
import json

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.test import override_settings
from nautobot.dcim.models import Device, DeviceType, Location, LocationType, Manufacturer, Platform, SoftwareVersion
from nautobot.extras.models import Role, Status
from nautobot.ipam.models import IPAddress, Namespace, Prefix
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule
from yang_adapters import normalize
from yang_adapters.types import DiscoveredModule, DiscoveredModules, RawResponse, SetResult

from nautobot_golden_config_extension_yang import choices, models
from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery

LAB_DRIVER = "lab_os"
# The lab platform's network driver mapped to the app's dispatcher, which makes it a YANG platform.
_PLUGINS_CONFIG = copy.deepcopy(settings.PLUGINS_CONFIG)
_PLUGINS_CONFIG["nautobot_golden_config"]["custom_dispatcher"] = {
    **(_PLUGINS_CONFIG["nautobot_golden_config"].get("custom_dispatcher") or {}),
    LAB_DRIVER: "nautobot_golden_config_extension_yang.dispatcher.NokiaSrlYang",
}
yang_platform = override_settings(PLUGINS_CONFIG=_PLUGINS_CONFIG)

TYPES = """module lab-types { yang-version 1.1; namespace "urn:lab:types"; prefix t; revision 2024-01-01;
  typedef name { type string { length "1..64"; } } }"""
SYSTEM = """module lab-sys { yang-version 1.1; namespace "urn:lab:sys"; prefix sys;
  import lab-types { prefix t; } revision 2024-01-01;
  container system {
    leaf hostname { type t:name; }
    container ntp {
      leaf enabled { type boolean; default false; }
      list server { key address; leaf address { type string; } leaf key-id { type uint8; }
        leaf prefer { type boolean; default false; description "Use this server first when several are reachable."; } } }
    container aaa { list user { key name; leaf name { type string; } leaf password { type string; } } }
    list acl-entry { key seq; ordered-by user; leaf seq { type uint32; } } } }"""
# The next release: a new revision that adds `login-banner`.
SYSTEM_V2 = SYSTEM.replace("revision 2024-01-01;", "revision 2025-01-01;").replace(
    "leaf hostname { type t:name; }", "leaf hostname { type t:name; } leaf login-banner { type string; }"
)
DEVIATIONS = """module lab-dev { yang-version 1.1; namespace "urn:lab:dev"; prefix dev;
  import lab-sys { prefix sys; } revision 2024-01-01;
  deviation "/sys:system/sys:ntp/sys:server/sys:key-id" { deviate not-supported; } }"""
EXTRA = """module lab-extra { yang-version 1.1; namespace "urn:lab:extra"; prefix x; revision 2020-01-01;
  container extra { leaf motd { type string; } leaf uptime { type uint32; config false; } } }"""

NTP, AAA, ACL, HOSTNAME, BANNER = (
    f"lab-sys:system/{node}" for node in ("ntp", "aaa", "acl-entry", "hostname", "login-banner")
)
DEVICE_DATA = {
    "lab-sys:system": {
        "hostname": "lab0",
        "ntp": {
            "enabled": True,
            "server": [{"address": "192.0.2.2", "prefer": False}, {"address": "192.0.2.1", "prefer": True}],
        },
        "aaa": {"user": [{"name": "admin", "password": "$6$hashed"}]},
        "acl-entry": [{"seq": 20}, {"seq": 10}],
    }
}


class LabAdapter:
    """A device serving YANG modules and configuration the way SR Linux does.

    NETCONF serves module sources, features and deviations; gNMI lists module names only. Configuration is read
    from `data`, an RFC 7951 tree, and returned as one tree per requested path that has data.
    """

    def __init__(self, protocol, sources, data=None, fail=False):
        self.protocol = protocol
        self.sources = sources
        self.data = DEVICE_DATA if data is None else data
        self.fail = fail
        self.requests = []
        self.pushed = []

    def __enter__(self):
        if self.fail:
            raise ConnectionError("connection refused")
        return self

    def __exit__(self, *exc_info):
        pass

    def discover(self):
        """Advertise the modules, plus an older import-only revision of `lab-types`; a `None` source is not served."""
        netconf = self.protocol == "netconf"
        modules = [
            DiscoveredModule(
                name,
                source.split("revision ")[1][:10] if source else "2024-01-01",
                deviations=("lab-dev",) if netconf and name == "lab-sys" else (),
            )
            for name, source in self.sources.items()
        ]
        modules.append(DiscoveredModule("lab-types", "2019-01-01", import_only=True))
        return DiscoveredModules(protocol=self.protocol, modules=tuple(modules))

    def fetch_schema(self, name, revision):  # pylint: disable=unused-argument
        """Serve source over NETCONF only."""
        return self.sources.get(name) if self.protocol == "netconf" else None

    def get_config(self, paths):
        """One tree per requested path that has data."""
        self.requests.append(list(paths))
        trees = [normalize.embed(normalize.extract(self.data, path), path) for path in paths]
        return RawResponse("json", json.dumps([tree for tree in trees if tree]).encode())

    def set_config(self, changes, dry_run=True):
        """Record the changes pushed."""
        if not dry_run:
            self.pushed.append(list(changes))
        return SetResult(dry_run=dry_run, payload="", committed=not dry_run, detail="Committed.")


def lab_sources(system=SYSTEM, **extra):
    """Module sources of a lab release, with `system` as its lab-sys revision."""
    return {"lab-types": TYPES, "lab-sys": system, "lab-dev": DEVIATIONS, **extra}


def adapter_factory(sources=None, data=None, failing=("restconf",)):
    """An adapter factory serving `sources` and `data`; protocols in `failing` refuse connections.

    RESTCONF fails by default, as on the SR Linux lab, which has no RESTCONF server.
    """
    sources = lab_sources() if sources is None else sources

    def factory(device, protocol, **kwargs):  # pylint: disable=unused-argument
        return LabAdapter(protocol, sources, data, fail=protocol in failing)

    return factory


def discover(device, sources=None, data=None, failing=("restconf",), **options):
    """Run discovery for `device` against lab adapters with `SchemaDiscovery` `options`; return the outcome."""
    return SchemaDiscovery(adapter_factory=adapter_factory(sources, data, failing), **options).run(device)


def lab_rule(platform, slug, *paths, **kwargs):
    """A JSON compliance rule with custom compliance and remediation, as the control pack creates."""
    feature, _ = ComplianceFeature.objects.get_or_create(name=slug, slug=slug)
    kwargs.setdefault("custom_compliance", True)
    kwargs.setdefault("config_remediation", True)
    return ComplianceRule.objects.create(
        feature=feature,
        platform=platform,
        config_type=ComplianceRuleConfigTypeChoice.TYPE_JSON,
        match_config="\n".join(paths),
        **kwargs,
    )


def active_status(*model_classes):
    """The "Active" status, for `model_classes`; the job tests' flush removes the statuses migrations create."""
    status, _ = Status.objects.get_or_create(name="Active")
    for model_class in model_classes:
        status.content_types.add(ContentType.objects.get_for_model(model_class))
    return status


def create_lab_devices():
    """A YANG platform and three reachable devices: `lab0` on version 1.0, `lab1` and `lab2` on 2.0."""
    status = active_status(Device, Location, Prefix, IPAddress, SoftwareVersion)
    location_type = LocationType.objects.create(name="Lab Site")
    location_type.content_types.add(ContentType.objects.get_for_model(Device))
    location = Location.objects.create(name="Lab", location_type=location_type, status=status)
    manufacturer = Manufacturer.objects.create(name="Lab Vendor")
    device_type = DeviceType.objects.create(manufacturer=manufacturer, model="Lab Router")
    role = Role.objects.create(name="Lab Role")
    role.content_types.add(ContentType.objects.get_for_model(Device))
    platform = Platform.objects.create(name="Lab OS", manufacturer=manufacturer, network_driver=LAB_DRIVER)
    namespace, _ = Namespace.objects.get_or_create(name="Global")
    Prefix.objects.create(prefix="192.0.2.0/24", namespace=namespace, status=status)
    devices = {}
    for index, version in enumerate(("1.0", "2.0", "2.0")):
        software_version, _ = SoftwareVersion.objects.get_or_create(
            platform=platform, version=version, defaults={"status": status}
        )
        device = Device.objects.create(
            name=f"lab{index}",
            location=location,
            device_type=device_type,
            role=role,
            status=status,
            platform=platform,
            software_version=software_version,
        )
        device.primary_ip4 = IPAddress.objects.create(
            address=f"192.0.2.{index + 1}/24", namespace=namespace, status=status
        )
        device.save()
        devices[index] = device
    return platform, devices


def create_modules():
    """Four module sources; two share a name and revision with different source (MH-7)."""
    for name, revision, source in (
        ("openconfig-system", "2024-09-24", "module openconfig-system { prefix a; }"),
        ("openconfig-system", "2024-09-24", "module openconfig-system { prefix b; }"),
        ("srl_nokia-system", "2025-10-31", "module srl_nokia-system {}"),
        ("openconfig-types", "2019-04-16", "module openconfig-types {}"),
    ):
        models.YangModule.objects.create(
            name=name, revision=revision, sha256=hashlib.sha256(source.encode()).hexdigest(), source=source
        )


def create_paths(yang_schema, *rows):
    """Store config path rows, each `(kind, path, type, description)`, of `srl_nokia-system` for `yang_schema`."""
    for kind, path, leaf_type, description in rows:
        models.YangPath.objects.create(
            yang_schema=yang_schema,
            parent=models.YangPath.objects.filter(yang_schema=yang_schema, path=path.rpartition("/")[0]).first(),
            path=path,
            kind=kind,
            type=leaf_type,
            module="srl_nokia-system",
            description=description,
        )


def create_schemas():
    """Three platforms, each with one software version, a JSON rule and a YANG schema on a different protocol."""
    create_modules()
    module = models.YangModule.objects.get(name="srl_nokia-system")
    manufacturer, _ = Manufacturer.objects.get_or_create(name="Nokia")
    status = active_status(SoftwareVersion)
    for index, (name, version, protocol) in enumerate(
        (
            ("nokia_srl", "26.7.2", choices.ProtocolChoices.GNMI),
            ("nokia_srl_old", "25.10.5", choices.ProtocolChoices.NETCONF),
            ("nokia_srl_lab", "25.3.1", choices.ProtocolChoices.RESTCONF),
        )
    ):
        platform = Platform.objects.create(name=name, manufacturer=manufacturer)
        software_version = SoftwareVersion.objects.create(platform=platform, version=version, status=status)
        path = f"srl_nokia-system:system/name{index}"
        lab_rule(platform, "hostname", path)
        entry = {"name": module.name, "revision": module.revision, "features": [], "deviations": []}
        if index == 0:
            entry["sha256"] = module.sha256
        yang_schema = models.YangSchema.objects.create(
            software_version=software_version,
            protocol=protocol,
            protocols=[protocol],
            modules=[entry],
            fingerprint=f"{index}" * 64,
            compile_status=choices.CompileStatusChoices.OK,
            path_status={path: {"status": choices.PathStatusChoices.VERIFIED, "kind": "leaf", "type": "string"}},
        )
        create_paths(yang_schema, ("container", "srl_nokia-system:system", "", "System configuration."))
        create_paths(yang_schema, ("leaf", path, "string", f"Name {index} of the system."))
    # A third kind, so the kind filter can be tested with several values.
    create_paths(yang_schema, ("list", "srl_nokia-system:system/server", "", "A server the system uses."))
    # Hardware whose modules differ from the rest of its version gets its own schema.
    version = SoftwareVersion.objects.get(version="26.7.2")
    models.YangSchema.objects.create(
        software_version=version,
        device_type=DeviceType.objects.create(manufacturer=manufacturer, model="7220 IXR-D2L"),
        protocol=choices.ProtocolChoices.GNMI,
        fingerprint="3" * 64,
    )


def create_lab():
    """The lab platform with one rule per lab path, release 1.0 discovered from `lab0` and 2.0 from `lab1`.

    Returns the platform, the devices, and the rules by feature slug.
    """
    platform, devices = create_lab_devices()
    lab_rules = {
        "ntp": lab_rule(platform, "ntp", NTP),
        "aaa": lab_rule(platform, "aaa", AAA),
        "acl": lab_rule(platform, "acl", ACL),
        "system": lab_rule(platform, "system", HOSTNAME, BANNER),
    }
    discover(devices[0])
    discover(devices[1], lab_sources(SYSTEM_V2))
    return platform, devices, lab_rules
