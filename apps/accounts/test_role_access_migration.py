from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.urls import reverse


class ExistingRoleAccessMigrationTests(TransactionTestCase):
    migrate_from = ("accounts", None)
    migrate_to = ("accounts", "0001_sync_sales_role_access")

    def test_existing_role_groups_are_synchronized(self):
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])

        administrator = Group.objects.create(name="Administrator")
        farm_manager = Group.objects.create(name="Farm Manager")
        audit_permission = Permission.objects.get(
            content_type__app_label="sales",
            codename="view_sales_audit",
        )
        farm_manager_permissions = Permission.objects.filter(
            content_type__app_label__in=("customers", "sales"),
            content_type__model__in=(
                "customer",
                "order",
                "orderitem",
                "payment",
                "financialauditlog",
            ),
        )
        administrator.permissions.remove(audit_permission)
        farm_manager.permissions.add(*farm_manager_permissions)

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])

        administrator.refresh_from_db()
        farm_manager.refresh_from_db()
        self.assertTrue(administrator.permissions.filter(pk=audit_permission.pk).exists())
        self.assertFalse(farm_manager.permissions.filter(
            content_type__app_label__in=("customers", "sales"),
            content_type__model__in=(
                "customer",
                "order",
                "orderitem",
                "payment",
                "financialauditlog",
            ),
        ).exists())

        administrator_user = get_user_model().objects.create_user(
            "migrated-administrator",
            password="test-password",
        )
        administrator_user.groups.add(administrator)
        farm_manager_user = get_user_model().objects.create_user(
            "migrated-farm-manager",
            password="test-password",
        )
        farm_manager_user.groups.add(farm_manager)

        self.client.force_login(administrator_user)
        self.assertEqual(
            self.client.get(reverse("sales:financial-audit")).status_code,
            200,
        )
        self.client.force_login(farm_manager_user)
        self.assertEqual(
            self.client.get(reverse("sales:order-list")).status_code,
            403,
        )
