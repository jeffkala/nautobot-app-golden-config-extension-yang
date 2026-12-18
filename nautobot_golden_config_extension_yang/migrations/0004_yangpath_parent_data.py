from django.db import migrations


def set_parents(apps, schema_editor):
    """Link each stored path to the path one segment shorter in the same schema, when it is stored."""
    YangPath = apps.get_model("nautobot_golden_config_extension_yang", "YangPath")
    schema_ids = set(YangPath.objects.values_list("yang_schema_id", flat=True))
    for schema_id in schema_ids:
        rows = list(YangPath.objects.filter(yang_schema_id=schema_id).values_list("pk", "path", "parent_id"))
        pks = {path: pk for pk, path, _ in rows}
        changed = [
            YangPath(pk=pk, parent_id=pks.get(path.rpartition("/")[0]))
            for pk, path, parent_id in rows
            if parent_id != pks.get(path.rpartition("/")[0])
        ]
        YangPath.objects.bulk_update(changed, ["parent"], batch_size=1000)


def clear_parents(apps, schema_editor):
    """Undo `set_parents`."""
    YangPath = apps.get_model("nautobot_golden_config_extension_yang", "YangPath")
    YangPath.objects.update(parent=None)


class Migration(migrations.Migration):
    dependencies = [
        ("nautobot_golden_config_extension_yang", "0003_yangpath_parent"),
    ]

    operations = [
        migrations.RunPython(set_parents, clear_parents),
    ]
