"""Shared fixtures for the Verizon FiOS integration tests."""

from __future__ import annotations

import pytest

from .fake_router import FakeRouter

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load custom_components/verizon_fios."""
    yield


@pytest.fixture(autouse=True)
def _allow_local_sockets(socket_enabled):
    """The fake router listens on 127.0.0.1."""
    yield


@pytest.fixture
async def fake_router():
    """Start a fake router and stop it after the test."""
    router = FakeRouter()
    await router.start()
    yield router
    await router.stop()
