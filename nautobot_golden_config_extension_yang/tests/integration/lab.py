"""Nautobot objects for the SR Linux lab, and CLI access to srl2 for tests that change its configuration."""

import os
import secrets
from pathlib import Path

import jinja2
import requests
import urllib3
import yaml
from django.contrib.contenttypes.models import ContentType
from nautobot.dcim.models import Device, DeviceType, Location, LocationType, Manufacturer, Platform, SoftwareVersion
from nautobot.extras.choices import SecretsGroupAccessTypeChoices, SecretsGroupSecretTypeChoices
from nautobot.extras.models import ConfigContext, Role, Secret, SecretsGroup, SecretsGroupAssociation, Status
from nautobot.ipam.models import IPAddress, Namespace, Prefix
from nautobot_golden_config.choices import RemediationTypeChoice
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule, RemediationSetting
from nautobot_golden_config.utilities.helper import get_django_env

from nautobot_golden_config_extension_yang.dispatcher import intended_document
from nautobot_golden_config_extension_yang.pack import PACK_DIR

# Must match lab/topology.clab.yml: srl1 runs the previous tag, srl2 the current one.
CURRENT = os.getenv("SRL_TAG", "26.7.2")
PREVIOUS = os.getenv("SRL_TAG_PREVIOUS", "25.10.5")
NODES = {"srl1": ("172.24.24.11/24", PREVIOUS), "srl2": ("172.24.24.12/24", CURRENT)}
LAB_DIR = Path(__file__).resolve().parents[3] / "lab" / "golden-config"
# Turns on gNMI and NETCONF verification for the lab devices, as `invoke lab-up` does.
CONNECTION_OPTIONS_FILE = Path(__file__).resolve().parents[3] / "lab" / "connection_options.yml"
SKIP_REASON = "Set GC_EXTENSION_YANG_LAB=1 to run lab tests."
LAB_ENABLED = os.getenv("GC_EXTENSION_YANG_LAB") == "1"

# srl2 serves JSON-RPC with the lab's self-signed containerlab certificate.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def lab_secrets_group() -> SecretsGroup:
    """A Secrets Group reading the lab credentials from environment variables."""
    secrets_group = SecretsGroup.objects.create(name="YANG Lab Credentials")
    for secret_type, variable in (
        (SecretsGroupSecretTypeChoices.TYPE_USERNAME, "NAUTOBOT_YANG_LAB_USERNAME"),
        (SecretsGroupSecretTypeChoices.TYPE_PASSWORD, "NAUTOBOT_YANG_LAB_PASSWORD"),
    ):
        secret = Secret.objects.create(
            name=variable, provider="environment-variable", parameters={"variable": variable}
        )
        SecretsGroupAssociation.objects.create(
            secrets_group=secrets_group,
            secret=secret,
            secret_type=secret_type,
            access_type=SecretsGroupAccessTypeChoices.TYPE_GENERIC,
        )
    return secrets_group


def _device_fields(active: Status) -> dict:
    """The location, device type, role and secrets group every lab device shares."""
    device_ct = ContentType.objects.get_for_model(Device)
    location_type = LocationType.objects.create(name="Lab")
    location_type.content_types.add(device_ct)
    role = Role.objects.create(name="Lab Router")
    role.content_types.add(device_ct)
    return {
        "location": Location.objects.create(name="YANG Lab", location_type=location_type, status=active),
        "device_type": DeviceType.objects.create(
            manufacturer=Manufacturer.objects.get(name="Nokia"), model="7220 IXR-D2L"
        ),
        "role": role,
        "status": active,
        "secrets_group": lab_secrets_group(),
    }


def create_lab() -> tuple[Platform, dict[str, SoftwareVersion], dict[str, Device]]:
    """Create the platform, software versions and devices of the lab; returns `(platform, versions, devices)`."""
    active = Status.objects.get(name="Active")
    manufacturer = Manufacturer.objects.create(name="Nokia")
    platform = Platform.objects.create(name="Nokia SR Linux", manufacturer=manufacturer, network_driver="nokia_srl")
    shared = _device_fields(active)
    verification = ConfigContext.objects.create(
        name="YANG Lab Device Verification", data=yaml.safe_load(CONNECTION_OPTIONS_FILE.read_text())
    )
    verification.locations.add(shared["location"])
    # A TransactionTestCase flushes tables after each test, including rows that migrations created.
    namespace, _ = Namespace.objects.get_or_create(name="Global")
    Prefix.objects.create(prefix="172.24.24.0/24", namespace=namespace, status=active)
    versions, devices = {}, {}
    for name, (address, version) in NODES.items():
        versions[version] = SoftwareVersion.objects.create(platform=platform, version=version, status=active)
        device = Device.objects.create(name=name, platform=platform, software_version=versions[version], **shared)
        device.primary_ip4 = IPAddress.objects.create(address=address, namespace=namespace, status=active)
        device.save()
        devices[name] = device
    return platform, versions, devices


def create_pack(platform: Platform) -> None:
    """Create the pack's features and rules for `platform`, as syncing the pack repository does."""
    properties = PACK_DIR / "golden_config"
    for features_file in sorted((properties / "compliance_features").glob("*.yml")):
        for feature in yaml.safe_load(features_file.read_text()):
            ComplianceFeature.objects.create(**feature)
    rules_file = properties / "compliance_rules" / f"{platform.network_driver}.yml"
    for rule in yaml.safe_load(rules_file.read_text()):
        rule.pop("platform_network_driver")
        feature = ComplianceFeature.objects.get(slug=rule.pop("feature_slug"))
        ComplianceRule.objects.create(feature=feature, platform=platform, **rule)
    RemediationSetting.objects.create(platform=platform, remediation_type=RemediationTypeChoice.TYPE_CUSTOM)


def render_intended(platform: Platform, config_context: dict) -> dict:
    """Render the pack's template in Golden Config's Jinja environment, as the intended job does."""
    environment = get_django_env().overlay(loader=jinja2.FileSystemLoader(str(PACK_DIR)))
    text = environment.get_template(f"{platform.network_driver}.j2").render(config_context=config_context)
    return intended_document(text)


class Srl2:
    """CLI over JSON-RPC (HTTPS) to srl2 only: tests that change configuration never touch another node."""

    host = "172.24.24.12"
    checkpoint = "gcyang-integration"

    def __init__(self):
        """Read the lab credentials from the environment."""
        self.auth = (os.environ["NAUTOBOT_YANG_LAB_USERNAME"], os.environ["NAUTOBOT_YANG_LAB_PASSWORD"])

    def cli(self, *commands: str) -> list:
        """Run CLI commands in one JSON-RPC session; raises `RuntimeError` with the node's message on error."""
        response = requests.post(
            f"https://{self.host}/jsonrpc",
            json={"jsonrpc": "2.0", "id": 1, "method": "cli", "params": {"commands": list(commands)}},
            auth=self.auth,
            verify=False,
            timeout=120,
        ).json()
        if "error" in response:
            raise RuntimeError(response["error"]["message"])
        return response["result"]

    def save_checkpoint(self) -> None:
        """Checkpoint the running configuration, to return to with `revert`."""
        self.cli(f"tools system configuration generate-checkpoint name {self.checkpoint} comment gcyang-integration")

    def revert(self, clear: bool = False) -> None:
        """Return to the checkpoint; `clear` also deletes it."""
        self.cli(f"tools system configuration checkpoint {self.checkpoint} revert")
        if clear:
            self.cli(f"tools system configuration checkpoint {self.checkpoint} clear")

    def apply_baseline(self, *extra: str) -> None:
        """Commit `lab/golden-config/baseline.cli` and `extra`, with a random value for each `{secret}`."""
        lines = [line for line in (LAB_DIR / "baseline.cli").read_text().splitlines() if line and line[0] != "#"]
        commands = [line.replace("{secret}", "Gc" + secrets.token_hex(12)) for line in (*lines, *extra)]
        self.cli("enter candidate private", *commands, "commit now")
