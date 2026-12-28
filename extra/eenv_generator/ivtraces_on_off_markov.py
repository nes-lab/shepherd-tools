"""Generator for on-off-pattern with random on-duration and duty cycle."""

from collections.abc import Callable
from itertools import product
from multiprocessing import Pool
from pathlib import Path
from typing import Any

import numpy as np
import ryaml
from commons import EEnvGenerator
from commons import common_seed
from commons import process_mp
from commons import root_storage_default
from pydantic import BaseModel
from shepherd_core.data_models.base.wrapper import Wrapper
from shepherd_core.data_models.content import EnergyEnvironment
from shepherd_core.data_models.content import EnergyProfile
from shepherd_core.data_models.content.enum_datatypes import EnergyDType
from shepherd_core.logger import log
from tqdm.auto import tqdm
from typing_extensions import deprecated


class Params(BaseModel):
    """Config model with default parameters."""

    root_path: Path = root_storage_default
    dir_name: str = "synthetic_on_off_markov"
    duration: int = 4 * 60 * 60
    chunk_size: int = 10_000_000
    # custom config below
    voltages: set[float] = {2.0}
    currents: set[float] = {10e-3}
    on_durations: set[float] = {100e-6, 500e-6, 1e-3, 5e-3}
    duty_cycles: set[float] = {0.01, 0.02, 0.05, 0.1, 0.2}
    node_count: int = 40
    # 20 combinations, 20 nodes, 1h => 20*20*1 = ~400 GB
    metadata: dict[str, Any] = {
        "seed": common_seed,
    }


params_default = Params()
path_file: Path = Path(__file__)


class RndIndepPatternGenerator(EEnvGenerator):
    """Generates a random on-off pattern with fixed on-voltage/-current.

    Each node's state is independently generated such that the average
    duty cycle and on duration match the given values using a markov process.
    """

    def __init__(  # ruff: ignore[too-many-positional-parameters]
        self,
        node_count: int,
        seed: int | list[int] | None,
        avg_duty_cycle: float,
        avg_on_duration: float,
        on_voltage: float,
        on_current: float,
    ) -> None:
        super().__init__(datatype=EnergyDType.ivtrace, node_count=node_count, seed=seed)

        avg_on_steps = avg_on_duration / self.STEP_WIDTH
        p2 = 1.0 - (1.0 / avg_on_steps)
        p1 = avg_duty_cycle * (1 - p2) / (1 - avg_duty_cycle)
        if p1 > p2:
            raise ValueError("On-duration is too short for the requested duty cycle")
        self.transition_probs = np.array([p1, p2])

        # Start at off
        self.states = np.zeros(node_count)
        self.on_voltage = on_voltage
        self.on_current = on_current

    @deprecated("Slower due to iterating over samples (instead of vectorizing)")
    def generate_random_pattern_v1(self, count: int) -> np.ndarray:
        samples = np.zeros((count, self.node_count))
        # Pre-Generate random matrix (steps x nodes)
        random = self.rnd_gen.random((count, self.node_count))

        # Start from last states (from last chunk)
        last_states = self.states

        for i in range(count):
            # Get probability vector
            probabilities = self.transition_probs[last_states.astype(int)]
            # Generate updated states
            samples[i] = random[i] < probabilities
            # Save state for next transition
            last_states = samples[i]

        # Save last states for next chunk
        self.states = last_states

        return samples

    def generate_random_pattern(self, count: int) -> np.ndarray:
        # Pre-Generate random matrix (steps x nodes)
        random = self.rnd_gen.random((count, self.node_count))
        samples = np.empty((count, self.node_count))

        # The next state is on if random < p[last_state]. With p_off_on <= p_on_on this means:
        #   random < p_off_on   -> always on
        #   random >= p_on_on   -> always off
        #   in between          -> keep last state
        # So only the deciding steps are needed, the gaps are filled with the previous state.
        p_off_on, p_on_on = self.transition_probs
        for node in range(self.node_count):
            rnd = random[:, node]
            deciding = np.flatnonzero((rnd < p_off_on) | (rnd >= p_on_on))
            # Start from last state (from last chunk)
            states = np.concatenate(([self.states[node]], rnd[deciding] < p_off_on))
            lengths = np.diff(deciding, prepend=0, append=count)
            samples[:, node] = np.repeat(states, lengths)

        # Save last states for next chunk
        self.states = samples[-1].copy()

        return samples

    def generate_iv_pairs(self, count: int) -> list[tuple[np.ndarray, np.ndarray]]:
        pattern = self.generate_random_pattern(count)
        return [
            (self.on_voltage * pattern[::, i], self.on_current * pattern[::, i])
            for i in range(self.node_count)
        ]


def get_worker_configs(
    params: Params = params_default,
) -> list[tuple[Callable, dict[str, Any]]]:
    """Generate worker-configurations for independent onoff-pattern.

    The config is a list of tuples. Each containing a
    callable function and a dict with its arguments.
    """
    cfgs: list[tuple[Callable, dict[str, Any]]] = []

    combinations = product(
        params.voltages, params.currents, params.duty_cycles, params.on_durations
    )
    for voltage, current, duty_cycle, on_duration in combinations:
        # Ensure output folder exists
        name_ds = (
            f"avg_{round(duty_cycle * 100.0)}%_{round(on_duration * 1e6)}us_"
            f"{round(voltage * 1000.0)}mV_{round(current * 1000.0)}mA"
        )
        folder_path = params.root_path / params.dir_name / name_ds

        if folder_path.exists():
            log.warning("Folder '%s' exists. New node files will be added.", folder_path)
        folder_path.mkdir(parents=True, exist_ok=True)
        # Note: Nodes are generated independently to allow adding
        #       nodes without re-generating existing ones
        for node_idx in range(params.node_count):
            node_path = folder_path / f"node{node_idx:03d}.h5"
            generator = RndIndepPatternGenerator(
                node_count=1,
                seed=[common_seed, node_idx],
                avg_duty_cycle=duty_cycle,
                avg_on_duration=on_duration,
                on_voltage=voltage,
                on_current=current,
            )
            args: dict[str, Any] = {
                "file_paths": [node_path],
                "duration": params.duration,
                "chunk_size": params.chunk_size,
            }
            cfgs.append((generator.generate_h5_files, args))
    return cfgs


def create_meta_data(params: Params = params_default) -> None:
    """Generate a YAML containing the metadata for the dataset.

    Combines data from hdf5-files itself and manually added descriptive data.
    """
    wraps = []

    folder_path = params.root_path / params.dir_name
    combinations = product(
        params.voltages, params.currents, params.duty_cycles, params.on_durations
    )
    BarEnvs = tqdm(list(combinations), desc="environment", unit="env", position=2, mininterval=1)
    with Pool() as pool, BarEnvs as bar_envs:
        for voltage, current, duty_cycle, on_duration in bar_envs:
            name_ds = (
                f"avg_{round(duty_cycle * 100.0)}%_{round(on_duration * 1e6)}us_"
                f"{round(voltage * 1000.0)}mV_{round(current * 1000.0)}mA"
            )
            bar_envs.set_postfix_str(name_ds)

            file_paths = [
                folder_path / name_ds / f"node{node_idx:03d}.h5"
                for node_idx in range(params.node_count)
            ]
            # only the expensive analysis runs in the pool; imap() yields results in the
            # order of file_paths (regardless of finish order) and as soon as each is ready
            eprofiles: list[EnergyProfile] = []
            BarEProfiles = tqdm(
                pool.imap(EnergyProfile.derive_from_file, file_paths),
                total=len(file_paths),
                desc="nodes",
                unit="n",
                position=1,
                leave=False,
                mininterval=1,
            )
            with BarEProfiles as bar_eprofiles:
                for file_path, eprofile in zip(file_paths, bar_eprofiles, strict=True):
                    data_update = {
                        # pretend data is available on server already (will be copied)
                        "data_path": Path("/var/shepherd/content/eenv/nes_lab/")
                        / file_path.relative_to(params.root_path),
                        "data_2_copy": False,
                    }
                    eprofiles.append(eprofile.model_copy(deep=True, update=data_update))

            params.metadata["on_voltage_V"] = voltage
            params.metadata["on_current_A"] = current
            params.metadata["duty_cycle"] = duty_cycle
            params.metadata["on_duration_s"] = on_duration

            eenv = EnergyEnvironment(
                name=f"{params.dir_name}_{name_ds}",
                description=(
                    "Random on-off pattern with fixed on-voltage & -current "
                    f"({voltage:.3f} V, {current:.3f} A). "
                    "Each node's state is independently generated using a markov process such that "
                    "the average duty cycle and on-duration matches the given values "
                    f"({duty_cycle * 100:.1f} % duty with {on_duration * 1000:.1f} ms on-duration)."
                ),
                comment=f"created with {path_file.relative_to(path_file.parents[2])}",
                energy_profiles=eprofiles,
                owner="Ingmar",
                group="NES_Lab",
                visible2group=True,
                visible2all=True,
                metadata=params.metadata,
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
