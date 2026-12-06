from rest_framework.pagination import PageNumberPagination


class StandardPagination(PageNumberPagination):
    """``?page=2&page_size=50``. Page size is capped so clients cannot dump a table."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100
