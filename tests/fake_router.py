"""A small fake Verizon router (CR1000A-style web API) for tests."""

from __future__ import annotations

from aiohttp import web

BASIC_JS = (
    "addROD(\"router_name\", 'TestRouter');\n"
    "addROD(\"hardware_model\", 'CR1000A');\n"
    'addROD("dump_toplogy_map_info", {"nodes": []});\n'
)
# The router wraps the device list in an object, as sensor.py expects.
OWL_JS = (
    'addROD("known_device_list", {"known_devices": [{"mac": "AA:BB:CC:DD:EE:FF", '
    '"name": "Test Phone", "ip": "192.168.1.50", "activity": 1}]});\n'
)

TOKEN = "TOKENVALUE123"


class FakeRouter:
    """Serves the endpoints the integration talks to, with knobs for failures."""

    def __init__(self) -> None:
        self.token_body = f'{{"loginToken": "{TOKEN}"}}'
        self.token_status = 200
        self.accept_login = True
        self.login_status: int | None = None  # set to force an HTTP status
        self.basic_status = 200
        self.basic_js: str | bytes = BASIC_JS
        self.owl_status = 200  # status code, or "drop" to kill the connection
        self.owl_js: str | bytes = OWL_JS
        self.logout_path: str | None = "/logout.cgi"  # None = no logout endpoint
        self.logout_status = 200
        self.requests: list[tuple[str, str]] = []
        self.chr30a = False  # True = answer like a CHR30A instead
        self.logins = 0
        self.logouts = 0
        self.url = ""
        self._runner: web.AppRunner | None = None

    # -- handlers -----------------------------------------------------------
    async def _token(self, request: web.Request) -> web.Response:
        self.requests.append(("GET", request.path))
        return web.Response(
            text=self.token_body,
            status=self.token_status,
            content_type="application/json",
        )

    async def _chr30a_token(self, request: web.Request) -> web.Response:
        self.requests.append(("POST", request.path))
        if not self.chr30a:
            return web.Response(status=404)
        return web.json_response({"failedCount": 0})

    async def _login(self, request: web.Request) -> web.Response:
        self.requests.append(("POST", request.path))
        if self.login_status is not None:
            return web.Response(status=self.login_status, text="error")
        if not self.accept_login:
            return web.Response(status=200, text="bad credentials")
        self.logins += 1
        response = web.Response(status=302, headers={"Location": "/"})
        response.set_cookie("sysauth", "session-cookie-value")
        return response

    async def _basic(self, request: web.Request) -> web.Response:
        self.requests.append(("GET", request.path))
        return web.Response(body=self.basic_js, status=self.basic_status)

    async def _owl(self, request: web.Request) -> web.Response:
        self.requests.append(("GET", request.path))
        if self.owl_status == "drop":
            assert request.transport is not None
            request.transport.close()
            return web.Response(status=500)
        return web.Response(body=self.owl_js, status=self.owl_status)

    async def _logout(self, request: web.Request) -> web.Response:
        self.requests.append((request.method, request.path))
        self.logouts += 1
        return web.Response(status=self.logout_status, text="bye")

    # -- lifecycle ------------------------------------------------------------
    async def start(self) -> str:
        app = web.Application()
        app.add_routes(
            [
                web.get("/loginStatus.cgi", self._token),
                web.post("/login.cgi", self._login),
                web.post("/CRSP/open/getLoginToken", self._chr30a_token),
                web.get("/cgi/cgi_basic.js", self._basic),
                web.get("/cgi/cgi_owl.js", self._owl),
            ]
        )
        if self.logout_path:
            app.add_routes(
                [
                    web.get(self.logout_path, self._logout),
                    web.post(self.logout_path, self._logout),
                ]
            )
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        return self.url

    async def stop(self) -> None:
        if self._runner:
            await self._runner.cleanup()
