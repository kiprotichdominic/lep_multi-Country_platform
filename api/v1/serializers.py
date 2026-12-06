from rest_framework import serializers

from accounts.models import User
from countries.models import Country


class CountrySummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Country
        fields = ["id", "code", "name"]


class CurrentUserSerializer(serializers.ModelSerializer):
    """The authenticated user's own profile. Fields are listed explicitly so
    password hashes, permissions and superuser flags can never leak."""

    country = CountrySummarySerializer(read_only=True)
    role_display = serializers.CharField(source="get_role_display", read_only=True)

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "first_name",
            "last_name",
            "email",
            "role",
            "role_display",
            "country",
        ]
        read_only_fields = fields
