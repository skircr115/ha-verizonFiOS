"""Issue #27: end the router session after every poll and connection test."""

from __future__ import annotations

import pytest

from custom_components.verizon_fios.verizon_api import VerizonRouterAPI

from .fake_router import FakeRouter


class CookieRecordingRouter(FakeRouter):
    """Fake router that also records the session cookie sent on logout."""

    def __init__(self) -> None:
        super().__init__()
        self.logout_cookies: list[str | None] = []

    async def _logout(self, request):
        self.logout_cookies.append(request.cookies.get("sysauth"))
        return await super()._logout(request)


@pytest.fixture
async def router():
    router = CookieRecordingRouter()
    await router.start()
    yield router
    await router.stop()


def make_api(router: FakeRouter) -> VerizonRouterAPI:
    return VerizonRouterAPI(router.url, "admin", "pw")


async def test_fetch_ends_session_once_with_session_cookie(router) -> None:
    data = await make_api(router).fetch_router_data()

    assert data["router_name"] == "TestRouter"  # harness sanity check
    assert router.logins == 1
    assert router.logouts == 1
    assert router.logout_cookies == ["session-cookie-value"]
    # logout is the very last request, after the data has been read
    assert router.requests[-1] == ("GET", "/logout.cgi")


async def test_connection_test_ends_session(router) -> None:
    assert await make_api(router).test_connection() is True
    assert router.logouts == 1


async def test_session_ended_even_when_fetch_fails(router) -> None:
    router.basic_status = 500
    with pytest.raises(Exception, match="cgi_basic.js"):
        await make_api(router).fetch_router_data()
    assert router.logouts == 1


async def test_no_logout_when_login_failed(router) -> None:
    router.accept_login = False
    with pytest.raises(Exception, match="Login failed"):
        await make_api(router).fetch_router_data()
    assert router.logouts == 0


async def test_logout_error_status_does_not_break_update(router) -> None:
    router.logout_status = 500
    data = await make_api(router).fetch_router_data()
    assert data["router_name"] == "TestRouter"


async def test_missing_logout_endpoint_does_not_break_update() -> None:
    """A wrong/unsupported logout path (404) must be harmless."""
    router = CookieRecordingRouter()
    router.logout_path = None
    await router.start()
    try:
        api = make_api(router)
        assert (await api.fetch_router_data())["router_name"] == "TestRouter"
        assert await api.test_connection() is True
    finally:
        await router.stop()


async def test_logout_failure_does_not_mask_the_real_error() -> None:
    router = CookieRecordingRouter()
    router.logout_path = None  # logout will 404
    router.basic_status = 500
    await router.start()
    try:
        with pytest.raises(Exception, match="Failed to fetch cgi_basic.js: 500"):
            await make_api(router).fetch_router_data()
    finally:
        await router.stop()
