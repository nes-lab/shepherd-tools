"""Writer that inherits from Reader-Baseclass."""

import logging
import math
from collections.abc import Mapping
from itertools import product
from pathlib import Path
from types import TracebackType
from typing import Any
from typing import ClassVar
from typing import Self

import h5py
import numpy as np
import ryaml
from pydantic import validate_call

from .config import core_config
from .data_models.base.calibration import CalibrationEmulator as CalEmu
from .data_models.base.calibration import CalibrationHarvester as CalHrv
from .data_models.base.calibration import CalibrationSeries as CalSeries
from .data_models.base.shepherd import ShpModel
from .data_models.content.enum_datatypes import Compression
from .data_models.content.enum_datatypes import EnergyDType
from .data_models.content.enum_datatypes import compression_dict
from .reader import Reader


def unique_path(base_path: str | Path, suffix: str) -> Path:
    """Find an unused filename in case it already exists.

    :param base_path: file-path to test
    :param suffix: file-suffix
    :return: new non-existing path
    """
    counter = 0
    while True:
        path = Path(base_path).with_suffix(f".{counter}{suffix}")
        if not path.exists():
            return path
        counter += 1


class Writer(Reader):
    """Stores data for Shepherd in HDF5 format.

    Choose lossless compression filter
     - lzf:  low to moderate compression, VERY fast, no options
             -> 20 % cpu overhead for half the filesize
     - gzip: good compression, moderate speed, select level from 1-9, default is 4
             -> lower levels seem fine
             -> _algo=number instead of "gzip" is read as compression level for gzip
     -> comparison / benchmarks https://www.h5py.org/lzf/

    Args:
    ----
        file_path: (Path) Name of the HDF5 file that data will be written to
        mode: (str) Indicates if this is data from harvester or emulator
        datatype: (str) choose type: ivsample (most common), ivcurve or isc_voc
        window_samples: (int) windows size for the datatype ivcurve
        cal_data: (CalibrationData) Data is written as raw ADC
            values. We need calibration data in order to convert to physical
            units later.
        modify_existing: (bool) explicitly enable modifying existing file
            otherwise a unique name will be found
        compression: (str) use either None, lzf, "1" or "6" (gzip compression level)
        big_chunks: mixed bag of experimental setting. compresses better,
            but also loads bigger chunks at once, so ptp might perform worse
        h5_perf: experimental setting - used by sheep - improves cache-eviction as
            sheep always writes consecutively & never reads back chunks
        verbose: (bool) provides more debug-info

    """

    SUFFIX_VALID: ClassVar[set[str]] = {".h5", ".hdf5"}
    MODE_DEFAULT: str = "harvester"
    DATATYPE_DEFAULT: EnergyDType = EnergyDType.ivsample

    _CHUNK_SHAPE: tuple = (Reader.CHUNK_SAMPLES_N,)

    @validate_call
    def __init__(  # ruff: ignore[too-many-positional-parameters]
        self,
        file_path: Path,
        mode: str | None = None,
        datatype: str | EnergyDType | None = None,
        window_samples: int | None = None,
        cal_data: CalSeries | CalEmu | CalHrv | None = None,
        compression: Compression | None = Compression.default,
        *,
        modify_existing: bool = False,
        force_overwrite: bool = False,
        big_chunks: bool = False,
        h5_perf: bool = False,
        verbose: bool = True,
    ) -> None:
        self._modify = modify_existing
        if compression is not None:
            self._compression = compression_dict[compression.value]
        else:
            self._compression = None

        if big_chunks:
            # enlarge - compared to 0.1 s default (for sheep)
            self._CHUNK_SHAPE = (5 * Reader.CHUNK_SAMPLES_N,)
            # TODO: this should be aligned with optimum for beaglebone (~600k entries)

        if not hasattr(self, "_logger"):
            self._logger: logging.Logger = logging.getLogger("SHPCore.Writer")
            self._logger.setLevel(logging.DEBUG if verbose else logging.INFO)
        # -> logger gets configured in reader()

        if file_path.suffix.lower() not in Writer.SUFFIX_VALID:
            msg = (
                f"Filename for recording ({file_path.name}) "
                f"must have a valid suffix ({Writer.SUFFIX_VALID})"
            )
            raise ValueError(msg)
        if self._modify or force_overwrite or not file_path.exists():
            file_path = file_path.resolve()
            self._logger.debug("Storing data to   '%s'", file_path)
        elif file_path.exists() and not file_path.is_file():
            msg = f"Path is not a file ({file_path})"
            raise TypeError(msg)
        else:
            base_dir = file_path.resolve().parents[0]
            file_path_new = unique_path(base_dir / file_path.stem, file_path.suffix)
            self._logger.warning(
                "File '%s' already exists -> storing under '%s' instead",
                file_path,
                file_path_new.name,
            )
            file_path = file_path_new

        h5_args: dict[str, Any] = {"libver": "v110"}
        # preferred would be v200 or latest, but sheep have old sys-libs (2026-12-28)
        # query on sheep with: h5py._hl.files.libver_dict
        if h5_perf:
            h5_args["rdcc_w0"] = 1

        # open file
        if self._modify:
            self.h5file = h5py.File(file_path, "r+", **h5_args)  # = rw
        else:
            if not file_path.parent.exists():
                file_path.parent.mkdir(parents=True)
            self.h5file = h5py.File(file_path, "w", **h5_args)
            # ⤷ write, truncate if exist
            self._create_skeleton()

        # Handle Mode
        if isinstance(mode, str) and mode not in self.MODE_TO_DTYPE:
            msg = f"Can't handle mode '{mode}' (choose one of {self.MODE_TO_DTYPE})"
            raise ValueError(msg)

        if mode is not None:
            self.h5file.attrs["mode"] = mode
        if "mode" not in self.h5file.attrs:
            self.h5file.attrs["mode"] = self.MODE_DEFAULT

        dtypes_ = self.MODE_TO_DTYPE[self.get_mode()]

        # Handle Datatype
        if isinstance(datatype, str):
            datatype = EnergyDType[datatype]
        if isinstance(datatype, EnergyDType) and datatype not in dtypes_:
            msg = f"Can't handle value '{datatype}' of datatype (choose one of {dtypes_})"
            raise ValueError(msg)

        if isinstance(datatype, EnergyDType):
            self.h5file["data"].attrs["datatype"] = datatype.name
        if "datatype" not in self.h5file["data"].attrs:
            self.h5file["data"].attrs["datatype"] = self.DATATYPE_DEFAULT.name
        if self.get_datatype() not in dtypes_:
            msg = (
                f"Can't handle value '{self.get_datatype()}' of datatype (choose one of {dtypes_})"
            )
            raise ValueError(msg)

        # Handle Window_samples
        if window_samples is not None:
            self.h5file["data"].attrs["window_samples"] = window_samples
        if "window_samples" not in self.h5file["data"].attrs:
            self.h5file["data"].attrs["window_samples"] = 0

        if datatype == EnergyDType.ivcurve and self.get_window_samples() < 1:
            raise ValueError("Window Size argument needed for ivcurve-Datatype")

        # Handle Cal
        if isinstance(cal_data, CalEmu):
            msg = (
                "Writer got a CalibrationEmulator()-object without information "
                "about the TargetPort. Possibly wrong cal-data stored in hdf5!"
            )
            self._logger.warning(msg)
        if isinstance(cal_data, (CalEmu, CalHrv)):
            cal_data = CalSeries.from_cal(cal_data)

        if isinstance(cal_data, CalSeries):
            for ds, param in product(["current", "voltage", "time"], ["gain", "offset"]):
                self.h5file["data"][ds].attrs[param] = cal_data[ds][param]
        else:
            # check if there are unset cal-values and set them to default
            cal_data = CalSeries()
            for ds, param in product(["current", "voltage", "time"], ["gain", "offset"]):
                if param not in self.h5file["data"][ds].attrs:
                    self.h5file["data"][ds].attrs[param] = cal_data[ds][param]

        # show key parameters for h5-performance
        if self.VERBOSE_EXTRA:
            settings = list(self.h5file.id.get_access_plist().get_cache())
            self._logger.debug("H5Py Cache-setting=%s (_mdc, _nslots, _nbytes, _w0)", settings)

        super().__init__(file_path=file_path, verbose=verbose)

    def __enter__(self) -> Self:
        super().__enter__()
        return self

    def __exit__(
        self,
        typ: type[BaseException] | None = None,
        exc: BaseException | None = None,
        tb: TracebackType | None = None,
        extra_arg: int = 0,
    ) -> None:
        self._align()
        self._refresh_file_stats()
        self._logger.debug(
            "closing hdf5 file, %.1f s iv-data, size = %.3f MiB, rate = %.0f KiB/s",
            self.runtime_s,
            self.file_size / 2**20,
            self.data_rate / 2**10,
        )
        self.is_valid()
        self.h5file.close()

    def _create_skeleton(self) -> None:
        """Initialize the structure of the HDF5 file.

        HDF5 is hierarchically structured and before writing data, we have to
        set up this structure, i.e. creating the right groups with corresponding
        data types. We will store 3 types of data in a database: The
        actual IV samples recorded either from the harvester (during recording)
        or the target (during emulation). Any log messages, that can be used to
        store relevant events or tag some parts of the recorded data.

        """
        # Store voltage and current samples in the data group,
        # both are stored as 4 Byte unsigned int
        grp_data = self.h5file.create_group("data")
        # the size of window_samples-attribute in harvest-data indicates ivsurface / curves as input
        # -> emulator uses virtual-harvester, field will be adjusted by .embed_config()
        grp_data.attrs["window_samples"] = 0

        grp_data.create_dataset(
            "time",
            (0,),
            dtype="u8",
            maxshape=(None,),
            chunks=self._CHUNK_SHAPE,
            compression=self._compression,
            shuffle=True,
        )
        grp_data["time"].attrs["unit"] = "s"
        grp_data["time"].attrs["description"] = "system time [s] = value * gain + (offset)"

        grp_data.create_dataset(
            "current",
            (0,),
            dtype="u4",
            maxshape=(None,),
            chunks=self._CHUNK_SHAPE,
            compression=self._compression,
            shuffle=True,
        )
        grp_data["current"].attrs["unit"] = "A"
        grp_data["current"].attrs["description"] = "current [A] = value * gain + offset"

        grp_data.create_dataset(
            "voltage",
            (0,),
            dtype="u4",
            maxshape=(None,),
            chunks=self._CHUNK_SHAPE,
            compression=self._compression,
            shuffle=True,
        )
        grp_data["voltage"].attrs["unit"] = "V"
        grp_data["voltage"].attrs["description"] = "voltage [V] = value * gain + offset"

    def append_iv_data_raw(
        self,
        timestamp: np.ndarray | float | int,  # ruff: ignore[redundant-numeric-union]
        voltage: np.ndarray,
        current: np.ndarray,
    ) -> None:
        """Write raw data to database.

        Args:
        ----
            timestamp: just start of chunk (1 timestamp) or whole ndarray
            voltage: ndarray as raw unsigned integers
            current: ndarray as raw unsigned integers

        """
        self.energy_Ws = None  # invalidate fast-path

        len_new = min(voltage.size, current.size)

        if isinstance(timestamp, float):
            timestamp = int(timestamp)
        if isinstance(timestamp, int):
            time_series_ns = self.sample_interval_ns * np.arange(len_new).astype("u8")
            timestamp += time_series_ns
        if isinstance(timestamp, np.ndarray):
            len_new = min(len_new, timestamp.size)
        else:
            raise TypeError("timestamp-data was not usable")

        len_old = len(self.ds_voltage)

        # resize dataset
        self.ds_time.resize((len_old + len_new,))
        self.ds_voltage.resize((len_old + len_new,))
        self.ds_current.resize((len_old + len_new,))

        # append new data
        self.ds_time[len_old : len_old + len_new] = timestamp[:len_new]
        self.ds_voltage[len_old : len_old + len_new] = voltage[:len_new]
        self.ds_current[len_old : len_old + len_new] = current[:len_new]

    def append_iv_data_si(
        self,
        timestamp: np.ndarray | float,
        voltage: np.ndarray,
        current: np.ndarray,
    ) -> None:
        """Write data (provided in SI / physical unit) to file.

        This will convert it to raw-data first.

           SI-value [SI-Unit] = raw-value * gain + offset,

        Args:
        ----
            timestamp: python timestamp (time.time()) in seconds (si-unit)
                       -> provide start of chunk (1 timestamp) or whole ndarray
            voltage: ndarray in physical-unit V
            current: ndarray in physical-unit A

        """
        # TODO: make timestamp optional to add it raw, OR unify append with granular raw-switch
        timestamp = self._cal.time.si_to_raw(timestamp)
        voltage = self._cal.voltage.si_to_raw(voltage)
        current = self._cal.current.si_to_raw(current)
        self.append_iv_data_raw(timestamp, voltage, current)

    def _align(self) -> None:
        """Align datasets with chunk-size of shepherd."""
        self._refresh_file_stats()
        chunks_n = self.ds_voltage.size / self.CHUNK_SAMPLES_N
        size_new = int(math.floor(chunks_n) * self.CHUNK_SAMPLES_N)
        if size_new < self.ds_voltage.size:
            if self.samplerate_sps != core_config.SAMPLERATE_SPS:
                self._logger.debug("skipped alignment due to altered samplerate")
                return
            self._logger.info(
                "aligning with chunk-size, discarding last %d entries",
                self.ds_voltage.size - size_new,
            )
            self.ds_time.resize((size_new,))
            self.ds_voltage.resize((size_new,))
            self.ds_current.resize((size_new,))
            self.energy_Ws = None  # invalidate fast-path

    def __setitem__(self, key: str, item: Any) -> None:
        """Conveniently store relevant key-value data (attribute) in H5-structure."""
        self.h5file.attrs.__setitem__(key, item)

    def store_config(self, data: Mapping | ShpModel) -> None:
        """Get a better self-describing Output-File.

        TODO: use data-model?
        :param data: from virtual harvester or converter / source.
        """
        if isinstance(data, ShpModel):
            data = data.model_dump(mode="json")
        self.h5file.attrs["config"] = ryaml.dumps(data)

    def store_hostname(self, name: str) -> None:
        """Option to distinguish the host, target or data-source -> perfect for plotting later.

        :param name: something unique, or "artificial" in case of generated content
        """
        self.h5file.attrs["hostname"] = name
