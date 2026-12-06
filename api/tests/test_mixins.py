import pytest
from rest_framework import generics
from rest_framework.test import APIRequestFactory

from accounts.tests.factories import UserFactory
from api.v1.mixins import CountryScopedMixin
from countries.models import District
from countries.tests.factories import DistrictFactory

pytestmark = pytest.mark.django_db


def view_for(view_class, user):
    view = view_class()
    view.request = APIRequestFactory().get("/")
    view.request.user = user
    return view


def test_view_without_scoped_model_fails_loudly():
    class Forgotten(CountryScopedMixin, generics.ListAPIView):
        pass

    with pytest.raises(NotImplementedError, match="must set scoped_model"):
        view_for(Forgotten, UserFactory()).get_queryset()


def test_default_queryset_is_scoped_to_the_users_country():
    class Districts(CountryScopedMixin, generics.ListAPIView):
        scoped_model = District

    mine, _theirs = DistrictFactory(), DistrictFactory()
    user = UserFactory(country=mine.country)

    assert list(view_for(Districts, user).get_queryset()) == [mine]
