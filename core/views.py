"""Server-rendered web UI.

Every page uses the same building blocks as the REST API, so the two can
never disagree:

* querysets start from ``Model.objects.for_user(request.user)`` (country
  scoping; other countries' objects are 404),
* figures come from ``dashboards.services``,
* records are created and moved through ``records.services``,
* the records list reuses the API's ``RecordFilter``.
"""

from __future__ import annotations

import datetime

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, ProtectedError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.models import Role, User
from api.throttling import login_wait_seconds
from api.v1.filters import RecordFilter
from countries.models import Country, CountryConfiguration, District, Program
from countries.presets import WORKFLOWS
from countries.tenancy import sees_all_countries, visible_country_id
from dashboards.services import (
    consolidated_stats,
    country_stats,
    latest_records,
    ordered_statuses,
)
from records.models import OperationalRecord
from records.services import (
    InvalidTransition,
    allowed_transitions_for,
    change_status,
    create_record,
)

from .forms import (
    CountryForm,
    CountryRulesForm,
    DistrictAddForm,
    ProgramAddForm,
    RecordForm,
    UserAccountForm,
    district_formset,
    program_formset,
)

PAGE_SIZE = 25


# --- Authentication ---------------------------------------------------------------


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

    def form_valid(self, form):
        response = super().form_valid(form)
        if not self.request.POST.get("remember"):
            # Without "Remember me" the session ends when the browser closes.
            self.request.session.set_expiry(0)
        return response


def health(request):
    return JsonResponse({"status": "ok"})


# --- Dashboards ---------------------------------------------------------------------


@login_required
def dashboard(request):
    """LEP Administrators get the consolidated view; country users their country's."""
    user = request.user
    if sees_all_countries(user):
        stats = consolidated_stats(user)
        statuses = list(stats["by_status"])
        totals = stats["totals"]
        # One cell per status column; None = the status is not in that workflow.
        rows = [
            {**row, "cells": [(s, row["by_status"].get(s)) for s in statuses]}
            for row in stats["countries"]
        ]
        chart_data = {
            "months": _month_labels(stats["trend"]["months"]),
            "trend": [{"name": row["name"], "data": row["trend"]} for row in stats["countries"]],
            "sparks": {
                "beneficiaries": _cumulative(stats["trend"]["total"]),
                "recent": stats["trend"]["total"],
            },
            "status": {
                "labels": [_label(status) for status in statuses],
                "values": list(stats["by_status"].values()),
            },
            "active": {"active": totals["active"], "total": totals["beneficiaries"]},
        }
        context = {
            "stats": stats,
            "statuses": statuses,
            "rows": rows,
            "chart_data": chart_data,
            "recent_change": _percent_change(
                totals["registered_last_30_days"], totals["registered_previous_30_days"]
            ),
            "active_share": _share(totals["active"], totals["beneficiaries"]),
            "latest": latest_records(user),
        }
        return render(request, "core/dashboard_consolidated.html", context)
    country_id = visible_country_id(user)
    if country_id is None:
        raise PermissionDenied
    return _country_dashboard(request, country_id)


@login_required
def country_dashboard(request, pk: int):
    return _country_dashboard(request, pk)


def _breadcrumbs(*crumbs: tuple[str, str | None]) -> dict:
    """Context for the page header: the trail (current page last) and the "Back" link."""
    return {"breadcrumbs": list(crumbs), "back_url": crumbs[-2][1]}


def _country_dashboard(request, pk: int):
    country = get_object_or_404(
        Country.objects.for_user(request.user).select_related("configuration"), pk=pk
    )
    stats = country_stats(request.user, country)
    chart_data = {
        "months": _month_labels(stats["trend"]["months"]),
        "trend": [{"name": country.name, "data": stats["trend"]["counts"]}],
        "sparks": {
            "beneficiaries": _cumulative(stats["trend"]["counts"]),
            "recent": stats["trend"]["counts"],
        },
        "status": {
            "labels": [_label(status) for status in stats["by_status"]],
            "values": list(stats["by_status"].values()),
        },
        "active": {"active": stats["active"], "total": stats["beneficiaries"]},
    }
    context = {
        "country": country,
        "stats": stats,
        "chart_data": chart_data,
        "recent_change": _percent_change(
            stats["registered_last_30_days"], stats["registered_previous_30_days"]
        ),
        "active_share": _share(stats["active"], stats["beneficiaries"]),
        "latest": latest_records(request.user, country),
    }
    if sees_all_countries(request.user):
        context.update(_breadcrumbs(("Dashboard", reverse("dashboard")), (country.name, None)))
    return render(request, "core/dashboard_country.html", context)


# --- Records -----------------------------------------------------------------------


SORT_OPTIONS = [
    ("", "Newest registration"),
    ("registration_date", "Oldest registration"),
    ("beneficiary_reference", "Reference A–Z"),
    ("-beneficiary_reference", "Reference Z–A"),
    ("status", "Status"),
]
FILTER_LABELS = {
    "search": "Reference",
    "country": "Country",
    "status": "Status",
    "program": "Program",
    "district": "District",
    "registered_from": "From",
    "registered_to": "To",
    "ordering": "Sorted by",
}
# Filters tucked behind "More filters"; the panel opens when any of them is set.
ADVANCED_FILTERS = ("program", "district", "registered_from", "registered_to", "ordering")


@login_required
def record_list(request):
    user = request.user
    records = (
        OperationalRecord.objects.for_user(user)
        .select_related("country", "district", "program")
        .order_by("-registration_date", "-id")
    )
    record_filter = RecordFilter(request.GET, queryset=records)
    if record_filter.is_valid():
        filtered = record_filter.qs
    else:
        filtered = records.none()
        messages.error(request, "Some filters were not valid; showing no results.")

    page = Paginator(filtered, PAGE_SIZE).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    countries = Country.objects.for_user(user).order_by("name")
    show_country = sees_all_countries(user)

    # Program and district options follow the chosen country (LEP Admins).
    programs, districts = Program.objects.for_user(user), District.objects.for_user(user)
    selected_country = request.GET.get("country", "") if show_country else ""
    if selected_country:
        programs = programs.filter(country__code=selected_country)
        districts = districts.filter(country__code=selected_country)

    context = {
        "page": page,
        "filters": request.GET,
        "filter_errors": record_filter.errors,
        "querystring": query.urlencode(),
        "show_country": show_country,
        "countries": countries,
        "statuses": ordered_statuses(list(countries)),
        "programs": _distinct_choices(programs),
        "districts": _distinct_choices(districts),
        "sort_options": SORT_OPTIONS,
        "active_filters": _active_filters(request, countries, programs, districts),
        "advanced_count": sum(1 for k in ADVANCED_FILTERS if request.GET.get(k, "").strip()),
    }
    return render(request, "core/record_list.html", context)


def _distinct_choices(queryset):
    return queryset.order_by("name").values("code", "name").distinct()


def _active_filters(request, countries, programs, districts) -> list[dict]:
    """Chips for applied filters, each with a link that removes just that filter."""
    names = {
        "country": {c.code: c.name for c in countries},
        "program": dict(programs.values_list("code", "name")),
        "district": dict(districts.values_list("code", "name")),
        "ordering": dict(SORT_OPTIONS),
    }
    chips = []
    for key, label in FILTER_LABELS.items():
        value = request.GET.get(key, "").strip()
        if not value:
            continue
        display = names.get(key, {}).get(value, value)
        if key == "status":
            display = _label(value)
        remaining = request.GET.copy()
        remaining.pop(key, None)
        remaining.pop("page", None)
        chips.append({"label": label, "value": display, "remove": remaining.urlencode()})
    return chips


@login_required
def record_create(request):
    """Country users register in their own country.

    LEP Admins pick the country on the same page: changing it reloads the form
    with that country's districts, programs and extra fields (the URL carries
    ``?country=<pk>``). With no country in the URL they start on the one they
    used last, or the first active one.
    """
    user = request.user
    country = _country_for_new_record(request)
    countries = []
    if sees_all_countries(user):
        countries = list(Country.objects.for_user(user).filter(is_active=True).order_by("name"))
    if country is None:
        if not sees_all_countries(user):
            raise PermissionDenied
        if not countries:
            return render(
                request,
                "core/record_form.html",
                {"form": None, "countries": [], **_new_record_crumbs()},
            )
        last_used = request.session.get(LAST_RECORD_COUNTRY_KEY)
        default = next((c for c in countries if c.pk == last_used), countries[0])
        return redirect(f"{reverse('record_create')}?country={default.pk}")

    # Keep the date already picked when an admin switches country.
    initial = {}
    if request.GET.get("registration_date"):
        initial["registration_date"] = request.GET["registration_date"]
    form = RecordForm(country, request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            record = create_record(
                user=user,
                country=country if sees_all_countries(user) else None,
                district_code=form.cleaned_data["district"],
                program_code=form.cleaned_data["program"],
                registration_date=form.cleaned_data["registration_date"],
                extra_data=form.extra_data(),
            )
        except ValidationError as exc:
            form.add_service_errors(exc.message_dict)
        else:
            request.session[LAST_RECORD_COUNTRY_KEY] = country.pk
            messages.success(request, f"Record {record.beneficiary_reference} created.")
            return redirect("record_detail", public_id=record.public_id)
    return render(
        request,
        "core/record_form.html",
        {"form": form, "country": country, "countries": countries, **_new_record_crumbs()},
    )


@login_required
def record_detail(request, public_id):
    user = request.user
    record = get_object_or_404(
        OperationalRecord.objects.for_user(user).select_related(
            "country", "district", "program", "created_by"
        ),
        public_id=public_id,
    )
    if request.method == "POST":
        new_status = request.POST.get("status", "")
        try:
            change_status(user=user, record=record, new_status=new_status)
        except InvalidTransition as exc:
            messages.error(request, exc.messages[0])
        except (ValidationError, PermissionDenied):
            messages.error(request, "That status change is not allowed.")
        else:
            messages.success(request, f"Status changed to {new_status.replace('_', ' ')}.")
        return redirect("record_detail", public_id=record.public_id)

    rules = record.country.get_rules()
    extra = [
        (spec.label or name.replace("_", " ").capitalize(), record.extra_data.get(name))
        for name, spec in rules.extra_fields.items()
    ]
    allowed = allowed_transitions_for(user, record)
    final = {status for status in rules.statuses if not rules.allowed_transitions(status)}
    # The country's workflow as steps: where the record is, and where it can go next.
    steps = [
        {
            "status": status,
            "state": "current"
            if status == record.status
            else "next"
            if status in allowed
            else "other",
            "final": status in final,
        }
        for status in rules.statuses
    ]
    context = {
        "record": record,
        "extra": extra,
        "allowed": allowed,
        "forward": [s for s in allowed if s != "rejected"],
        "can_reject": "rejected" in allowed,
        "steps": steps,
        "final_statuses": final,
        **_breadcrumbs(
            ("Records", reverse("record_list")),
            (record.country.name, f"{reverse('record_list')}?country={record.country.code}"),
            (record.beneficiary_reference, None),
        ),
    }
    return render(request, "core/record_detail.html", context)


# --- Countries -------------------------------------------------------------------------


def _require_lep_admin(user) -> None:
    if not user.is_lep_admin:
        raise PermissionDenied


@login_required
def country_list(request):
    """Every country with its rules and size, for LEP Administrators."""
    user = request.user
    _require_lep_admin(user)
    countries = (
        Country.objects.for_user(user)
        .select_related("configuration")
        .annotate(
            district_count=Count("districts", distinct=True),
            program_count=Count("programs", distinct=True),
            record_count=Count("records", distinct=True),
        )
        .order_by("-is_active", "name")
    )
    rows = []
    for country in countries:
        config = getattr(country, "configuration", None)
        rows.append(
            {
                "country": country,
                "workflow": WORKFLOWS[config.workflow].label if config else "Standard",
                "reference": country.reference_example(),
            }
        )
    return render(request, "core/country_list.html", {"rows": rows})


@login_required
def country_create(request):
    """Add a country with its rules and, optionally, its first districts and programs."""
    _require_lep_admin(request.user)
    return _country_form_page(request, Country())


def _admin_country(request, pk: int) -> Country:
    _require_lep_admin(request.user)
    return get_object_or_404(
        Country.objects.for_user(request.user)
        .select_related("configuration")
        .annotate(record_count=Count("records")),
        pk=pk,
    )


@login_required
def country_detail(request, pk: int):
    """One country's settings, rules, districts and programs, with its actions."""
    return _render_country_detail(request, _admin_country(request, pk))


# The kinds of reference data that can be added from the country detail page.
REFERENCE_ADD_FORMS = {"districts": DistrictAddForm, "programs": ProgramAddForm}


@login_required
@require_POST
def country_reference_add(request, pk: int, kind: str):
    """Add one district or program to a country, from its detail page."""
    country = _admin_country(request, pk)
    form_class = REFERENCE_ADD_FORMS.get(kind)
    if form_class is None:
        raise Http404
    form = form_class(country, request.POST, prefix=form_class.noun)
    if not form.is_valid():
        return _render_country_detail(request, country, {kind: form}, open_form=kind)
    try:
        row = form.save()
    except IntegrityError:
        # Rare: the same code or name added at the same moment by someone else.
        form.add_error(None, f"That {form.noun} was just added by someone else.")
        return _render_country_detail(request, country, {kind: form}, open_form=kind)
    messages.success(request, f"{row.name} ({row.code}) added to {country.name}.")
    return redirect(reverse("country_detail", args=[country.pk]) + f"#{kind}")


def _render_country_detail(request, country: Country, bound=None, open_form=None):
    rules = country.get_rules()
    config = getattr(country, "configuration", None)
    workflow = WORKFLOWS[config.workflow if config else "standard"]
    bound = bound or {}
    add_forms = {
        kind: bound.get(kind) or form_class(country, prefix=form_class.noun)
        for kind, form_class in REFERENCE_ADD_FORMS.items()
    }
    context = {
        "country": country,
        "workflow": workflow,
        "statuses": rules.statuses,
        "extra": [
            {"label": spec.label or name, "required": spec.required}
            for name, spec in rules.extra_fields.items()
        ],
        "required_fields": [
            spec.label or name for name, spec in rules.extra_fields.items() if spec.required
        ],
        "config": config,
        "reference_prefix": country.reference_format()[0],
        "reference_digits": country.reference_format()[1],
        "version": config.version if config else None,
        "districts": country.districts.annotate(record_count=Count("records")).order_by("name"),
        "programs": country.programs.annotate(record_count=Count("records")).order_by(
            "-is_active", "name"
        ),
        "district_form": add_forms["districts"],
        "program_form": add_forms["programs"],
        "open_form": open_form,
        **_breadcrumbs(("Countries", reverse("country_list")), (country.name, None)),
    }
    return render(request, "core/country_detail.html", context)


@login_required
def country_edit(request, pk: int):
    """Change a country's details and rules, and add districts or programs."""
    _require_lep_admin(request.user)
    country = get_object_or_404(
        Country.objects.for_user(request.user).select_related("configuration"), pk=pk
    )
    return _country_form_page(request, country)


@login_required
@require_POST
def country_set_active(request, pk: int):
    """Deactivate (or reactivate) a country. Its data stays; new records are refused."""
    _require_lep_admin(request.user)
    country = get_object_or_404(Country.objects.for_user(request.user), pk=pk)
    country.is_active = request.POST.get("active") == "1"
    country.save(update_fields=["is_active", "updated_at"])
    if country.is_active:
        messages.success(request, f"{country.name} is active again.")
    else:
        messages.success(
            request, f"{country.name} deactivated. Its records are kept; new ones are refused."
        )
    return redirect("country_detail", pk=country.pk)


def _country_form_page(request, country: Country):
    """Add or edit form. Everything is saved in one transaction, so a country is
    never left half set up."""
    is_new = country.pk is None
    saved_name = country.name  # The form writes typed values onto the instance.
    data = request.POST if request.method == "POST" else None
    country_form = CountryForm(data, instance=country)
    try:
        config = country.configuration
    except CountryConfiguration.DoesNotExist:
        # The rules are validated against the country's code (the reference prefix
        # defaults to it), so a new configuration shares the form's country instance.
        config = CountryConfiguration(country=country_form.instance)
    rules_form = CountryRulesForm(data, instance=config)
    districts = _reference_rows(district_formset, District, country, data, "districts")
    programs = _reference_rows(program_formset, Program, country, data, "programs")
    forms_ = (country_form, rules_form, districts, programs)
    # A list, not a generator: every form is validated so all errors show at once.
    if data is not None and all([form.is_valid() for form in forms_]):
        try:
            with transaction.atomic():
                country = country_form.save()
                rules_form.instance.country = country
                rules_form.save()
                for formset in (districts, programs):
                    _save_reference_rows(formset, country)
        except (IntegrityError, ProtectedError):
            # Rare: two rows swapping names, or a record added to a row being removed.
            messages.error(
                request, "Districts or programs changed meanwhile; check and save again."
            )
            return redirect(request.get_full_path())
        if is_new:
            message = f"{country.name} added."
            if not (districts.kept_count and programs.kept_count):
                message += " Add its districts and programs before registering records."
            messages.success(request, message)
            return redirect("country_dashboard", pk=country.pk)
        messages.success(request, f"{country.name} saved.")
        return redirect("country_detail", pk=country.pk)

    if is_new:
        title, crumbs = (
            "Add country",
            [("Countries", reverse("country_list")), ("Add country", None)],
        )
    else:
        title = f"Edit {saved_name}"
        crumbs = [
            ("Countries", reverse("country_list")),
            (saved_name, reverse("country_detail", args=[country.pk])),
            ("Edit", None),
        ]
    context = {
        "is_new": is_new,
        "title": title,
        "country_form": country_form,
        "rules_form": rules_form,
        "districts": districts,
        "programs": programs,
        "has_records": not is_new and country.records.exists(),
        **_breadcrumbs(*crumbs),
    }
    return render(request, "core/country_form.html", context)


def _reference_rows(factory, model, country: Country, data, prefix: str):
    """A formset of the country's districts or programs, each with its record count."""
    rows = (
        model.objects.filter(country=country).annotate(record_count=Count("records"))
        if country.pk
        else model.objects.none()
    )
    formset = factory(data, queryset=rows.order_by("name"), prefix=prefix)
    if data is None and not rows:
        formset.extra = 1  # Start with one blank row (also the no-JavaScript fallback).
    return formset


def _save_reference_rows(formset, country: Country) -> None:
    rows = formset.save(commit=False)
    for row in formset.deleted_objects:
        row.delete()
    for row in rows:
        row.country = country
        row.save()


# --- Users ---------------------------------------------------------------------------


def _require_user_manager(user) -> None:
    """LEP Admins manage every account; Country Admins those of their own country."""
    if not (user.is_lep_admin or user.is_country_admin):
        raise PermissionDenied


def _can_manage(viewer, account) -> bool:
    """Whether ``viewer`` may change ``account`` (already scoped to the viewer).

    Never an account with more power than the viewer's own: changing its
    password would hand that power over.
    """
    if account.is_lep_admin and not viewer.is_lep_admin:
        return False
    if account.is_superuser and not viewer.is_superuser:
        return False
    if account.is_staff and not viewer.is_staff:
        return False
    return viewer.is_lep_admin or viewer.is_country_admin


def _managed_account(request, pk: int) -> User:
    _require_user_manager(request.user)
    account = get_object_or_404(User.objects.for_user(request.user), pk=pk)
    if not _can_manage(request.user, account):
        raise PermissionDenied
    return account


@login_required
def user_list(request):
    user = request.user
    _require_user_manager(user)
    users = User.objects.for_user(user).select_related("country").order_by("username")
    role = request.GET.get("role", "")
    if role in Role.values:
        users = users.filter(role=role)
    search = request.GET.get("search", "").strip()
    if search:
        users = users.filter(username__icontains=search)
    page = Paginator(users, PAGE_SIZE).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    context = {
        "page": page,
        "roles": Role.choices,
        "filters": request.GET,
        "querystring": query.urlencode(),
        "show_country": sees_all_countries(user),
        "manageable": {account.pk for account in page if _can_manage(user, account)},
    }
    return render(request, "core/user_list.html", context)


@login_required
def user_create(request):
    _require_user_manager(request.user)
    return _user_form_page(request, User())


@login_required
def user_edit(request, pk: int):
    return _user_form_page(request, _managed_account(request, pk))


@login_required
@require_POST
def user_set_active(request, pk: int):
    """Deactivate (or reactivate) an account. Its records stay; it can't sign in."""
    account = _managed_account(request, pk)
    name = account.get_full_name() or account.username
    if account.pk == request.user.pk:
        messages.error(request, "You can't deactivate your own account.")
        return redirect("user_detail", pk=account.pk)
    account.is_active = request.POST.get("active") == "1"
    account.save(update_fields=["is_active"])
    if account.is_active:
        messages.success(request, f"{name} can sign in again.")
    else:
        messages.success(request, f"{name} deactivated. The records they registered are kept.")
    return redirect("user_detail", pk=account.pk)


def _user_form_page(request, account: User):
    is_new = account.pk is None
    saved_name = account.get_full_name() or account.username  # The form edits the instance.
    data = request.POST if request.method == "POST" else None
    form = UserAccountForm(request.user, data, instance=account)
    if data is not None and form.is_valid():
        try:
            with transaction.atomic():
                account = form.save()
        except IntegrityError:
            # Rare: the same username saved at the same moment by someone else.
            form.add_error("username", "That username is already taken.")
        else:
            if account.pk == request.user.pk and form.cleaned_data.get("password1"):
                update_session_auth_hash(request, account)  # Stay signed in.
            name = account.get_full_name() or account.username
            messages.success(request, f"{name} added." if is_new else f"{name} saved.")
            return redirect("user_detail", pk=account.pk)

    users = ("Users", reverse("user_list"))
    if is_new:
        title, crumbs = "Add user", [users, ("Add user", None)]
    else:
        title = f"Edit {saved_name}"
        crumbs = [users, (saved_name, reverse("user_detail", args=[account.pk])), ("Edit", None)]
    context = {
        "is_new": is_new,
        "title": title,
        "form": form,
        "account": account,
        "country_name": None if request.user.is_lep_admin else request.user.country.name,
        "admin_console": not is_new and request.user.is_lep_admin and request.user.is_staff,
        **_breadcrumbs(*crumbs),
    }
    return render(request, "core/user_form.html", context)


ROLE_SCOPE = {
    Role.LEP_ADMIN: "All countries: dashboards, records, country rules and users.",
    Role.COUNTRY_ADMIN: "One country: its dashboard, records and users.",
    Role.COUNTRY_OFFICER: "One country: its dashboard and records.",
}


@login_required
def user_detail(request, pk: int):
    """One account, with its edit and deactivate actions. Same audience and scope
    as the user list."""
    viewer = request.user
    _require_user_manager(viewer)
    account = get_object_or_404(
        User.objects.for_user(viewer).select_related("country").prefetch_related("groups"),
        pk=pk,
    )
    # Only records the viewer may see count, so a country admin never learns
    # about another country's records through this page.
    records = (
        OperationalRecord.objects.for_user(viewer)
        .filter(created_by=account)
        .select_related("country", "program")
    )
    by_status = dict(
        records.order_by().values_list("status").annotate(n=Count("id")).values_list("status", "n")
    )
    context = {
        "account": account,
        "role_scope": ROLE_SCOPE.get(account.role, ""),
        "groups": [group.name for group in account.groups.all()],
        "record_count": sum(by_status.values()),
        "by_status": sorted(by_status.items(), key=lambda item: -item[1]),
        "recent": records[:10],
        "show_country": sees_all_countries(viewer),
        "can_manage": _can_manage(viewer, account),
        "is_self": account.pk == viewer.pk,
        "admin_console": viewer.is_lep_admin and viewer.is_staff,
        **_breadcrumbs(
            ("Users", reverse("user_list")),
            (account.get_full_name() or account.username, None),
        ),
    }
    return render(request, "core/user_detail.html", context)


# --- Helpers -------------------------------------------------------------------------


LAST_RECORD_COUNTRY_KEY = "last_record_country"


def _new_record_crumbs() -> dict:
    return _breadcrumbs(("Records", reverse("record_list")), ("New record", None))


def _country_for_new_record(request) -> Country | None:
    user = request.user
    own = visible_country_id(user)
    if own is not None:
        return Country.objects.select_related("configuration").get(pk=own)
    country_id = request.GET.get("country", "")
    if sees_all_countries(user) and country_id.isdigit():
        return (
            Country.objects.for_user(user)
            .select_related("configuration")
            .filter(pk=country_id, is_active=True)
            .first()
        )
    return None


# --- Dashboard helpers ---------------------------------------------------------------


def _label(status: str) -> str:
    return status.replace("_", " ").capitalize()


def _month_labels(months: list[str]) -> list[str]:
    """'2026-01' -> 'Jan 26'."""
    return [datetime.date.fromisoformat(f"{m}-01").strftime("%b %y") for m in months]


def _cumulative(values: list[int]) -> list[int]:
    total, running = 0, []
    for value in values:
        total += value
        running.append(total)
    return running


def _percent_change(current: int, previous: int) -> int | None:
    """Whole-number % change; None when there is no previous period to compare."""
    if not previous:
        return None
    return round((current - previous) / previous * 100)


def _share(part: int, whole: int) -> int:
    return round(part / whole * 100) if whole else 0
