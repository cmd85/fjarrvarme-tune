"""Gemensamma testinställningar."""

from __future__ import annotations

import pytest

try:  # Home Assistant-testerna körs bara om pytest-homeassistant-custom-component finns
    import pytest_homeassistant_custom_component  # noqa: F401

    HAS_HA = True
except ImportError:
    HAS_HA = False

collect_ignore_glob = [] if HAS_HA else ["test_integration.py"]

if HAS_HA:

    @pytest.fixture(autouse=True)
    def auto_enable_custom_integrations(enable_custom_integrations):
        yield
