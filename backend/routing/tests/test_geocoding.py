from urllib.parse import parse_qs, urlparse

import pytest
import responses
from django.test import Client

from routing.services import mapbox
from routing.services.geocoding import Place, find_place, normalize_query, parse_places, search_places

GEOCODE_URL = "https://api.mapbox.com/search/geocode/v6/forward"

FEATURES = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-87.624421, 41.875562]},
            "properties": {
                "feature_type": "place",
                "name": "Chicago",
                "full_address": "Chicago, Illinois, United States",
                "place_formatted": "Illinois, United States",
                "coordinates": {"longitude": -87.624421, "latitude": 41.875562},
            },
        },
        {
            # No full_address and no properties.coordinates: fall back to the other fields.
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-89.66, 39.80]},
            "properties": {"name": "Chicago Ave", "place_formatted": "Springfield, Illinois"},
        },
        {"type": "Feature", "properties": {"name": "No coordinates"}},
    ],
}


def query_of(call) -> dict[str, list[str]]:
    return parse_qs(urlparse(call.request.url).query)


def test_parse_places() -> None:
    assert parse_places(FEATURES) == [
        Place("Chicago", "Chicago, Illinois, United States", 41.875562, -87.624421),
        Place("Chicago Ave", "Chicago Ave, Springfield, Illinois", 39.80, -89.66),
    ]


def test_search_places_request_and_cache(mocked: responses.RequestsMock) -> None:
    mocked.get(GEOCODE_URL, json=FEATURES)
    first = search_places("  Chicago,   IL ")
    again = search_places("chicago, il")  # same normalised query: served from cache

    assert first == again
    assert first[0].name == "Chicago"
    assert len(mocked.calls) == 1
    params = query_of(mocked.calls[0])
    assert params["q"] == ["chicago, il"]
    assert params["country"] == ["us,ca"]
    assert params["limit"] == ["5"]


def test_country_setting_is_used(mocked: responses.RequestsMock, settings) -> None:
    settings.GEOCODE_COUNTRIES = "us"
    mocked.get(GEOCODE_URL, json=FEATURES)
    search_places("chicago")
    assert query_of(mocked.calls[0])["country"] == ["us"]


@pytest.mark.parametrize("query", ["", "ab", "  ab  ", "a;", ";;;"])
def test_minimum_three_characters(query: str) -> None:
    with pytest.raises(ValueError):
        search_places(query)


def test_normalize_query() -> None:
    assert normalize_query("  Denver;  CO ") == "denver co"


def test_find_place_not_found(mocked: responses.RequestsMock) -> None:
    mocked.get(GEOCODE_URL, json={"type": "FeatureCollection", "features": []})
    with pytest.raises(mapbox.LocationNotFound):
        find_place("nowhere at all")


# --- Endpoint -----------------------------------------------------------------


@pytest.mark.parametrize("q", ["", "ab", "  a ", ";;;"])
def test_geocode_endpoint_rejects_short_queries(client: Client, q: str) -> None:
    response = client.get("/api/geocode/", {"q": q})
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "invalid_request"
    # "" is caught as blank by DRF itself; the others by the 3-character rule.
    assert error["message"] in ("Search: Enter at least 3 characters.", "Search: This field may not be blank.")
    assert "q" in error["fields"]


def test_geocode_endpoint_requires_q(client: Client) -> None:
    assert client.get("/api/geocode/").status_code == 400


def test_geocode_endpoint_returns_places(client: Client, mocked: responses.RequestsMock) -> None:
    mocked.get(GEOCODE_URL, json=FEATURES)
    response = client.get("/api/geocode/", {"q": "Chicago"})
    assert response.status_code == 200
    assert response.json()[0] == {
        "name": "Chicago",
        "full_address": "Chicago, Illinois, United States",
        "lat": 41.875562,
        "lon": -87.624421,
    }


def test_geocode_endpoint_without_token_hides_details(client: Client, settings) -> None:
    settings.MAPBOX_TOKEN = ""
    response = client.get("/api/geocode/", {"q": "Chicago"})
    assert response.status_code == 503
    assert response.json() == {
        "error": {"code": "service_not_configured", "message": "Routing service is not configured."}
    }


def test_geocode_endpoint_upstream_failure(client: Client, mocked: responses.RequestsMock) -> None:
    mocked.get(GEOCODE_URL, status=503)
    response = client.get("/api/geocode/", {"q": "Chicago"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "routing_unavailable"
