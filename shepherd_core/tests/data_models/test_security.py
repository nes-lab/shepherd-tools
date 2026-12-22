import sys
from pathlib import Path
from pathlib import PurePosixPath
from unittest.mock import MagicMock

import pytest
import shepherd_core.data_models as sdm
from shepherd_core.config import core_config
from shepherd_core.data_models.content.enum_datatypes import FirmwareDType
from shepherd_core.data_models.task import TestbedTasks
from shepherd_core.data_models.task.emulation import EmulationTask
from shepherd_core.data_models.task.firmware_mod import FirmwareModTask
from shepherd_core.data_models.task.harvest import HarvestTask
from shepherd_core.data_models.task.helper_paths import path_is_contained
from shepherd_core.data_models.task.programming import ProgrammingTask
from shepherd_core.data_models.testbed import Testbed

ALLOWED = {PurePosixPath("/var/shepherd/"), PurePosixPath("/tmp/")}

# ###################################################################### path allowlist


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/var/shepherd/recordings/rec.h5", True),
        ("/var/shepherd/./a//b.h5", True),
        ("\\var\\shepherd\\rec.h5", True),
        ("/tmp", True),
        ("/var/shepherd/../../etc/cron.d/x", False),
        ("/var/shepherd/a/..", False),
        ("/var/shepherdX/rec.h5", False),
        ("var/shepherd/rec.h5", False),
        ("/etc/passwd", False),
    ],
)
def test_path_is_contained(path: str, *, expected: bool) -> None:
    assert path_is_contained(Path(path), ALLOWED) is expected


def test_firmware_mod_checks_both_paths() -> None:
    task = FirmwareModTask(
        data=Path("/var/shepherd/content/fw.elf"),
        data_type=FirmwareDType.path_elf,
        firmware_file=Path("/etc/evil.hex"),
    )
    assert not task.is_contained(ALLOWED)
    task = FirmwareModTask(
        data=Path("/etc/evil.elf"),
        data_type=FirmwareDType.path_elf,
        firmware_file=Path("/var/shepherd/fw.hex"),
    )
    assert not task.is_contained(ALLOWED)


def test_tasks_reject_traversal() -> None:
    evil = Path("/var/shepherd/../../etc/cron.d/x.h5")
    assert not HarvestTask(output_path=evil).is_contained(ALLOWED)
    assert not EmulationTask(input_path=evil).is_contained(ALLOWED)
    assert not EmulationTask(input_path="/var/shepherd/in.h5", output_path=evil).is_contained(
        ALLOWED
    )
    # firmware-validation would refuse the (non-existing) file -> skip it here
    assert not ProgrammingTask.model_construct(firmware_file=evil).is_contained(ALLOWED)


def test_testbed_tasks_use_current_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    core_config.testbed_name = "unit_testing_testbed"
    tgt_cfg = sdm.TargetConfig(
        target_IDs=[42],
        energy_env=sdm.EnergyEnvironment(name="synthetic_static_3000mV_50mA"),
        firmware1=sdm.Firmware(name="nrf52_demo_rf"),
    )
    xp = sdm.Experiment(name="test-experiment", duration=30, target_configs=[tgt_cfg])
    tb_tasks = TestbedTasks.from_xp(xp, Testbed(name=core_config.testbed_name))
    assert tb_tasks.is_contained()
    # default must be read at call time, not frozen at import
    monkeypatch.setattr(core_config, "PATHS_ALLOWED", {PurePosixPath("/nowhere/")})
    assert not tb_tasks.is_contained()


# ###################################################################### fw_tools


def test_fw_tools_leaves_no_fake_modules() -> None:
    from shepherd_core import fw_tools  # ruff: ignore[import-outside-top-level]

    _ = fw_tools.is_hex
    for name in ("socks", "serial", "capstone", "paramiko", "unicorn", "cffi"):
        assert not isinstance(sys.modules.get(name), MagicMock)
