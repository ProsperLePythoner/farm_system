from django.db import migrations


def sync_sales_role_access(apps, schema_editor):
    database = schema_editor.connection.alias
    Group = apps.get_model("auth", "Group")
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")

    administrator = Group.objects.using(database).filter(name="Administrator").first()
    if administrator is not None:
        audit_type, _ = ContentType.objects.using(database).get_or_create(
            app_label="sales",
            model="financialauditlog",
        )
        audit_permission, _ = Permission.objects.using(database).get_or_create(
            content_type=audit_type,
            codename="view_sales_audit",
            defaults={"name": "Can view sales financial audit history"},
        )
        administrator.permissions.add(audit_permission)

    farm_manager = Group.objects.using(database).filter(name="Farm Manager").first()
    if farm_manager is not None:
        restricted_permissions = Permission.objects.using(database).filter(
            content_type__app_label__in=("customers", "sales"),
            content_type__model__in=(
                "customer",
                "order",
                "orderitem",
                "payment",
                "financialauditlog",
            ),
        )
        farm_manager.permissions.remove(*restricted_permissions)


class Migration(migrations.Migration):
    dependencies = [
        ("sales", "0004_financialauditlog"),
    ]

    operations = [
        migrations.RunPython(sync_sales_role_access, migrations.RunPython.noop),
    ]
