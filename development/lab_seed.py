"""Create or remove the Nautobot objects for the SR Linux containerlab lab (SPEC 14.2).

Run through `invoke lab-up` / `invoke lab-down`, which execute this file with `nbshell` and set:

- `LAB_SEED_ACTION`: `create` or `delete`.
- `SRL_TAG`, `SRL_TAG_PREVIOUS`: SR Linux versions from `lab/.env`.

Device credentials are not stored here: the Secrets Group reads the environment variables
`NAUTOBOT_YANG_LAB_USERNAME` and `NAUTOBOT_YANG_LAB_PASSWORD` from `development/creds.env`.
"""

from os import environ

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from nautobot.dcim.choices import InterfaceTypeChoices
from nautobot.dcim.models import (
    Device,
    DeviceType,
    Interface,
    Location,
    LocationType,
    Manufacturer,
    Platform,
    SoftwareVersion,
)
from nautobot.extras.choices import SecretsGroupAccessTypeChoices, SecretsGroupSecretTypeChoices
from nautobot.extras.models import Role, Secret, SecretsGroup, SecretsGroupAssociation, Status
from nautobot.ipam.models import IPAddress, Namespace, Prefix

LOCATION_TYPE = "Lab"
LOCATION = "YANG Lab"
MANUFACTURER = "Nokia"
DEVICE_TYPE = "7220 IXR-D2L"
PLATFORM = "Nokia SR Linux"
NETWORK_DRIVER = "nokia_srl"
ROLE = "Lab Router"
SECRETS_GROUP = "YANG Lab Credentials"
SECRETS = {
    SecretsGroupSecretTypeChoices.TYPE_USERNAME: ("YANG Lab Username", "NAUTOBOT_YANG_LAB_USERNAME"),
    SecretsGroupSecretTypeChoices.TYPE_PASSWORD: ("YANG Lab Password", "NAUTOBOT_YANG_LAB_PASSWORD"),
}
MGMT_PREFIX = "172.24.24.0/24"
# Must match lab/topology.clab.yml. srl1 runs SRL_TAG_PREVIOUS, srl2 runs SRL_TAG.
NODES = {
    "srl1": ("172.24.24.11/24", "SRL_TAG_PREVIOUS"),
    "srl2": ("172.24.24.12/24", "SRL_TAG"),
}


def _ensure(model, lookup, **defaults):
    """Return the object matching `lookup`, creating it with `defaults` if missing."""
    obj = model.objects.filter(**lookup).first()
    if obj is None:
        obj = model(**lookup, **defaults)
        obj.validated_save()
        print(f"Created {model._meta.verbose_name}: {obj}")
    return obj


def _create():
    active = Status.objects.get(name="Active")
    device_ct = ContentType.objects.get_for_model(Device)

    location_type = _ensure(LocationType, {"name": LOCATION_TYPE})
    location_type.content_types.add(device_ct)
    location = _ensure(Location, {"name": LOCATION, "location_type": location_type}, status=active)
    manufacturer = _ensure(Manufacturer, {"name": MANUFACTURER})
    device_type = _ensure(DeviceType, {"model": DEVICE_TYPE, "manufacturer": manufacturer})
    platform = _ensure(Platform, {"name": PLATFORM}, manufacturer=manufacturer, network_driver=NETWORK_DRIVER)
    role = _ensure(Role, {"name": ROLE})
    role.content_types.add(device_ct)

    secrets_group = _ensure(SecretsGroup, {"name": SECRETS_GROUP})
    for secret_type, (secret_name, variable) in SECRETS.items():
        secret = _ensure(
            Secret, {"name": secret_name}, provider="environment-variable", parameters={"variable": variable}
        )
        _ensure(
            SecretsGroupAssociation,
            {
                "secrets_group": secrets_group,
                "access_type": SecretsGroupAccessTypeChoices.TYPE_GENERIC,
                "secret_type": secret_type,
            },
            secret=secret,
        )

    namespace = Namespace.objects.get(name="Global")
    _ensure(Prefix, {"prefix": MGMT_PREFIX, "namespace": namespace}, status=active)

    for name, (address, tag_variable) in NODES.items():
        software_version = _ensure(
            SoftwareVersion, {"platform": platform, "version": environ[tag_variable]}, status=active
        )
        device = _ensure(
            Device,
            {"name": name, "location": location},
            device_type=device_type,
            role=role,
            platform=platform,
            status=active,
            secrets_group=secrets_group,
        )
        device.software_version = software_version
        device.validated_save()
        interface = _ensure(
            Interface, {"device": device, "name": "mgmt0"}, type=InterfaceTypeChoices.TYPE_VIRTUAL, status=active
        )
        ip_address = _ensure(IPAddress, {"address": address, "parent__namespace": namespace}, status=active)
        interface.add_ip_addresses(ip_address)
        device.primary_ip4 = ip_address
        device.validated_save()


def _delete():
    namespace = Namespace.objects.filter(name="Global").first()
    Device.objects.filter(name__in=NODES, location__name=LOCATION).delete()
    IPAddress.objects.filter(
        host__in=[address.split("/")[0] for address, _ in NODES.values()], parent__namespace=namespace
    ).delete()
    Prefix.objects.filter(prefix=MGMT_PREFIX, namespace=namespace).delete()
    SoftwareVersion.objects.filter(platform__name=PLATFORM).delete()
    Platform.objects.filter(name=PLATFORM).delete()
    DeviceType.objects.filter(model=DEVICE_TYPE, manufacturer__name=MANUFACTURER).delete()
    SecretsGroup.objects.filter(name=SECRETS_GROUP).delete()
    Secret.objects.filter(name__in=[name for name, _ in SECRETS.values()]).delete()
    Location.objects.filter(name=LOCATION).delete()
    LocationType.objects.filter(name=LOCATION_TYPE).delete()
    Role.objects.filter(name=ROLE).delete()
    print("Removed YANG lab objects.")


def _main():
    action = environ.get("LAB_SEED_ACTION", "create")
    with transaction.atomic():
        if action == "create":
            _create()
        elif action == "delete":
            _delete()
        else:
            raise RuntimeError(f"Unknown LAB_SEED_ACTION: {action}")


_main()
