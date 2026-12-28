"""Generator for stepped voltage-ramps with constant current."""

import math
from collections.abc import Callable
from functools import partial
from itertools import product
from multiprocessing import Pool
from pathlib import Path
from typing import Any

import numpy as np
import ryaml
from commons import EEnvGenerator
from commons import process_mp
from commons import root_storage_default
from pydantic import BaseModel
from shepherd_core.data_models.base.wrapper import Wrapper
from shepherd_core.data_models.content import EnergyEnvironment
from shepherd_core.data_models.content import EnergyProfile
from shepherd_core.data_models.content.enum_datatypes import EnergyDType
from tqdm.auto import tqdm


class Params(BaseModel):
    """Config model with default parameters."""

    root_path: Path = root_storage_default
    dir_name: str = "synthetic_ramps"
    duration: int = 1 * 60 * 60
    # ⤷ minimum, gets extended to only contain complete ramp-cycles
    chunk_size: int = 10_000_000
    # custom config below
    directions: list[str] = ["down", "up", "alt"]
    # ⤷ alt(ernating) begins with down-ramp
    currents: list[float] = [10e-3]
    voltage_ranges: list[tuple[float, float]] = [(3.0, 2.0), (3.3, 0.0)]
    # ⤷ V_max, V_min
    steps: list[tuple[float, float]] = [
        # V_step, t_step -> duration of single ramp for 3-2V, 3.3-0V
        (0.05, 10.0),  # 200 s, 660 s
        (0.05, 3.0),  # 60 s, 198 s
        (0.05, 1.0),  # 20 s, 66 s
        (0.01, 1.0),  # 100 s, 330 s
        (0.01, 0.3),  # 30 s, 99 s
        (0.01, 0.1),  # 10 s, 33 s
        (0.001, 0.10),  # 100 s, 330 s
        (0.001, 0.03),  # 30 s, 99 s
        (0.001, 0.01),  # 10 s, 33 s
    ]
    # 54 combinations, 1 node each


params_default = Params()
path_file: Path = Path(__file__)


class RampGenerator(EEnvGenerator):
    """Generates repeating voltage-ramps (staircase) with constant current.

    Each voltage-level is held for t_step. The end-voltage of a ramp is the
    first level of the next ramp when alternating. It is therefore not part
    of the ramp itself, i.e. 3 to 2 V with 50 mV steps has 20 levels and a
    pure down-ramp ends with 2.05 V before jumping back to 3 V.

    There is only one file needed per use-case since the eenv is
    identical for all nodes.
    Also, no seed is required since no randomness is used.
    """

    def __init__(  # ruff: ignore[too-many-positional-parameters]
        self,
        direction: str,
        voltage_max: float,
        voltage_min: float,
        voltage_step: float,
        time_step: float,
        current: float,
    ) -> None:
        super().__init__(datatype=EnergyDType.ivtrace, node_count=1, seed=None)

        level_count = round((voltage_max - voltage_min) / voltage_step)
        if level_count < 1 or not math.isclose(
            level_count * voltage_step, voltage_max - voltage_min
        ):
            raise ValueError("Voltage-range is not a multiple of voltage_step")
        self.samples_per_level = round(time_step / self.STEP_WIDTH)
        if self.samples_per_level < 1 or not math.isclose(
            self.samples_per_level, time_step / self.STEP_WIDTH
        ):
            raise ValueError("time_step is not a multiple of STEP_WIDTH")

        ramp_down = voltage_max - voltage_step * np.arange(level_count)
        ramp_up = voltage_min + voltage_step * np.arange(level_count)
        ramps = {
            "down": ramp_down,
            "up": ramp_up,
            "alt": np.concatenate([ramp_down, ramp_up]),
        }
        if direction not in ramps:
            msg = f"Direction must be one of {list(ramps)}"
            raise ValueError(msg)
        self.levels = ramps[direction]
        self.current = current
        self.ramp_duration = level_count * self.samples_per_level * self.STEP_WIDTH
        self.cycle_samples = len(self.levels) * self.samples_per_level
        # position in cycle, continues between chunks
        self.position = 0

    def get_full_duration(self, duration: float) -> float:
        """Extend duration to only contain complete cycles, so files can be looped."""
        cycle_duration = self.cycle_samples * self.STEP_WIDTH
        return round(math.ceil(round(duration / cycle_duration, 6)) * cycle_duration, 6)

    def generate_iv_pairs(self, count: int) -> list[tuple[np.ndarray, np.ndarray]]:
        positions = (self.position + np.arange(count)) % self.cycle_samples
        self.position = (self.position + count) % self.cycle_samples
        voltages = self.levels[positions // self.samples_per_level]
        currents = np.repeat(self.current, count)
        return self.node_count * [(voltages, currents)]


def get_variants(params: Params) -> list[tuple[str, RampGenerator, dict[str, Any]]]:
    """Provide name, generator and metadata for each combination."""
    variants: list[tuple[str, RampGenerator, dict[str, Any]]] = []
    combinations = product(params.directions, params.voltage_ranges, params.steps, params.currents)
    for direction, (v_max, v_min), (v_step, t_step), current in combinations:
        generator = RampGenerator(
            direction=direction,
            voltage_max=v_max,
            voltage_min=v_min,
            voltage_step=v_step,
            time_step=t_step,
            current=current,
        )
        ramp_duration = round(generator.ramp_duration, 6)
        # Note: name of eenv is limited to 50 chars, t_step results from the other values
        name = (
            f"{direction}_{round(v_max * 1000.0)}mV_{round(v_min * 1000.0)}mV_"
            f"{round(v_step * 1000.0)}mV_{round(t_step * 1000)}ms_{round(current * 1000.0)}mA"
        )
        metadata = {
            "direction": direction,
            "voltage_max_V": v_max,
            "voltage_min_V": v_min,
            "voltage_step_V": v_step,
            "time_step_s": t_step,
            "ramp_duration_s": ramp_duration,
            "current_A": current,
        }
        variants.append((name, generator, metadata))
    return variants


def get_worker_configs(
    params: Params = params_default,
) -> list[tuple[Callable, dict[str, Any]]]:
    """Generate worker-configurations for voltage-ramps.

    The config is a list of tuples. Each containing a
    callable function and a dict with its arguments.
    """
    folder_path = params.root_path / params.dir_name
    folder_path.mkdir(parents=True, exist_ok=True)
    cfgs: list[tuple[Callable, dict[str, Any]]] = []
    for name, generator, _ in get_variants(params):
        args: dict[str, Any] = {
            "file_paths": [folder_path / f"{name}.h5"],
            "duration": generator.get_full_duration(params.duration),
            "chunk_size": params.chunk_size,
        }
        cfgs.append((generator.generate_h5_files, args))
    return cfgs


def create_meta_data(params: Params = params_default) -> None:
    """Generate a YAML containing the metadata for the dataset.

    Combines data from hdf5-files itself and manually added descriptive data.
    Only the expensive file-analysis runs in the process-pool.
    """
    folder_path = params.root_path / params.dir_name
    descriptions = {
        "down": "Repeating down-ramps",
        "up": "Repeating up-ramps",
        "alt": "Alternating down- and up-ramps (down first)",
    }
    variants = get_variants(params)
    file_paths = [folder_path / f"{name_ds}.h5" for name_ds, _, _ in variants]
    with Pool() as pool:
        # imap() yields results in the order of file_paths
        bar_eprofiles = tqdm(
            pool.imap(partial(EnergyProfile.derive_from_file, repetition_ok=True), file_paths),
            total=len(file_paths),
            desc="environment",
            unit="n",
            mininterval=1,
        )
        eprofiles: list[EnergyProfile] = list(bar_eprofiles)

    wraps = []
    for (name_ds, _, metadata), file_path, eprofile in zip(
        variants, file_paths, eprofiles, strict=True
    ):
        data_update = {
            # pretend data is available on server already (will be copied)
            "data_path": Path("/var/shepherd/content/eenv/nes_lab/")
            / file_path.relative_to(params.root_path),
            "data_2_copy": False,
        }
        epro = eprofile.model_copy(deep=True, update=data_update)

        eenv = EnergyEnvironment(
            name=f"{params.dir_name}_{name_ds}",
            description=(
                f"{descriptions[metadata['direction']]} between "
                f"{metadata['voltage_max_V']:.3f} V and {metadata['voltage_min_V']:.3f} V "
                f"with constant current of {metadata['current_A']:.3f} A. "
                f"A single ramp takes {metadata['ramp_duration_s']:g} s "
                f"({metadata['voltage_step_V'] * 1000:g} mV steps, "
                f"each held for {metadata['time_step_s'] * 1000:g} ms)."
            ),
            comment=f"created with {path_file.relative_to(path_file.parents[2])}",
            energy_profiles=[epro],
            owner="Ingmar",
            group="NES_Lab",
            visible2group=True,
            visible2all=True,
            metadata=metadata,
        )
        eenv_wrap = Wrapper(
            datatype=EnergyEnvironment.__name__,
            parameters=eenv.model_dump(exclude_none=True, mode="json"),
        ).model_dump(mode="json", exclude_unset=True, exclude_defaults=True)
        wraps.append(eenv_wrap)

    with (params.root_path / f"_metadata_eenvs_{params.dir_name}.yaml").open(
        "w", encoding="utf-8"
    ) as fp:
        ryaml.dump(fp, wraps)


if __name__ == "__main__":
    process_mp(get_worker_configs())
    create_meta_data()
