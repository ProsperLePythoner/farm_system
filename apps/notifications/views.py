"""Notification preferences (used by the Preferences menu) and one-click unsubscribe."""

import json

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse
from django.shortcuts import render
from django.views import View
from django.views.decorators.http import require_http_methods

from .categories import ALL, CATEGORIES, CATEGORY_BY_KEY
from .models import NotificationOptOut
from .unsubscribe import read_token


def preference_state(user):
    """Everything the Preferences menu needs to draw the email toggles."""
    opted_out = set(
        NotificationOptOut.objects.filter(user=user).values_list("category", flat=True)
    )
    return {
        "email": user.email,
        "all_enabled": ALL not in opted_out,
        "categories": [
            {
                "key": category.key,
                "label": category.label,
                "description": category.description,
                "enabled": category.key not in opted_out,
            }
            for category in CATEGORIES
            if user.has_perms(category.permissions)
        ],
    }


def set_opt_out(user, category, opted_out):
    if opted_out:
        NotificationOptOut.objects.get_or_create(user=user, category=category)
    else:
        NotificationOptOut.objects.filter(user=user, category=category).delete()


class NotificationPreferencesView(LoginRequiredMixin, View):
    """GET returns the user's email settings; POST changes one toggle."""

    def get(self, request):
        return JsonResponse(preference_state(request.user))

    def post(self, request):
        try:
            data = json.loads(request.body or b"{}")
            category = data["category"]
            enabled = data["enabled"]
        except (ValueError, KeyError, TypeError):
            return JsonResponse({"detail": "Invalid request."}, status=400)
        if (
            not isinstance(category, str)
            or (category != ALL and category not in CATEGORY_BY_KEY)
            or not isinstance(enabled, bool)
        ):
            return JsonResponse({"detail": "Unknown setting."}, status=400)
        if category != ALL and not request.user.has_perms(
            CATEGORY_BY_KEY[category].permissions
        ):
            return JsonResponse(
                {"detail": "This setting is not available for your role."},
                status=403,
            )
        set_opt_out(request.user, category, opted_out=not enabled)
        return JsonResponse(preference_state(request.user))


@login_not_required
@require_http_methods(["GET", "POST"])
def unsubscribe(request, token):
    """One-click unsubscribe from the link in an email.

    The link works without logging in (the token is signed and proves it came
    from an email we sent). Opening it only shows a confirmation; the change is
    made by the button, so mail scanners that pre-open links cannot unsubscribe
    anyone by accident.
    """
    parsed = read_token(token)
    user = get_user_model().objects.filter(pk=parsed[0]).first() if parsed else None
    if user is None:
        return render(request, "notifications/unsubscribe.html", {"state": "invalid"}, status=400)

    category = CATEGORY_BY_KEY[parsed[1]]
    if not user.has_perms(category.permissions):
        return render(
            request,
            "notifications/unsubscribe.html",
            {"state": "invalid"},
            status=400,
        )
    if request.method == "POST":
        set_opt_out(user, category.key, opted_out=True)
        state = "done"
    else:
        state = "confirm"
    return render(
        request,
        "notifications/unsubscribe.html",
        {"state": state, "category": category},
    )
