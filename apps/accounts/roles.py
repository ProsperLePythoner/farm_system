"""Canonical application roles and the Django model permissions they receive."""

ROLE_ADMINISTRATOR = "Administrator"
ROLE_FARM_MANAGER = "Farm Manager"
ROLE_HARVEST_MANAGER = "Harvest Manager"
ROLE_SALES_MANAGER = "Sales Manager"
ROLE_STAFF = "Staff"

ROLE_NAMES = (
    ROLE_ADMINISTRATOR,
    ROLE_FARM_MANAGER,
    ROLE_HARVEST_MANAGER,
    ROLE_SALES_MANAGER,
    ROLE_STAFF,
)

OPERATIONAL_MODELS = {
    "crops": ("crop", "field", "planting"),
    "harvests": ("harvest",),
    "customers": ("customer",),
    "sales": ("order", "orderitem", "payment"),
}


def model_permissions(app_label, model_names, actions):
    """Build Django's ``app_label.action_model`` permission identifiers."""
    return tuple(
        f"{app_label}.{action}_{model_name}"
        for model_name in model_names
        for action in actions
    )


ALL_OPERATIONAL_PERMISSIONS = tuple(
    permission
    for app_label, model_names in OPERATIONAL_MODELS.items()
    for permission in model_permissions(
        app_label,
        model_names,
        ("view", "add", "change", "delete"),
    )
)
READ_OPERATIONAL_PERMISSIONS = tuple(
    permission
    for app_label, model_names in OPERATIONAL_MODELS.items()
    for permission in model_permissions(app_label, model_names, ("view",))
)

ROLE_PERMISSIONS = {
    # These are generated Django model permissions; custom view checks and
    # template visibility still need to request the relevant permissions.
    ROLE_ADMINISTRATOR: ALL_OPERATIONAL_PERMISSIONS + (
        "auth.view_user",
        "auth.add_user",
        "auth.change_user",
        "sales.view_sales_audit",
    ),
    ROLE_FARM_MANAGER: (
        *model_permissions(
            "crops",
            ("crop", "field", "planting"),
            ("view", "add", "change", "delete"),
        ),
        *model_permissions(
            "harvests",
            ("harvest",),
            ("view", "add", "change", "delete"),
        ),
    ),
    ROLE_HARVEST_MANAGER: (
        *model_permissions("crops", ("crop", "field", "planting"), ("view",)),
        "harvests.view_harvest",
        "harvests.add_harvest",
        "harvests.change_harvest",
    ),
    ROLE_SALES_MANAGER: (
        *model_permissions("crops", ("crop", "field", "planting"), ("view",)),
        "harvests.view_harvest",
        *model_permissions("customers", ("customer",), ("view", "add", "change")),
        *model_permissions("sales", ("order", "orderitem"), ("view", "add", "change")),
        *model_permissions("sales", ("payment",), ("view", "add", "change", "delete")),
        "sales.view_sales_audit",
    ),
    ROLE_STAFF: tuple(
        permission
        for permission in READ_OPERATIONAL_PERMISSIONS
        if permission != "sales.view_payment"
    ),
}
