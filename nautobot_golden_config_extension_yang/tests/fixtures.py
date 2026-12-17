"""Create fixtures for tests."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from nautobot.dcim.models import Device, DeviceType, Location, LocationType, Manufacturer, Platform, SoftwareVersion
from nautobot.extras.models import Role, Status
from nautobot.ipam.models import IPAddress, Namespace, Prefix
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule, ConfigCompliance
from yang_adapters import normalize

from nautobot_golden_config_extension_yang import choices, models


def create_platforms():
    """Three platforms, each with one software version and a JSON compliance rule."""
    manufacturer, _ = Manufacturer.objects.get_or_create(name="Nokia")
    status = Status.objects.get_for_model(SoftwareVersion).first()
    if status is None:
        status = Status.objects.create(name="Active")
        status.content_types.add(ContentType.objects.get_for_model(SoftwareVersion))
    feature, _ = ComplianceFeature.objects.get_or_create(name="ntp", slug="ntp")
    DeviceType.objects.get_or_create(manufacturer=manufacturer, model="7220 IXR-D2L")
    for index, (name, version) in enumerate(
        (("nokia_srl", "26.7.2"), ("nokia_srl_old", "25.10.5"), ("nokia_srl_lab", "25.3.1"))
    ):
        platform = Platform.objects.create(name=name, manufacturer=manufacturer)
        SoftwareVersion.objects.create(platform=platform, version=version, status=status)
        yang_rule(feature, platform, f"openconfig-system:system/ntp/servers{index}")


def yang_rule(feature, platform, canonical_path, **kwargs):
    """A Golden Config `yang` compliance rule for `canonical_path`, with custom compliance on unless overridden."""
    kwargs.setdefault("custom_compliance", True)
    return ComplianceRule.objects.create(
        feature=feature,
        platform=platform,
        config_type=ComplianceRuleConfigTypeChoice.TYPE_YANG,
        match_config=normalize.canonical_to_restconf(canonical_path),
        **kwargs,
    )


def create_modules():
    """Four module revisions; two share a name and revision with different source."""
    for name, revision, namespace, sha256 in (
        ("openconfig-system", "2024-09-24", "http://openconfig.net/yang/system", "a" * 64),
        ("openconfig-system", "2024-09-24", "http://openconfig.net/yang/system", "b" * 64),
        ("srl_nokia-system", "2025-10-31", "urn:nokia.com:srlinux:general:system", ""),
        ("openconfig-types", "2019-04-16", "http://openconfig.net/yang/openconfig-types", "c" * 64),
    ):
        models.YangModule.objects.create(
            name=name,
            revision=revision,
            namespace=namespace,
            sha256=sha256,
            source=f"module {name} {{}}" * bool(sha256),
        )


def create_schema_sets():
    """Three SchemaSets with members, adoptions and tracked paths."""
    create_modules()
    modules = list(models.YangModule.objects.order_by("namespace", "sha256"))
    for index, protocol in enumerate(
        (choices.ProtocolChoices.GNMI, choices.ProtocolChoices.NETCONF, choices.ProtocolChoices.RESTCONF)
    ):
        schema_set = models.SchemaSet.objects.create(
            fingerprint=f"{index}" * 64,
            inventory_fingerprint=f"{index}" * 64,
            protocol=protocol,
            compile_status=choices.CompileStatusChoices.OK,
        )
        module = modules[index]
        models.SchemaMember.objects.create(schema_set=schema_set, module=module, in_scope=index == 0)
        models.ModuleAdoption.objects.create(schema_set=schema_set, module=module)
        models.TrackedPath.objects.create(
            schema_set=schema_set,
            canonical_path=f"openconfig-system:system/ntp/servers{index}",
            node_kind=choices.NodeKindChoices.LIST,
        )


def create_all():
    """Everything the model, filter, API and view tests use."""
    create_platforms()
    create_schema_sets()
    schema_sets = list(models.SchemaSet.objects.order_by("fingerprint"))
    for index, version in enumerate(SoftwareVersion.objects.order_by("version")):
        models.SchemaBinding.objects.create(
            software_version=version, protocol=choices.ProtocolChoices.GNMI, schema_set=schema_sets[index]
        )
        models.YangPlatformSetting.objects.create(
            platform=version.platform, default_protocol=choices.ProtocolChoices.GNMI, overridden=index == 0
        )
    for rule in ComplianceRule.objects.all():
        models.YangRuleExtension.objects.create(
            compliance_rule=rule, canonical_path=rule.match_config.removeprefix("/restconf/data/")
        )


def create_spares():
    """Modules and SchemaSets nothing refers to, for the delete tests."""
    for index in range(3):
        models.YangModule.objects.create(name=f"spare-module-{index}", revision="2025-01-01")
        models.SchemaSet.objects.create(
            fingerprint=f"spare{index}".ljust(64, "0"),
            inventory_fingerprint=f"spare{index}".ljust(64, "0"),
            protocol=choices.ProtocolChoices.GNMI,
        )


def unused_adoption_pairs():
    """`(schema_set, module)` pairs that have no adoption yet; each module is made a member, as adoptions require."""
    taken = set(models.ModuleAdoption.objects.values_list("schema_set", "module"))
    pairs = [
        (schema_set, module)
        for schema_set in models.SchemaSet.objects.order_by("fingerprint")
        for module in models.YangModule.objects.order_by("name", "sha256")
        if (schema_set.pk, module.pk) not in taken
    ]
    for schema_set, module in pairs:
        models.SchemaMember.objects.get_or_create(schema_set=schema_set, module=module)
    return pairs


def create_lab_devices():
    """A platform and three reachable devices: `lab0` on version 1.0, `lab1` and `lab2` on 2.0."""
    status = Status.objects.get_for_model(Device).first()
    location_type = LocationType.objects.create(name="Lab Site")
    location_type.content_types.add(ContentType.objects.get_for_model(Device))
    location = Location.objects.create(name="Lab", location_type=location_type, status=status)
    manufacturer = Manufacturer.objects.create(name="Lab Vendor")
    device_type = DeviceType.objects.create(manufacturer=manufacturer, model="Lab Router")
    role = Role.objects.create(name="Lab Role")
    role.content_types.add(ContentType.objects.get_for_model(Device))
    platform = Platform.objects.create(name="Lab OS", manufacturer=manufacturer, network_driver="lab_os")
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


def create_compliance_results():
    """Six non-compliant JSON results (three lab devices, two features) and three acceptances; returns the results."""
    platform, devices = create_lab_devices()
    accepted_by = get_user_model().objects.get_or_create(username="drift-owner")[0]
    results = []
    for name in ("banner", "syslog"):
        feature = ComplianceFeature.objects.create(name=name, slug=name)
        rule = ComplianceRule.objects.create(
            feature=feature, platform=platform, config_type=ComplianceRuleConfigTypeChoice.TYPE_JSON
        )
        for device in devices.values():
            results.append(
                ConfigCompliance.objects.create(device=device, rule=rule, actual={"a": 1}, intended={"a": 2})
            )
    for index, result in enumerate(results[:3]):
        models.DriftAcceptance.objects.create(
            config_compliance=result,
            accepted_by=accepted_by,
            reason=f"Change ticket {index}",
            expires=timezone.localdate() + timedelta(days=30 + index),
        )
    return results
