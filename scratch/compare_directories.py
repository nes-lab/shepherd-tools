"""Compare the shepherd-files of two directories.

Files are paired by their sub-path. For each pair the raw content of
ds_voltage and ds_current has to be identical. Files that exist in only
one of the directories are reported as missing.

Usage: python compare_directories.py DIR_A DIR_B

Exit-code: 0 = identical, 1 = differences found, 2 = wrong usage
"""

import sys
from multiprocessing import Pool
from pathlib import Path

import h5py
import numpy as np
from shepherd_core.logger import log
from tqdm import tqdm

from shepherd_core import Reader

path_dir_a = Path(r"G:\# neslab-nova-data\nes_lab_2026_12_28")
path_dir_b = Path(r"G:\# neslab-nova-data\nes_lab_2026_12_06")

SUFFIXES = {".h5", ".hdf5"}
SAMPLES_PER_READ = 10_000_000  # 40 MB per dataset (u32)


def find_files(path_dir: Path) -> set[Path]:
    """Collect sub-paths of all shepherd-files."""
    return {
        path.relative_to(path_dir)
        for path in path_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in SUFFIXES
    }


def compare_datasets(name: str, ds_a: h5py.Dataset, ds_b: h5py.Dataset) -> list[str]:
    """Describe how the raw content differs, empty list if identical."""
    if ds_a.shape != ds_b.shape:
        return [f"{name}: length differs, {len(ds_a)} vs {len(ds_b)} samples"]
    count = 0
    first = None
    for start in range(0, len(ds_a), SAMPLES_PER_READ):
        stop = start + SAMPLES_PER_READ
        mismatch = ds_a[start:stop] != ds_b[start:stop]
        count_new = int(np.count_nonzero(mismatch))
        if count_new and first is None:
            first = start + int(np.argmax(mismatch))
        count += count_new
    if first is None:
        return []
    msg = (
        f"{name}: {count} of {len(ds_a)} samples differ, "
        f"first at index {first} (raw {ds_a[first]} vs {ds_b[first]})"
    )
    return [msg]


def compare_files(file_a: Path, file_b: Path) -> tuple[list[str], list[str]]:
    """Return differences (= mismatch) and notes (= informative only)."""
    with Reader(file_a, verbose=False) as rd_a, Reader(file_b, verbose=False) as rd_b:
        diffs = [
            *compare_datasets("voltage", rd_a.ds_voltage, rd_b.ds_voltage),
            *compare_datasets("current", rd_a.ds_current, rd_b.ds_current),
        ]
        cal_a, cal_b = rd_a.get_calibration_data(), rd_b.get_calibration_data()
        notes = [
            f"{name}: calibration differs, so equal raw values mean different SI-values"
            for name in ("voltage", "current")
            if (getattr(cal_a, name).gain, getattr(cal_a, name).offset)
            != (getattr(cal_b, name).gain, getattr(cal_b, name).offset)
        ]
    return diffs, notes


def compare_sub_path(sub_path: Path) -> tuple[Path, list[str], list[str], str | None]:
    """Compare one file-pair in a worker-process, errors are returned as text."""
    try:
        diffs, notes = compare_files(path_dir_a / sub_path, path_dir_b / sub_path)
    except Exception as xcp:  # ruff: ignore[catch-exception-or-base-exception]
        return sub_path, [], [], f"{type(xcp).__name__}: {xcp}"
    return sub_path, diffs, notes, None


if __name__ == "__main__":
    files_a = find_files(path_dir_a)
    files_b = find_files(path_dir_b)
    if not files_a and not files_b:
        log.error("no shepherd-files found in either directory")

    only_a = sorted(files_a - files_b)
    only_b = sorted(files_b - files_a)
    for path_dir, missing in ((path_dir_a, only_a), (path_dir_b, only_b)):
        if missing:
            log.info(f"\nOnly in {path_dir} ({len(missing)}):")
            for sub_path in missing:
                log.warning(f"\t{sub_path.as_posix()}")

    common = sorted(files_a & files_b)

    n_match = n_differ = n_error = 0
    with Pool() as pool:
        # imap() keeps the order of the files
        results = tqdm(
            pool.imap(compare_sub_path, common),
            total=len(common),
            desc="comparing",
            unit="file",
            leave=False,
        )
        for sub_path, diffs, notes, error in results:
            if error is not None:
                n_error += 1
                tqdm.write(f"ERROR   {sub_path.as_posix()}\n\t{error}")
                continue
            if diffs:
                n_differ += 1
            else:
                n_match += 1
            if diffs or notes:
                status = "DIFFER" if diffs else "MATCH "
                details = "".join(f"\n\t{line}" for line in diffs + notes)
                tqdm.write(f"{status}  {sub_path.as_posix()}{details}")

    log.info(
        f"\n{len(common)} common files: {n_match} match, {n_differ} differ, {n_error} unreadable"
    )

    sys.exit(int(bool(n_differ or n_error or only_a or only_b)))
