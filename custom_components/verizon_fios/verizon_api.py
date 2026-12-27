"""Verizon Router API handler."""

import asyncio
from contextlib import AsyncExitStack
import hashlib
import json
import logging
import re
from typing import Any

import aiohttp
import homeassistant.util.ssl as ha_ssl

_LOGGER = logging.getLogger(__name__)

# Ends the router web session. Taken from a browser capture of the router UI's
# "Sign Out": POST /logout.cgi with the form field ``token`` set to the session
# token that loginStatus.cgi reports while logged in (not the login token),
# answered with a 302 to "/".
LOGOUT_PATH = "/logout.cgi"

# Only the CHR30A has this path. It answers a POST without credentials with
# JSON that includes ``failedCount``.
CHR30A_TOKEN_PATH = "/CRSP/open/getLoginToken"


class VerizonRouterError(Exception):
    """The router could not supply the data needed for an update."""


class VerizonConnectionError(VerizonRouterError):
    """The router could not be reached or did not answer as expected."""


class VerizonNoTokenError(VerizonConnectionError):
    """Something answered at the router URL, but without a login token."""


class VerizonAuthError(VerizonRouterError):
    """The router answered, but rejected the username or password."""


# A complete JavaScript string literal in either kind of quotes
_JS_STRING = r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')"""

_MAC_HEX = re.compile(r"^[0-9a-f]{12}$")


def router_id_from_data(data: dict[str, Any] | None) -> str | None:
    """Return the router's MAC (12 lowercase hex digits) from parsed data.

    The first topology node is the router. Returns None if it has no
    usable MAC, so callers can fall back to another identifier.
    """
    try:
        mac = data["topology"]["nodes"][0]["device_mac"]  # type: ignore[index]
    except (KeyError, IndexError, TypeError):
        return None
    if not isinstance(mac, str):
        return None
    mac = mac.strip().lower().replace(":", "").replace("-", "").replace(".", "")
    return mac if _MAC_HEX.match(mac) else None


def _is_session_limit(body: str) -> bool:
    """Return True if a 403 login answer means the router has no free session.

    The quantum-gateway library reads the same answer: ``flag`` 2, along with
    ``maxsession``.
    """
    try:
        data = json.loads(body)
    except ValueError:
        return False
    return isinstance(data, dict) and str(data.get("flag")) == "2"


class VerizonRouterAPI:
    """Handle Verizon Router API communication."""

    def __init__(self, router_url: str, username: str, password: str):
        """Initialize the API handler."""
        self.router_url = router_url
        self.username = username
        self.password = password
        # Single SSL context created via the public API and reused for every
        # connection. Use Home Assistant's helper to prevent blocking event loop.
        self._ssl_context = ha_ssl.get_default_no_verify_context()
        # Variables whose parse failure was already logged at WARNING, so a
        # persistent problem is reported once per load, not on every poll.
        self._parse_warned: set[str] = set()
        # True while cgi_owl.js keeps failing, so the fallback warning is
        # logged once when it starts failing, not on every poll.
        self._owl_failing = False
        # Stays logged in between device list polls (see fetch_device_data)
        self._device_session: aiohttp.ClientSession | None = None

    def _arc_md5(self, text: str) -> str:
        """Verizon's custom ArcMD5 hash: MD5 -> SHA512."""
        md5_hash = hashlib.md5(text.encode()).hexdigest()
        sha512_hash = hashlib.sha512(md5_hash.encode("ascii")).hexdigest()
        return sha512_hash

    def _login_encode(self, password: str, token: str) -> str:
        """Encode password with token: SHA512(token + ArcMD5(password))."""
        arc_md5_result = self._arc_md5(password)
        combined = token + arc_md5_result
        final_hash = hashlib.sha512(combined.encode("ascii")).hexdigest()
        return final_hash

    def _hash_username(self, username: str) -> str:
        """Hash username using ArcMD5."""
        return self._arc_md5(username)

    def _convert_js_to_json(self, value_str: str) -> str:
        """Convert JavaScript string literals to JSON-compatible double quotes.

        The router returns data as JavaScript with single-quoted strings.
        A simple regex replacement (e.g. s/'([^']*)'/"\\1"/) breaks on
        apostrophes inside double-quoted strings and on escaped quotes inside
        single-quoted strings.  This method walks the string character by
        character, tracking context so that:

        - Double-quoted strings pass through unchanged (preserving any
          apostrophes they contain), except that \\' becomes a bare '.
        - Single-quoted strings are converted to double-quoted, with:
            - \\' (escaped single quote) → bare '
            - bare " inside the string → \\"
        """
        result = []
        i = 0
        length = len(value_str)

        while i < length:
            char = value_str[i]

            # --- double-quoted string: pass through unchanged ---
            if char == '"':
                result.append(char)
                i += 1
                while i < length:
                    c = value_str[i]
                    if value_str.startswith("\\'", i):
                        # \' is valid in JavaScript but not in JSON
                        result.append("'")
                        i += 2
                        continue
                    result.append(c)
                    if c == "\\" and i + 1 < length:
                        # Escaped char — consume both bytes without interpreting
                        i += 1
                        result.append(value_str[i])
                    elif c == '"':
                        # Closing double quote
                        i += 1
                        break
                    i += 1
                continue

            # --- single-quoted string: convert to double-quoted ---
            if char == "'":
                result.append('"')  # Opening single quote → double quote
                i += 1
                while i < length:
                    c = value_str[i]
                    if c == "\\" and i + 1 < length:
                        next_c = value_str[i + 1]
                        if next_c == "'":
                            # \' inside single-quoted string is just a literal '
                            # No need to escape ' inside double quotes
                            result.append("'")
                            i += 2
                        else:
                            # All other escape sequences pass through as-is
                            result.append(c)
                            result.append(next_c)
                            i += 2
                        continue
                    if c == '"':
                        # Bare double quote inside a single-quoted string must
                        # be escaped so the output is valid JSON
                        result.append('\\"')
                        i += 1
                        continue
                    if c == "'":
                        # Closing single quote → double quote
                        result.append('"')
                        i += 1
                        break
                    result.append(c)
                    i += 1
                continue

            # --- anything else: pass through ---
            result.append(char)
            i += 1

        return "".join(result)

    def _parse_js_value(self, js_content: str, variable_name: str) -> Any:
        """Parse JavaScript variable values from router response."""
        start = rf'addROD\("{variable_name}",\s*'
        # Skip over whole strings, so a ");" inside one doesn't end the value
        match = re.search(
            start + rf"((?:{_JS_STRING}|[^\"'])+?)\s*\);", js_content, re.DOTALL
        )
        if not match:
            # Unbalanced quotes: take everything up to the first ");"
            match = re.search(start + r"(.+?)\s*\);", js_content, re.DOTALL)

        if not match:
            return None

        try:
            value_str = match.group(1).strip()

            # For complex objects/arrays, find the matching closing bracket
            # by walking character-by-character.  string_char tracks whether
            # we are inside a string and, if so, which quote character opened
            # it.  This prevents mismatched quotes (e.g. an apostrophe inside
            # a double-quoted string) from confusing the bracket counter.
            if value_str.startswith("{") or value_str.startswith("["):
                bracket_count = 0
                brace_count = 0
                end_pos = 0
                string_char = None  # None = not in string; '"' or "'" = in string
                escape_next = False

                for i, char in enumerate(value_str):
                    if escape_next:
                        escape_next = False
                        continue
                    if char == "\\":
                        escape_next = True
                        continue
                    if string_char is not None:
                        # Inside a string — only the matching quote closes it
                        if char == string_char:
                            string_char = None
                        continue
                    # Not inside a string
                    if char in ('"', "'"):
                        string_char = char
                        continue

                    if char == "{":
                        brace_count += 1
                    elif char == "}":
                        brace_count -= 1
                    elif char == "[":
                        bracket_count += 1
                    elif char == "]":
                        bracket_count -= 1

                    if brace_count == 0 and bracket_count == 0:
                        end_pos = i + 1
                        break

                if end_pos > 0:
                    value_str = value_str[:end_pos]

            # Convert JS single-quoted strings to JSON double-quoted strings
            value_str = self._convert_js_to_json(value_str)
            # Remove trailing commas before closing brackets (invalid in JSON)
            value_str = re.sub(r",(\s*[}\]])", r"\1", value_str)

            return json.loads(value_str)
        except Exception as e:  # pylint: disable=broad-except
            if variable_name not in self._parse_warned:
                self._parse_warned.add(variable_name)
                _LOGGER.warning(
                    "Could not parse %s from the router response "
                    "(further failures are logged at debug level): %s",
                    variable_name,
                    e,
                )
            else:
                _LOGGER.debug("Error parsing %s: %s", variable_name, e)
            return None

    async def _get_login_status(self, session: aiohttp.ClientSession) -> dict[str, Any]:
        """Get the login token and session state from the router.

        Raises VerizonConnectionError if the router can't be reached, or
        VerizonNoTokenError if the answer has no token.
        """
        try:
            async with session.get(
                f"{self.router_url}/loginStatus.cgi",
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                _LOGGER.debug("Token request status: %s", response.status)
                if response.status != 200:
                    raise VerizonNoTokenError(
                        f"Could not get login token (HTTP {response.status})"
                    )
                text = await response.text()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            raise VerizonConnectionError(
                f"Could not get login token ({type(err).__name__}: {err})"
            ) from err

        _LOGGER.debug("Token response received (%d bytes)", len(text))
        try:
            data = json.loads(text)
        except json.JSONDecodeError as err:
            raise VerizonNoTokenError(
                f"Could not get login token (response is not JSON: {err})"
            ) from err

        token = data.get("loginToken") if isinstance(data, dict) else None
        if not token:
            keys = sorted(data) if isinstance(data, dict) else []
            raise VerizonNoTokenError(
                f"Could not get login token: No loginToken in response (keys: {keys})"
            )
        _LOGGER.debug("Successfully retrieved login token")
        return data

    async def _login(self, session: aiohttp.ClientSession, token: str) -> None:
        """Log in to the router.

        Raises VerizonAuthError when the router answers but does not accept
        the credentials, and VerizonConnectionError when it can't be reached
        or answers with a server error.
        """
        username_hash = self._hash_username(self.username)
        password_hash = self._login_encode(self.password, token)

        _LOGGER.debug("Attempting router login")

        login_data = {
            "luci_username": username_hash,
            "luci_password": password_hash,
            "luci_view": "Desktop",
            "luci_token": token,
            "luci_keep_login": "0",
        }

        headers = {
            "Origin": self.router_url,
            "Referer": f"{self.router_url}/",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        }

        try:
            async with session.post(
                f"{self.router_url}/login.cgi",
                data=login_data,
                headers=headers,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as response:
                status = response.status
                set_cookie = response.headers.get("Set-Cookie", "")
                body = await response.text(errors="replace") if status == 403 else ""
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            raise VerizonConnectionError(
                f"Login request failed ({type(err).__name__}: {err})"
            ) from err

        _LOGGER.debug("Login response status: %s", status)

        if status >= 500:
            raise VerizonConnectionError(f"Login failed (router error HTTP {status})")

        if status == 403 and _is_session_limit(body):
            raise VerizonConnectionError(
                "Login failed (too many people are logged in to the router)"
            )

        if status == 302:
            match = re.search(r"sysauth=([^;]+)", set_cookie)
            if match and match.group(1):
                _LOGGER.debug("Login successful")
                return
            cookies = session.cookie_jar.filter_cookies(self.router_url)
            for cookie in cookies.values():
                if cookie.key == "sysauth" and cookie.value:
                    _LOGGER.debug("Login successful")
                    return

        # The router answered but did not start a session: wrong credentials.
        raise VerizonAuthError(
            f"Login failed - the router rejected the credentials (HTTP {status})"
        )

    async def _authenticate(self, session: aiohttp.ClientSession) -> None:
        """Get a login token and log in. Raises a VerizonRouterError subclass."""
        status = await self._get_login_status(session)
        await self._login(session, status["loginToken"])

    async def _logout(self, session: aiohttp.ClientSession) -> None:
        """End the router session. Best effort: never raises."""
        try:
            timeout = aiohttp.ClientTimeout(total=5)
            async with session.get(
                f"{self.router_url}/loginStatus.cgi", timeout=timeout
            ) as response:
                status = json.loads(await response.text())
            token = status.get("token") if status.get("islogin") == "1" else None
            if not token:
                _LOGGER.debug("No active session token; skipping logout")
                return
            async with session.post(
                f"{self.router_url}{LOGOUT_PATH}",
                data={"token": token},
                headers={
                    "Referer": f"{self.router_url}/",
                    "Origin": self.router_url,
                },
                allow_redirects=False,
                timeout=timeout,
            ) as response:
                _LOGGER.debug("Logout response status: %s", response.status)
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.debug("Logout request failed: %s", err)

    async def is_chr30a(self) -> bool:
        """Return True if the router is a CHR30A, which needs another integration.

        Sends no credentials, so it can't count as a failed login. Never raises.
        """
        try:
            async with aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(ssl=self._ssl_context),
                timeout=aiohttp.ClientTimeout(total=10),
            ) as session, session.post(
                f"{self.router_url.rstrip('/')}{CHR30A_TOKEN_PATH}",
                headers={"Content-Type": "application/json"},
            ) as response:
                if response.status != 200:
                    return False
                data = json.loads(await response.text())
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as err:
            _LOGGER.debug("CHR30A check failed: %s", err)
            return False
        return isinstance(data, dict) and "failedCount" in data

    async def validate_credentials(self) -> None:
        """Log in once and log out again.

        Raises VerizonAuthError for rejected credentials and
        VerizonConnectionError for anything else that goes wrong.
        """
        _LOGGER.debug("Testing connection to %s", self.router_url)

        # SSL context is set on the connector; individual requests inherit it
        # automatically — no need to pass ssl= on each call.
        connector = aiohttp.TCPConnector(ssl=self._ssl_context)
        cookie_jar = aiohttp.CookieJar(unsafe=True)
        timeout = aiohttp.ClientTimeout(total=30)

        try:
            async with aiohttp.ClientSession(
                connector=connector, cookie_jar=cookie_jar, timeout=timeout
            ) as session, AsyncExitStack() as cleanup:
                await self._authenticate(session)
                # Runs before the session closes, whatever happens next
                cleanup.push_async_callback(self._logout, session)
        except VerizonRouterError:
            raise
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            raise VerizonConnectionError(
                f"Connection failed ({type(err).__name__}: {err})"
            ) from err
        finally:
            # Ensure connector is properly closed
            if not connector.closed:
                await connector.close()

    async def test_connection(self) -> bool:
        """Return True if we can log in to the router (errors are logged)."""
        try:
            await self.validate_credentials()
        except VerizonRouterError as err:
            _LOGGER.warning("Connection test failed: %s", err)
            return False
        return True

    async def fetch_router_data(self) -> dict[str, Any]:
        """Fetch all router data."""
        connector = aiohttp.TCPConnector(ssl=self._ssl_context)
        cookie_jar = aiohttp.CookieJar(unsafe=True)
        timeout = aiohttp.ClientTimeout(total=60)

        try:
            async with aiohttp.ClientSession(
                connector=connector, cookie_jar=cookie_jar, timeout=timeout
            ) as session, AsyncExitStack() as cleanup:
                # Login (raises VerizonAuthError or VerizonConnectionError)
                await self._authenticate(session)

                # Runs before the session closes, whatever happens next
                cleanup.push_async_callback(self._logout, session)

                # Fetch data files
                headers = {"Referer": f"{self.router_url}/"}

                # Get cgi_basic.js
                async with session.get(
                    f"{self.router_url}/cgi/cgi_basic.js",
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as response:
                    if response.status != 200:
                        raise VerizonConnectionError(
                            f"Failed to fetch cgi_basic.js: {response.status}"
                        )
                    # Decode leniently: a single non-UTF-8 byte (e.g. in a client
                    # device name) must not discard the whole payload.
                    basic_content = (await response.read()).decode(
                        "utf-8", errors="replace"
                    )

                # Get cgi_owl.js (optional — not all routers expose this endpoint)
                owl_content = None
                owl_error: str | None = None
                try:
                    async with session.get(
                        f"{self.router_url}/cgi/cgi_owl.js",
                        headers=headers,
                        timeout=aiohttp.ClientTimeout(total=30),
                    ) as response:
                        if response.status == 200:
                            # Lenient decode: see cgi_basic.js above.
                            owl_content = (await response.read()).decode(
                                "utf-8", errors="replace"
                            )
                        elif response.status == 404:
                            # The router does not expose this endpoint.
                            _LOGGER.debug("cgi_owl.js not available (status 404)")
                        else:
                            owl_error = f"HTTP {response.status}"
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                    owl_error = f"{type(e).__name__}: {e}"

                data = await self._parse_data(basic_content, owl_content)

                if not data:
                    # A 200 with nothing we recognise (for example a login
                    # page after the session was rejected, or a firmware that
                    # changed the page format) is not a successful update:
                    # fail it so the sensors go unavailable.
                    raise VerizonRouterError(
                        "The router returned no recognisable data "
                        f"(cgi_basic.js was {len(basic_content)} bytes)"
                    )

                if owl_error is not None:
                    # cgi_owl.js is the fallback source for the device list and
                    # Wi-Fi station data. If cgi_basic.js did not carry them,
                    # report the update as failed so the sensors become
                    # unavailable instead of silently reading "unknown".
                    missing = [
                        key
                        for key in ("known_devices", "station_info")
                        if key not in data
                    ]
                    if missing:
                        raise VerizonRouterError(
                            f"cgi_owl.js fetch failed ({owl_error}) and "
                            f"{', '.join(missing)} not present in cgi_basic.js"
                        )
                    if not self._owl_failing:
                        _LOGGER.warning(
                            "Could not fetch cgi_owl.js (%s); using the data "
                            "from cgi_basic.js",
                            owl_error,
                        )
                    else:
                        _LOGGER.debug("cgi_owl.js still failing: %s", owl_error)
                    self._owl_failing = True
                elif self._owl_failing:
                    _LOGGER.info("cgi_owl.js is available again")
                    self._owl_failing = False

                return data
        finally:
            # Ensure connector is properly closed
            if not connector.closed:
                await connector.close()

    async def fetch_device_data(self) -> dict[str, Any]:
        """Fetch only the device and station lists, for frequent polling.

        Stays logged in between calls, so a short interval doesn't log in and
        out of the router every time. Call close_device_session when done.
        """
        if self._device_session is None:
            self._device_session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(ssl=self._ssl_context),
                cookie_jar=aiohttp.CookieJar(unsafe=True),
                timeout=aiohttp.ClientTimeout(total=30),
            )
        session = self._device_session
        try:
            status = await self._get_login_status(session)
            if str(status.get("islogin")) != "1":
                _LOGGER.debug("Logging in for the device list")
                await self._login(session, status["loginToken"])

            # Not every router has the lists on the same page
            for page in ("cgi_owl.js", "cgi_basic.js"):
                async with session.get(
                    f"{self.router_url}/cgi/{page}",
                    headers={"Referer": f"{self.router_url}/"},
                ) as response:
                    if response.status == 404:
                        continue
                    if response.status != 200:
                        raise VerizonConnectionError(
                            f"Failed to fetch {page}: {response.status}"
                        )
                    content = (await response.read()).decode("utf-8", errors="replace")
                data = await asyncio.get_running_loop().run_in_executor(
                    None, self._parse_device_data, content
                )
                if "known_devices" in data:
                    return data
            raise VerizonRouterError("The router returned no device list")
        except BaseException:
            # Start the next poll with a new login
            await self.close_device_session()
            raise

    def _parse_device_data(self, content: str) -> dict[str, Any]:
        """Parse the variables that parse_network_devices reads."""
        names = {
            "known_devices": "known_device_list",
            "station_info": "dump_toplogy_station_info",
            "topology": "dump_toplogy_map_info",
        }
        values = {
            key: self._parse_js_value(content, name) for key, name in names.items()
        }
        return {key: value for key, value in values.items() if value}

    async def close_device_session(self) -> None:
        """Log out of the session that fetch_device_data keeps. Never raises."""
        session, self._device_session = self._device_session, None
        if session is not None:
            try:
                await self._logout(session)
            finally:
                await session.close()

    async def _parse_data(
        self, basic_content: str, owl_content: str | None
    ) -> dict[str, Any]:
        """Parse router data into structured format."""
        data = {}

        # Parse topology
        topology = self._parse_js_value(basic_content, "dump_toplogy_map_info")
        # Keep the topology only if it lists at least one node: the sensor
        # platform treats the first node as the router.
        if isinstance(topology, dict) and topology.get("nodes"):
            data["topology"] = topology

        # Parse known devices
        known_devices = self._parse_js_value(basic_content, "known_device_list")
        if not known_devices and owl_content:
            known_devices = self._parse_js_value(owl_content, "known_device_list")
        if known_devices:
            data["known_devices"] = known_devices

        # Parse station info
        station_info = self._parse_js_value(basic_content, "dump_toplogy_station_info")
        if not station_info and owl_content:
            station_info = self._parse_js_value(
                owl_content, "dump_toplogy_station_info"
            )
        if station_info:
            data["station_info"] = station_info

        # Parse router name
        router_name = self._parse_js_value(basic_content, "router_name")
        if router_name:
            data["router_name"] = router_name

        # Parse hardware model
        hardware_model = self._parse_js_value(basic_content, "hardware_model")
        if hardware_model:
            data["hardware_model"] = hardware_model

        return data