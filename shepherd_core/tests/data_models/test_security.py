import os
import pickle
import sys
from datetime import UTC
from datetime import datetime
from pathlib import Path
from pathlib import PurePosixPath
from unittest.mock import MagicMock

import pytest
import shepherd_core.data_models as sdm
from shepherd_core.config import core_config
from shepherd_core.data_models.base import pickle_restricted
from shepherd_core.data_models.base.shepherd import path_to_str
from shepherd_core.data_models.content.enum_datatypes import FirmwareDType
from shepherd_core.data_models.task import TestbedTasks
from shepherd_core.data_models.task import prepare_task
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


# ###################################################################### pickle


class _Exploit:
    def __reduce__(self) -> tuple:
        return os.system, ("echo pwned",)


def test_restricted_pickle_refuses_code(tmp_path: Path) -> None:
    payload = pickle.dumps({"datatype": "HarvestTask", "parameters": _Exploit()})
    with pytest.raises(pickle.UnpicklingError):
        pickle_restricted.loads(payload)
    file = tmp_path / "evil.pickle"
    file.write_bytes(payload)
    with pytest.raises(pickle.UnpicklingError):
        prepare_task(file)
    with pytest.raises(pickle.UnpicklingError):
        HarvestTask.from_file(file)


def test_restricted_pickle_loads_plain_data() -> None:
    data = {
        "a": [1, 2.5, "x", None, (True, b"b")],
        "time": datetime.now(tz=UTC),
        "path": PurePosixPath("/var/shepherd/x"),
        "set": {1, 2},
    }
    assert pickle_restricted.loads(pickle.dumps(data)) == data


def test_pickled_model_is_path_free(tmp_path: Path) -> None:
    task = HarvestTask(output_path=Path("/var/shepherd/rec.h5"))
    file = task.to_file(tmp_path / "task", use_pickle=True)
    assert b"pathlib" not in file.read_bytes()
    assert HarvestTask.from_file(file).output_path.as_posix() == "/var/shepherd/rec.h5"
    # nested containers get converted too
    assert path_to_str({"a": [Path("/x"), {"b": (Path("/y"),)}]}) == {"a": ["/x", {"b": ("/y",)}]}


# ###################################################################### fixtures


def test_fixture_name_match_keeps_own_identity() -> None:
    fixture = sdm.EnergyEnvironment(name="SolarSunny")
    custom = sdm.EnergyEnvironment(
        name="SolarSunny", energy_profiles=fixture.energy_profiles, comment="my own"
    )
    assert custom.id != fixture.id
    assert custom.owner is None
    assert not custom.visible2all
    # pure references still resolve to the complete fixture
    assert sdm.EnergyEnvironment(id=fixture.id).owner == fixture.owner


# ###################################################################### fw_tools


def test_fw_tools_leaves_no_fake_modules() -> None:
    from shepherd_core import fw_tools  # ruff: ignore[import-outside-top-level]

    _ = fw_tools.is_hex
    for name in ("socks", "serial", "capstone", "paramiko", "unicorn", "cffi"):
        assert not isinstance(sys.modules.get(name), MagicMock)
