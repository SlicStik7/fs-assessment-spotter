from collections.abc import Iterator

import pytest
import responses
from django.core.cache import cache

TEST_TOKEN = "pk.test-token-never-real"


@pytest.fixture(autouse=True)
def _isolated(settings) -> Iterator[None]:
    """Every test gets a fake token and an empty in-memory cache, whatever DEBUG says."""
    settings.MAPBOX_TOKEN = TEST_TOKEN
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "tests"}
    }
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def mocked() -> Iterator[responses.RequestsMock]:
    """Mock HTTP: any request without a registered response fails the test."""
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        yield rsps
