import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def example_path() -> Path:
    path = Path(__file__).resolve().parent.parent / "examples"
    os.chdir(path)
    return path


def test_example_generate_sawtooth(example_path: Path) -> None:
    subprocess.run(
        [sys.executable, (example_path / "generate_sawtooth.py").as_posix()],
        shell=False,
        check=True,
    )


examples = [
    # could be automatic discovery, but this allows ordered exec
    "convert_ivonne.py",
    "extract_logs.py",
    # "generate_sawtooth.py", is run above as it creates data
    "plot_traces.py",
    "repair_recordings.py",
]


@pytest.mark.parametrize("file", examples)
@pytest.mark.dependency(depends=["test_example_generate_sawtooth"])
def test_example_scripts(example_path: Path, file: str) -> None:
    subprocess.run([sys.executable, (example_path / file).as_posix()], shell=False, check=True)
