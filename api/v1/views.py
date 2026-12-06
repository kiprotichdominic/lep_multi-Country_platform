from drf_spectacular.utils import extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import CurrentUserSerializer


class MeView(APIView):
    """Who am I? Lets clients (and the demo) confirm authentication and role."""

    @extend_schema(responses=CurrentUserSerializer, tags=["auth"])
    def get(self, request: Request) -> Response:
        return Response(CurrentUserSerializer(request.user).data)
