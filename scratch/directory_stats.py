from pathlib import Path

import h5py

from shepherd_core import Reader

# path: Path = Path(r"G:\# neslab-nova-data")
# path: Path = Path(r"G:\# neslab-nova-data\synth_v6")
path: Path = Path(r"G:\# neslab-eh-data")
is_shepherd = False

for path_dir in path.iterdir():
    size_all: float = 0
    runtime_all: float = 0

    for file in path_dir.rglob("*.h5"):
        if is_shepherd:
            with Reader(file, verbose=False) as reader:
                runtime_all += reader.runtime_s
                size_all += file.stat().st_size
        else:
            with h5py.File(file, "r") as input_h5:
                if "data" not in input_h5:
                    continue
                if "time" not in input_h5["data"]:
                    continue
                times = input_h5["data"]["time"]
                runtime_all += len(times) / 100_000
                size_all += file.stat().st_size
        if runtime_all <= 0:
            continue
    print(
        f"{path_dir.name}: "
        f"\t{size_all / 1024**3:.1f} GiB "
        f"\t{runtime_all / 60**2:.1f} h, "
        f"\t{size_all / (1024 * runtime_all):.1f} kiB/s"
    )
