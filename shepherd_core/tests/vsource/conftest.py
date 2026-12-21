from pathlib import Path

import pytest

from shepherd_data import ivonne
from shepherd_data import mppt

# Files get generated once per session (and per xdist-worker) into a private tmp-dir,
# so parallel workers never share or delete each other's files.


@pytest.fixture(scope="session")
def file_ivonne() -> Path:
    path = Path(__file__).resolve().parents[3] / "shepherd_data/examples/jogging_10m.iv"
    if not path.exists():
        raise FileNotFoundError(path)
    return path


@pytest.fixture(scope="session")
def path_eenv(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("eenv")


@pytest.fixture(scope="session")
def file_isc_voc(file_ivonne: Path, path_eenv: Path) -> Path:
    path = path_eenv / "jogging_10m_isc_voc.h5"
    with ivonne.Reader(file_ivonne) as db:
        db.upsample_2_isc_voc(path, duration_s=1)
    return path


@pytest.fixture(scope="session")
def file_ivcurve(file_ivonne: Path, path_eenv: Path) -> Path:
    path = path_eenv / "jogging_10m_ivcurve.h5"
    with ivonne.Reader(file_ivonne) as db:
        db.convert_2_ivsurface(path, duration_s=1)
    return path


@pytest.fixture(scope="session")
def file_ivsample(file_ivonne: Path, path_eenv: Path) -> Path:
    path = path_eenv / "jogging_10m_ivsample.h5"
    with ivonne.Reader(file_ivonne) as db:
        tr_opt = mppt.OptimalTracker()
        db.convert_2_ivtrace(path, tracker=tr_opt, duration_s=1)
    return path
