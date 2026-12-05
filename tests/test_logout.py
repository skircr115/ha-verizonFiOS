"""Issue #27: end the router session after every poll and connection test.

``SessionRouter`` mirrors a browser capture of a CR1000A: loginStatus.cgi reports
a session ``token`` (and islogin=1) while logged in, and /logout.cgi only ends
the session for ``POST token=<session token>``, answering 302 to "/".
"""

from __future__ import annotations

import pytest
from aiohttp import web

from custom_components.verizon_fios.verizon_api import VerizonRouterAPI

from .fake_router import TOKEN, FakeRouter

SESSION_TOKEN = "SESSIONTOKEN456"


class SessionRouter(FakeRouter):
    def __init__(self) -> None:
        super().__init__()
        self.session_alive = False
        self.logout_attempts: list[tuple[str, str | None]] = []
        self.status_fails = False

    async def _login(self, request):
        response = await super()._login(request)
        if self.accept_login:
            self.session_alive = True
        return response

    async def _token(self, request):
        self.requests.append(("GET", request.path))
        if self.status_fails and self.session_alive:
            return web.Response(status=500)
        if self.session_alive and request.cookies.get("sysauth"):
            body = {"loginToken": TOKEN, "token": SESSION_TOKEN, "islogin": "1"}
        else:
            body = {"loginToken": TOKEN, "token": "", "islogin": "0"}
        return web.json_response(body)

    async def _logout(self, request):
        form = await request.post()
        self.logout_attempts.append((request.method, form.get("token")))
        self.requests.append((request.method, request.path))
        if (
            request.method != "POST"
            or form.get("token") != SESSION_TOKEN
            or request.cookies.get("sysauth") != "session-cookie-value"
        ):
            return web.Response(status=403, text="forbidden")
        self.session_alive = False
        self.logouts += 1
        return web.Response(status=302, headers={"Location": "/"})


@pytest.fixture
async def router():
    router = SessionRouter()
    await router.start()
    yield router
    await router.stop()


def make_api(router: FakeRouter) -> VerizonRouterAPI:
    return VerizonRouterAPI(router.url, "admin", "pw")


async def test_fetch_really_ends_the_session(router) -> None:
    data = await make_api(router).fetch_router_data()

    assert data["router_name"] == "TestRouter"  # harness sanity check
    assert router.logins == 1
    assert router.logouts == 1
    assert router.session_alive is False
    # a POST carrying the *session* token, not the login token
    assert router.logout_attempts == [("POST", SESSION_TOKEN)]
    # logout is the very last request, after the data has been read
    assert router.requests[-1] == ("POST", "/logout.cgi")


async def test_connection_test_ends_session(router) -> None:
    assert await make_api(router).test_connection() is True
    assert router.logouts == 1
    assert router.session_alive is False


async def test_repeated_polls_do_not_accumulate_sessions(router) -> None:
    api = make_api(router)
    for _ in range(5):
        await api.fetch_router_data()
    assert router.logins == 5
    assert router.logouts == 5
    assert router.session_alive is False


async def test_session_ended_even_when_fetch_fails(router) -> None:
    router.basic_status = 500
    with pytest.raises(Exception, match="cgi_basic.js"):
        await make_api(router).fetch_router_data()
    assert router.logouts == 1
    assert router.session_alive is False


async def test_no_logout_when_login_failed(router) -> None:
    router.accept_login = False
    with pytest.raises(Exception, match="Login failed"):
        await make_api(router).fetch_router_data()
    assert router.logout_attempts == []


async def test_no_logout_post_when_session_token_unavailable(router) -> None:
    """If loginStatus fails after the poll, skip logout and keep the data."""
    router.status_fails = True
    # status_fails only bites once logged in, so the login token fetch works
    data = await make_api(router).fetch_router_data()
    assert data["router_name"] == "TestRouter"
    assert router.logout_attempts == []


async def test_logout_rejected_does_not_break_update() -> None:
    class Rejecting(SessionRouter):
        async def _logout(self, request):
            self.requests.append((request.method, request.path))
            return web.Response(status=500)

    router = Rejecting()
    await router.start()
    try:
        data = await make_api(router).fetch_router_data()
        assert data["router_name"] == "TestRouter"
        assert router.session_alive is True  # rejected, but the update succeeded
    finally:
        await router.stop()


async def test_missing_logout_endpoint_does_not_break_update() -> None:
    """A router without the logout endpoint (404) must be harmless."""
    router = SessionRouter()
    router.logout_path = None
    await router.start()
    try:
        api = make_api(router)
        assert (await api.fetch_router_data())["router_name"] == "TestRouter"
        assert await api.test_connection() is True
    finally:
        await router.stop()


async def test_logout_failure_does_not_mask_the_real_error() -> None:
    router = SessionRouter()
    router.logout_path = None  # logout will 404
    router.basic_status = 500
    await router.start()
    try:
        with pytest.raises(Exception, match="Failed to fetch cgi_basic.js: 500"):
            await make_api(router).fetch_router_data()
    finally:
        await router.stop()
