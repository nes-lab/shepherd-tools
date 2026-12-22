import sys
from unittest.mock import MagicMock

import pytest


@pytest.mark.skip(reason="Not yet published")
def test_fw_tools_leaves_no_fake_modules() -> None:
    from shepherd_core import fw_tools  # ruff: ignore[import-outside-top-level]

    _ = fw_tools.is_hex
    for name in ("socks", "serial", "capstone", "paramiko", "unicorn", "cffi"):
        assert not isinstance(sys.modules.get(name), MagicMock)
