import subprocess
import sys
from collections.abc import Iterable
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from shepherd_core.config import CoreConfig
from shepherd_core.config import core_config
from shepherd_core.writer import Writer


@pytest.fixture(autouse=True)  # ruff: ignore[pytest-fixture-autouse] -> must apply to all tests
def _fresh_core_config() -> Iterator[None]:
    """Start every test with the default config and undo its changes afterwards.

    core_config is a module-level singleton, so a test (or TestbedClient) that sets
    e.g. testbed_name would otherwise leak into every later test of the same worker.
    """
    default = CoreConfig()
    for name in CoreConfig.model_fields:
        setattr(core_config, name, getattr(default, name))
    yield
    for name in CoreConfig.model_fields:
        setattr(core_config, name, getattr(default, name))


def generate_h5_file(file_path: Path, file_name: str = "harvest_example.h5") -> Path:
    store_path = file_path / file_name

    with Writer(store_path) as file:
        file.store_hostname("artificial")

        duration_s = 2
        repetitions = 5
        timestamp_vector = np.arange(0.0, duration_s, file.sample_interval_ns / 1e9)

        # values in SI units
        voltages = np.linspace(3.60, 1.90, int(file.samplerate_sps * duration_s))
        currents = np.linspace(100e-6, 2000e-6, int(file.samplerate_sps * duration_s))

        for idx in range(repetitions):
            timestamps = idx * duration_s + timestamp_vector
            file.append_iv_data_si(timestamps, voltages, currents)

    return store_path


@pytest.fixture
def data_h5(tmp_path: Path) -> Path:
    return generate_h5_file(tmp_path)


def pytest_collection_modifyitems(
    config: pytest.Config,
    items: Iterable[pytest.Item],
) -> None:
    # ELF
    try:
        from pwnlib.elf import ELF  # ruff: ignore[import-outside-top-level]
    except ImportError:
        ELF = None
    skip_elf = pytest.mark.skip(
        reason="ELF-support not found -> shepherd_core[elf] missing or OS is Windows?"
    )

    # OBJCOPY
    try:
        subprocess.run(["objcopy", "--version"], check=True, shell=False)
        OBJCOPY = True
    except FileNotFoundError:
        OBJCOPY = None
    if sys.platform.startswith("win"):
        # TODO: temporary fix GH workflows,
        #       their win-latest comes with a not-compatible objcopy
        OBJCOPY = None
    skip_converter = pytest.mark.skip(
        reason="Objcopy not found -> are binutils or build-essential installed?"
    )

    for item in items:
        if "elf" in item.keywords and ELF is None:
            item.add_marker(skip_elf)
        if "converter" in item.keywords and OBJCOPY is None:
            item.add_marker(skip_converter)
