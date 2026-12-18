import pytest
import requests
import responses

from routing.services import mapbox
from routing.tests.conftest import TEST_TOKEN

URL = "https://api.mapbox.com/test/endpoint"


def test_missing_token_raises_config_error(settings) -> None:
    settings.MAPBOX_TOKEN = ""
    with pytest.raises(mapbox.ConfigError):
        mapbox.get_json("/test/endpoint", {})


def test_token_sent_as_query_param(mocked: responses.RequestsMock) -> None:
    mocked.get(URL, json={"ok": True})
    assert mapbox.get_json("/test/endpoint", {"q": "x"}) == {"ok": True}
    assert f"access_token={TEST_TOKEN}" in mocked.calls[0].request.url


def test_timeout_maps_to_upstream_error_without_token(mocked: responses.RequestsMock) -> None:
    mocked.get(URL, body=requests.ReadTimeout(f"read timed out: {URL}?access_token={TEST_TOKEN}"))
    with pytest.raises(mapbox.UpstreamError) as info:
        mapbox.get_json("/test/endpoint", {})
    assert "did not respond" in str(info.value)
    assert TEST_TOKEN not in str(info.value)
    assert info.value.__cause__ is None and info.value.__suppress_context__


def test_connection_error_maps_to_upstream_error(mocked: responses.RequestsMock) -> None:
    mocked.get(URL, body=requests.ConnectionError(f"{URL}?access_token={TEST_TOKEN}"))
    with pytest.raises(mapbox.UpstreamError) as info:
        mapbox.get_json("/test/endpoint", {})
    assert TEST_TOKEN not in str(info.value)


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, mapbox.ConfigError),
        (403, mapbox.ConfigError),
        (429, mapbox.RateLimited),  # an UpstreamError subclass
        (500, mapbox.UpstreamError),
        (503, mapbox.UpstreamError),
        (422, mapbox.UpstreamError),
    ],
)
def test_http_errors(mocked: responses.RequestsMock, status: int, error: type[Exception]) -> None:
    mocked.get(URL, status=status, json={"message": f"bad token {TEST_TOKEN}"})
    with pytest.raises(error) as info:
        mapbox.get_json("/test/endpoint", {})
    assert TEST_TOKEN not in str(info.value)


@pytest.mark.parametrize("code", ["NoRoute", "NoSegment"])
def test_no_route_codes(mocked: responses.RequestsMock, code: str) -> None:
    mocked.get(URL, json={"code": code, "routes": []})
    with pytest.raises(mapbox.NoRouteFound):
        mapbox.get_json("/test/endpoint", {})


def test_non_json_success_is_upstream_error(mocked: responses.RequestsMock) -> None:
    mocked.get(URL, body="<html>oops</html>")
    with pytest.raises(mapbox.UpstreamError):
        mapbox.get_json("/test/endpoint", {})
