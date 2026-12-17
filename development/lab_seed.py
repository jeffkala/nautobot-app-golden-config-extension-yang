"""Create or remove the Nautobot objects for the SR Linux containerlab lab (SPEC 14.2).

Run through `invoke lab-up` / `invoke lab-down` as `python development/lab_seed.py` inside the Nautobot
container, with:

- `LAB_SEED_ACTION`: `create` or `delete`.
- `SRL_TAG`, `SRL_TAG_PREVIOUS`: SR Linux versions from `lab/.env`.

Device credentials are not stored here: the Secrets Group reads the environment variables
`NAUTOBOT_YANG_LAB_USERNAME` and `NAUTOBOT_YANG_LAB_PASSWORD` from `development/creds.env`.

It also sets up Golden Config for the lab (MH-1): the backup, intended and Jinja repositories on the lab Git
server (`development/lab_git_server.py`), a SoT aggregation query, a Golden Config setting scoped to the lab
devices, the security baseline config context (`lab/golden-config/config_context.yml`), a config context that turns
on gNMI and NETCONF verification (`lab/connection_options.yml`), and two CLI rules, so a
device carries CLI and YANG rules together (MH-3). YANG rules come from the "Import YANG Control Pack" job.
"""

from os import environ
from pathlib import Path

import nautobot
import yaml

# Django must be configured before any model import.
nautobot.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.contrib.auth.models import Group  # noqa: E402
from django.contrib.contenttypes.models import ContentType  # noqa: E402
from django.db import transaction  # noqa: E402
from django.db.models import Max  # noqa: E402
from nautobot.dcim.choices import InterfaceTypeChoices  # noqa: E402
from nautobot.dcim.models import (  # noqa: E402
    Device,
    DeviceType,
    Interface,
    Location,
    LocationType,
    Manufacturer,
    Platform,
    SoftwareVersion,
)
from nautobot.extras.choices import SecretsGroupAccessTypeChoices, SecretsGroupSecretTypeChoices  # noqa: E402
from nautobot.extras.models import (  # noqa: E402
    ApprovalWorkflowDefinition,
    ApprovalWorkflowStageDefinition,
    ConfigContext,
    DynamicGroup,
    GitRepository,
    GraphQLQuery,
    Role,
    ScheduledJob,
    Secret,
    SecretsGroup,
    SecretsGroupAssociation,
    Status,
)
from nautobot.ipam.models import IPAddress, Namespace, Prefix  # noqa: E402
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice  # noqa: E402
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule, GoldenConfigSetting  # noqa: E402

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


GIT_SERVER = "http://git:8080"
REPOSITORIES = {
    "YANG Lab Backups": ("backup.git", "nautobot_golden_config.backupconfigs"),
    "YANG Lab Intended": ("intended.git", "nautobot_golden_config.intendedconfigs"),
    "YANG Lab Templates": ("jinja.git", "nautobot_golden_config.jinjatemplate"),
}
SOT_QUERY_NAME = "YANG Lab SoT"
SOT_QUERY = """query ($device_id: ID!) {
  device(id: $device_id) {
    hostname: name
    config_context
    location { name }
    platform { network_driver }
  }
}"""
GC_SETTING = "YANG Lab"
DYNAMIC_GROUP = "YANG Lab Devices"
CONFIG_CONTEXT = "YANG Lab Security Baseline"
CONFIG_CONTEXT_FILE = Path(__file__).resolve().parent.parent / "lab" / "golden-config" / "config_context.yml"
VERIFICATION_CONTEXT = "YANG Lab Device Verification"
VERIFICATION_CONTEXT_FILE = Path(__file__).resolve().parent.parent / "lab" / "connection_options.yml"
# CLI rules in SR Linux `info flat` form; lab/golden-config/jinja/nokia_srl.j2 renders their intended lines.
CLI_RULES = {"system-name": "set / system name", "system-information": "set / system information"}
APPROVAL_WORKFLOW = "YANG Remediation"
APPROVERS = "YANG Lab Approvers"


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
        host = address.split("/")[0]
        ip_address = IPAddress.objects.filter(host=host, parent__namespace=namespace).first()
        if ip_address is None:
            ip_address = IPAddress(address=address, namespace=namespace, status=active)
            ip_address.validated_save()
            print(f"Created IP address: {ip_address}")
        if not interface.ip_addresses.filter(pk=ip_address.pk).exists():
            interface.add_ip_addresses(ip_address)
        device.primary_ip4 = ip_address
        device.validated_save()

    _create_golden_config(location, platform)


def _create_golden_config(location, platform):
    """Repositories, SoT query, Golden Config setting, intended data and CLI rules for the lab devices."""
    repositories = {
        name: _ensure(
            GitRepository,
            {"name": name},
            remote_url=f"{GIT_SERVER}/{path}",
            branch="main",
            provided_contents=[content],
        )
        for name, (path, content) in REPOSITORIES.items()
    }
    query = _ensure(GraphQLQuery, {"name": SOT_QUERY_NAME}, query=SOT_QUERY)
    group = _ensure(
        DynamicGroup,
        {"name": DYNAMIC_GROUP},
        content_type=ContentType.objects.get_for_model(Device),
        filter={"location": [location.name]},
    )
    backup, intended, jinja = (repositories[name] for name in REPOSITORIES)
    _ensure(
        GoldenConfigSetting,
        {"name": GC_SETTING},
        slug="yang-lab",
        weight=2000,
        dynamic_group=group,
        backup_repository=backup,
        backup_path_template="{{ obj.name }}.cfg",
        backup_test_connectivity=False,
        intended_repository=intended,
        intended_path_template="{{ obj.name }}.cfg",
        jinja_repository=jinja,
        jinja_path_template="{{ obj.platform.network_driver }}.j2",
        sot_agg_query=query,
    )
    context = _ensure(
        ConfigContext, {"name": CONFIG_CONTEXT}, data=yaml.safe_load(CONFIG_CONTEXT_FILE.read_text()), weight=2000
    )
    context.locations.add(location)
    verification = _ensure(
        ConfigContext, {"name": VERIFICATION_CONTEXT}, data=yaml.safe_load(VERIFICATION_CONTEXT_FILE.read_text())
    )
    verification.locations.add(location)
    for name, match in CLI_RULES.items():
        feature = _ensure(ComplianceFeature, {"slug": name}, name=name)
        _ensure(
            ComplianceRule,
            {"feature": feature, "platform": platform},
            config_type=ComplianceRuleConfigTypeChoice.TYPE_CLI,
            match_config=match,
            config_ordered=False,
        )
    _create_approval_workflow()


def _create_approval_workflow():
    """Hold "Remediate YANG Drift" pushes for one approval from the lab approvers (every superuser)."""
    # Django's auth Group is not a Nautobot model, so it has no `validated_save`.
    approvers, _ = Group.objects.get_or_create(name=APPROVERS)
    approvers.user_set.add(*get_user_model().objects.filter(is_superuser=True))
    scheduled_job_type = ContentType.objects.get_for_model(ScheduledJob)
    # Weights are unique per model; Nautobot ships an example definition, so take the next free weight.
    highest = ApprovalWorkflowDefinition.objects.filter(model_content_type=scheduled_job_type).aggregate(Max("weight"))
    definition = _ensure(
        ApprovalWorkflowDefinition,
        {"name": APPROVAL_WORKFLOW},
        model_content_type=scheduled_job_type,
        model_constraints={"job_model__job_class_name": "RemediateYangDrift"},
        weight=(highest["weight__max"] or 0) + 10,
    )
    _ensure(
        ApprovalWorkflowStageDefinition,
        {"approval_workflow_definition": definition, "sequence": 1},
        name="Network change approval",
        min_approvers=1,
        approver_group=approvers,
    )


def _delete():
    namespace = Namespace.objects.filter(name="Global").first()
    ComplianceRule.objects.filter(platform__name=PLATFORM).delete()
    ComplianceFeature.objects.filter(slug__in=CLI_RULES, feature__isnull=True).delete()
    GoldenConfigSetting.objects.filter(name=GC_SETTING).delete()
    ApprovalWorkflowDefinition.objects.filter(name=APPROVAL_WORKFLOW).delete()
    Group.objects.filter(name=APPROVERS).delete()
    DynamicGroup.objects.filter(name=DYNAMIC_GROUP).delete()
    GraphQLQuery.objects.filter(name=SOT_QUERY_NAME).delete()
    GitRepository.objects.filter(name__in=REPOSITORIES).delete()
    ConfigContext.objects.filter(name__in=[CONFIG_CONTEXT, VERIFICATION_CONTEXT]).delete()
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


if __name__ == "__main__":
    _main()
