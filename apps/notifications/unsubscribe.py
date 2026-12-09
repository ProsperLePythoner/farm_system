"""Signed one-click unsubscribe links for notification emails."""

from django.conf import settings
from django.core import signing
from django.urls import reverse

from .categories import CATEGORY_BY_KEY

SALT = "notification-unsubscribe"


def make_token(user, category):
    return signing.dumps({"u": user.pk, "c": category}, salt=SALT)


def read_token(token):
    """Return (user_id, category) for a genuine token, otherwise None."""
    try:
        data = signing.loads(token, salt=SALT)
        user_id, category = int(data["u"]), data["c"]
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        return None
    if category not in CATEGORY_BY_KEY:
        return None
    return user_id, category


def unsubscribe_url(user, category):
    path = reverse("notifications:unsubscribe", args=[make_token(user, category)])
    return f"{settings.SITE_URL}{path}"
