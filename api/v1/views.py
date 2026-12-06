from django.core.exceptions import ValidationError
from django.urls import reverse
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins, status, viewsets
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from countries.models import Country
from countries.tenancy import sees_all_countries
from records.models import OperationalRecord
from records.services import change_status, create_record

from .filters import CountryFilter, RecordFilter, UserFilter
from .mixins import CountryScopedMixin
from .permissions import IsLEPAdminOrCountryAdmin
from .serializers import (
    CountryDetailSerializer,
    CountryListSerializer,
    CurrentUserSerializer,
    RecordCreateSerializer,
    RecordDetailSerializer,
    RecordSerializer,
    RecordStatusSerializer,
    UserSerializer,
)

UUID_PATTERN = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


class MeView(APIView):
    """Who am I? Lets clients (and the demo) confirm authentication and role."""

    @extend_schema(responses=CurrentUserSerializer, tags=["auth"])
    def get(self, request: Request) -> Response:
        return Response(CurrentUserSerializer(request.user).data)


@extend_schema_view(
    list=extend_schema(
        summary="List countries visible to the caller",
        description="LEP Administrators see every country; country users see only their own.",
        tags=["countries"],
    ),
    retrieve=extend_schema(
        summary="Country details and the rules for creating records there",
        description="Another country's id returns 404, exactly like a missing one.",
        tags=["countries"],
    ),
)
class CountryViewSet(CountryScopedMixin, viewsets.ReadOnlyModelViewSet):
    scoped_model = Country
    filterset_class = CountryFilter
    lookup_value_regex = r"\d+"

    def refine_queryset(self, queryset):
        queryset = queryset.order_by("name")
        if self.action == "retrieve":
            queryset = queryset.select_related("configuration").prefetch_related(
                "districts", "programs"
            )
        return queryset

    def get_serializer_class(self):
        return CountryDetailSerializer if self.action == "retrieve" else CountryListSerializer


@extend_schema_view(
    list=extend_schema(
        summary="List operational records visible to the caller",
        description="Newest registration first. Filters only narrow the caller's records.",
        tags=["records"],
    ),
    retrieve=extend_schema(
        summary="One record, with the status changes the caller may make next",
        description="Another country's record returns 404, exactly like a missing one.",
        tags=["records"],
    ),
    create=extend_schema(
        summary="Register a beneficiary record",
        description=(
            "Country users always create in their own country. LEP Administrators must "
            "send `country`. A blank or missing reference is generated."
        ),
        request=RecordCreateSerializer,
        responses={201: RecordDetailSerializer},
        tags=["records"],
    ),
    partial_update=extend_schema(
        summary="Change a record's status",
        description="Only `status` can change, and only to a status the workflow allows.",
        request=RecordStatusSerializer,
        responses={200: RecordDetailSerializer},
        tags=["records"],
    ),
)
class RecordViewSet(
    CountryScopedMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    scoped_model = OperationalRecord
    filterset_class = RecordFilter
    lookup_field = "public_id"
    lookup_url_kwarg = "id"
    lookup_value_regex = UUID_PATTERN
    # PUT and DELETE are deliberately absent: records are never replaced or deleted
    # through the API, and only the status changes after creation.
    http_method_names = ["get", "post", "patch", "head", "options"]

    def refine_queryset(self, queryset):
        return queryset.select_related("country", "district", "program", "created_by").order_by(
            "-registration_date", "-id"
        )

    def get_serializer_class(self):
        return RecordDetailSerializer if self.action == "retrieve" else RecordSerializer

    def create(self, request: Request) -> Response:
        payload = RecordCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = dict(payload.validated_data)
        record = create_record(
            user=request.user,
            country=self._requested_country(data.pop("country", None)),
            beneficiary_reference=data.get("beneficiary_reference", ""),
            district_code=data["district"],
            program_code=data["program"],
            registration_date=data["registration_date"],
            extra_data=data.get("extra_data"),
        )
        body = RecordDetailSerializer(record, context=self.get_serializer_context()).data
        location = reverse("api:v1:record-detail", kwargs={"id": record.public_id})
        return Response(body, status=status.HTTP_201_CREATED, headers={"Location": location})

    def partial_update(self, request: Request, id=None) -> Response:
        record = self.get_object()  # scoped: another country's record is a 404
        payload = RecordStatusSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        change_status(user=request.user, record=record, new_status=payload.validated_data["status"])
        record.refresh_from_db()
        return Response(RecordDetailSerializer(record, context=self.get_serializer_context()).data)

    def _requested_country(self, code: str | None) -> Country | None:
        """Only LEP Administrators choose a country; country users always use their own."""
        if not code or not sees_all_countries(self.request.user):
            return None
        country = Country.objects.for_user(self.request.user).filter(code=code.upper()).first()
        if country is None:
            raise ValidationError({"country": [f"Unknown country '{code}'."]})
        return country


@extend_schema_view(
    list=extend_schema(
        summary="List user accounts the caller administers",
        description=(
            "LEP Administrators see every account; Country Administrators see the "
            "accounts of their own country; Country Officers are refused (403)."
        ),
        tags=["users"],
    ),
)
class UserViewSet(CountryScopedMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    scoped_model = User
    permission_classes = [IsLEPAdminOrCountryAdmin]
    serializer_class = UserSerializer
    filterset_class = UserFilter

    def refine_queryset(self, queryset):
        return queryset.select_related("country").order_by("username")
