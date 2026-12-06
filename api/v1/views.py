from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import viewsets
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from countries.models import Country

from .filters import CountryFilter
from .mixins import CountryScopedMixin
from .serializers import CountryDetailSerializer, CountryListSerializer, CurrentUserSerializer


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
