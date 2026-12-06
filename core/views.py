from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render

from api.throttling import login_wait_seconds


def too_many_attempts(request, retry_after: int):
    response = render(request, "429.html", {"retry_after": retry_after}, status=429)
    response["Retry-After"] = str(retry_after)
    return response


class ThrottledLoginView(auth_views.LoginView):
    """The web login shares the API's login limits, so it is no side door."""

    template_name = "registration/login.html"

    def post(self, request, *args, **kwargs):
        wait = login_wait_seconds(request)
        if wait:
            return too_many_attempts(request, wait)
        return super().post(request, *args, **kwargs)


@login_required
def dashboard(request):
    # Placeholder values only. Replace these with data from your own models.
    context = {
        "countries": [
            {"name": "Westeros", "beneficiaries": 120},
            {"name": "Essos", "beneficiaries": 85},
            {"name": "Ulthos", "beneficiaries": 95},
        ]
    }
    return render(request, "core/dashboard.html", context)


def health(request):
    return JsonResponse({"status": "ok"})
