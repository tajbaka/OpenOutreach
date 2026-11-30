import pytest
from django.db import connection


@pytest.fixture
def pg(db):
    if connection.vendor != "postgresql":
        pytest.skip("raw dashboard SQL runs in the isolated dashboard PostgreSQL suite")
    return connection.connection
