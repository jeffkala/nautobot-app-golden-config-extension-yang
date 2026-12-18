"""Signal handlers for nautobot_golden_config_extension_yang."""

from django.contrib.contenttypes.models import ContentType
from nautobot.dcim.models import SoftwareVersion
from nautobot.extras.models import Job, JobButton

DISCOVERY_BUTTON_NAME = "Discover YANG Schema"


def create_discovery_button(sender, **kwargs):  # pylint: disable=unused-argument
    """Create the software version Job Button for "Discover This Version" when no button runs that job (ADR-0048).

    Connected to `nautobot_database_ready`, which Nautobot sends after every `nautobot-server migrate`. Its own
    handler, connected earlier by the core `extras` app, has created the job's record by then. A button an
    administrator renamed, regrouped or disabled is left as it is; a deleted one is created again.

    Nautobot refuses an enabled button for a disabled job, and app jobs start disabled, so the button starts
    disabled with its job; an administrator enables the job, then the button.
    """
    job = Job.objects.filter(
        module_name="nautobot_golden_config_extension_yang.jobs", job_class_name="DiscoverThisVersion"
    ).first()
    if job is None or JobButton.objects.filter(job=job).exists():
        return
    # Job Button names are unique; one an administrator already uses for something else is not taken over.
    if JobButton.objects.filter(name=DISCOVERY_BUTTON_NAME).exists():
        return
    button = JobButton(
        name=DISCOVERY_BUTTON_NAME,
        job=job,
        text=DISCOVERY_BUTTON_NAME,
        button_class="primary",
        confirmation=True,
        enabled=job.installed and job.enabled,
    )
    button.validated_save()
    button.content_types.set([ContentType.objects.get_for_model(SoftwareVersion)])
