"""Reader-Baseclass for opening shepherds hdf5-files."""

import math
from collections.abc import Mapping
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import h5py
import numpy as np
from matplotlib import pyplot as plt
from shepherd_core.data_models.base.timezone import local_tz
from shepherd_core.data_models.content.enum_datatypes import EnergyDType
from shepherd_core.logger import get_verbose_level
from shepherd_core.logger import log
from shepherd_core.reader import Reader as CoreReader
from shepherd_core.writer import Writer as CoreWriter
from tqdm import trange

# import samplerate  # ruff: ignore[commented-out-code], TODO: just a test-fn for now


class Reader(CoreReader):
    """Sequentially Reads shepherd-data from HDF5 file.

    Args:
    ----
        file_path: Path of hdf5 file containing shepherd data with iv-samples, iv-curves or isc&voc
        verbose: more info during usage, 'None' skips the setter

    """

    def __init__(
        self,
        file_path: Path,
        *,
        verbose: bool = True,
    ) -> None:
        super().__init__(file_path, verbose=verbose)

    def save_csv(self, h5_group: h5py.Group, separator: str = ";", *, raw: bool = False) -> int:
        """Extract numerical data from group and store it into csv.

        :param h5_group: can be external and should probably be downsampled
        :param separator: used between columns
        :param raw: don't convert to si-units
        :return: number of processed entries
        """
        if ("time" not in h5_group) or (len(h5_group["time"]) < 1):
            self._logger.warning("%s is empty, no csv generated", h5_group.name)
            return 0
        if not isinstance(self.file_path, Path):
            return 0
        csv_path = self.file_path.with_suffix(f".{h5_group.name.strip('/')}.csv")
        if csv_path.exists():
            self._logger.info("File already exists, will skip '%s'", csv_path.name)
            return 0
        datasets: list[str] = [
            str(key) for key in h5_group if isinstance(h5_group[key], h5py.Dataset)
        ]
        datasets.remove("time")
        datasets = ["time", *datasets]
        separator = separator.strip().ljust(2)
        header_elements: list[str] = [
            str(h5_group[key].attrs["description"]).replace(", ", separator) for key in datasets
        ]
        header: str = separator.join(header_elements)
        with csv_path.open("w", encoding="utf-8") as csv_file:
            self._logger.info("CSV-Generator will save '%s' to '%s'", h5_group.name, csv_path.name)
            csv_file.write(header + "\n")
            ts_gain = h5_group["time"].attrs.get("gain", 1e-9)
            # for converting data to si - if raw=false
            gains: dict[str, float] = {
                key: h5_group[key].attrs.get("gain", 1.0) for key in datasets[1:]
            }
            offsets: dict[str, float] = {
                key: h5_group[key].attrs.get("offset", 0.0) for key in datasets[1:]
            }
            for idx, time_ns in enumerate(h5_group["time"][:]):
                timestamp = datetime.fromtimestamp(time_ns * ts_gain, tz=local_tz())
                csv_file.write(timestamp.strftime("%Y-%m-%d %H:%M:%S.%f"))
                for key in datasets[1:]:
                    values = h5_group[key][idx]
                    if not raw:
                        values = values * gains[key] + offsets[key]
                    if isinstance(values, np.ndarray):
                        values = separator.join([str(value) for value in values])
                    csv_file.write(f"{separator}{values}")
                csv_file.write("\n")
        return len(h5_group["time"])

    def save_log(self, h5_group: h5py.Group, *, add_timestamp: bool = True) -> int:
        """Save dataset from groups as log, optimal for logged kernel- and console-output.

        :param h5_group: can be external
        :param add_timestamp: can be external
        :return: number of processed entries
        """
        if ("time" not in h5_group) or (len(h5_group["time"]) < 1):
            self._logger.warning("%s is empty, no log generated", h5_group.name)
            return 0
        if not isinstance(self.file_path, Path):
            return 0
        log_path = self.file_path.with_suffix(f".{h5_group.name.strip('/')}.log")
        if log_path.exists():
            self._logger.info("File already exists, will skip '%s'", log_path.name)
            return 0
        datasets = [key if isinstance(h5_group[key], h5py.Dataset) else [] for key in h5_group]
        datasets.remove("time")
        self._logger.info("Log-Generator will save '%s' to '%s'", h5_group.name, log_path.name)
        if add_timestamp:
            with log_path.open("w", encoding="utf-8") as log_file:
                for idx, time_ns in enumerate(h5_group["time"][:]):
                    timestamp = datetime.fromtimestamp(time_ns / 1e9, local_tz())
                    # ⤷ TODO: these .fromtimestamp would benefit from included TZ
                    log_file.write(timestamp.strftime("%Y-%m-%d %H:%M:%S.%f") + ":")
                    for key in datasets:
                        try:
                            message = str(h5_group[key][idx])
                        except (OSError, IndexError):
                            message = "[[[ Extractor | faulty element ]]]"
                        log_file.write(f"\t{message}")
                    log_file.write("\n")
        else:
            with log_path.open("wb") as log_file:
                for idx, _ in enumerate(h5_group["time"][:]):
                    for key in datasets:
                        try:
                            message = h5_group[key][idx]
                        except (OSError, IndexError):
                            message = b"[[[ Extractor | faulty element ]]]"
                        log_file.write(message)
        return len(h5_group["time"])

    def warn_logs(
        self,
        group_name: str = "sheep",
        min_level: int = 30,
        limit: int = 10,
        *,
        show: bool = True,
    ) -> int:
        """Print warning messages from log in data-group."""
        count = self.count_errors_in_log(group_name, min_level)
        if (count < 1) or ("level" not in self.h5file[group_name]):
            return 0
        if not show:
            return count
        self._logger.warning(
            "%s caught %d messages with level>=%d -> first %d are:",
            self.get_hostname(),
            count,
            min_level,
            limit,
        )
        for idx, time_ns in enumerate(self.h5file[group_name]["time"][:]):
            level_ = self.h5file[group_name]["level"][idx]
            if level_ < min_level:
                continue
            msg_ = self.h5file[group_name]["message"][idx]
            timestamp_ = datetime.fromtimestamp(time_ns / 1e9, local_tz())
            if level_ < 30:
                self._logger.info("    %s: %s", timestamp_, msg_)
            elif level_ < 40:
                self._logger.warning("    %s: %s", timestamp_, msg_)
            else:
                self._logger.error("    %s: %s", timestamp_, msg_)
            limit -= 1
            if limit < 1:
                break
        return count

    def downsample(
        self,
        data_src: h5py.Dataset | np.ndarray,
        data_dst: h5py.Dataset | np.ndarray | None,
        start_n: int = 0,
        end_n: int | None = None,
        ds_factor: float = 5,
        *,
        is_time: bool = False,
    ) -> h5py.Dataset | np.ndarray | None:
        """Sample down iv-data.

        Warning: only valid for IV-Stream, not IV-Curves,
        TODO: globally rename to IVTrace, IVSurface

        :param data_src: a h5-dataset to digest, can be external
        :param data_dst: can be a dataset, numpy-array or None (will be created internally then)
        :param start_n: start-sample
        :param end_n: ending-sample (not included)
        :param ds_factor: sampling-factor
            TODO: there is no fast-path to when ds-factor is 1
            TODO: test if it alters data
        :param is_time: time is not really down-sampled, but decimated
        :return: resampled h5-dataset or numpy-array
        """
        # import only when needed, due to massive delay
        from scipy import signal  # ruff: ignore[import-outside-top-level]

        if self.get_datatype() == EnergyDType.ivsurface:
            self._logger.warning("Downsampling-Function was not written for IVSurfaces")
        ds_factor = max(1, math.floor(ds_factor))
        if not isinstance(start_n, int):
            raise TypeError("start_n must be an integer")
        if isinstance(end_n, int):
            end_n = min(len(data_src), end_n)
        elif isinstance(end_n, float):
            raise TypeError("end_n must be an integer")
        else:
            end_n = len(data_src)

        start_n = min(end_n, start_n)
        data_len = end_n - start_n  # TODO: one-off to calculation below ?
        if data_len == 0:
            self._logger.warning("downsampling failed because of data_len = 0")
            return data_dst
        chunk_size_inp = min(self.max_elements, data_len)
        chunk_size_out = round(chunk_size_inp / ds_factor)
        iterations = math.ceil(data_len / chunk_size_inp)
        dest_len = math.floor(data_len / ds_factor)
        if data_dst is None:
            data_dst = np.empty((dest_len,))
        elif isinstance(data_dst, h5py.Dataset):
            data_dst.resize((dest_len,))
        elif isinstance(data_dst, np.ndarray):
            data_dst = np.resize(data_dst, (dest_len,))

        data_src = np.copy(data_src)

        # 8th order butterworth filter for downsampling
        # note: cheby1 does not work well for static outputs
        # (2.8V can become 2.0V for constant buck-converters)
        filter_ = signal.iirfilter(
            N=8,
            Wn=1 / max(1.1, ds_factor),
            btype="lowpass",
            output="sos",
            ftype="butter",
        )
        # filter state - needed for sliced calculation
        f_state = np.zeros((len(filter_), 2))

        # prime the state to avoid starting from 0
        if not is_time and ds_factor > 1:
            slice_ds = data_src[start_n : start_n + self.CHUNK_SAMPLES_N]
            slice_ds[:] = slice_ds[:].mean()
            slice_ds, f_state = signal.sosfilt(filter_, slice_ds, zi=f_state)

        output_pos = 0
        for iter_ in trange(
            0,
            iterations,
            desc=f"downsampling {data_src.name if isinstance(data_src, h5py.Dataset) else ''}",
            leave=False,
            disable=iterations < 8,
            mininterval=1,
        ):
            slice_ds = data_src[
                start_n + iter_ * chunk_size_inp : start_n + (iter_ + 1) * chunk_size_inp
            ]
            if not is_time and ds_factor > 1:
                slice_ds, f_state = signal.sosfilt(filter_, slice_ds, zi=f_state)
            slice_ds = slice_ds[::ds_factor]
            slice_len = min(dest_len - iter_ * chunk_size_out, chunk_size_out, len(slice_ds))
            data_dst[output_pos : output_pos + slice_len] = slice_ds[:slice_len]
            # workaround to allow processing last slice (often smaller than expected),
            # wanted: [_iter * chunk_size_out : (_iter + 1) * chunk_size_out]
            # this prevents future parallel processing!
            output_pos += slice_len
        if isinstance(data_dst, h5py.Dataset):
            data_dst.resize((output_pos,))
        else:  # np.ndarray
            data_dst = np.resize(data_dst, (output_pos,))

        return data_dst

    def cut_and_downsample_to_file(
        self,
        start_s: float | None,
        end_s: float | None,
        ds_factor: float,
    ) -> Path:
        """Cut source to given limits, downsample by factor and store result in separate file.

        Resulting file-name is derived from input-name by adding
        - ".cut_x_to_y" and
        - ".downsample_x"
        when applicable.
        """
        # prepare cut
        if not isinstance(start_s, (float, int)):
            start_s = 0
        if not isinstance(end_s, (float, int)):
            end_s = self.runtime_s
        start_s = max(0, start_s)
        end_s = min(self.runtime_s, end_s)

        start_sample = round(start_s * self.samplerate_sps)
        end_sample = round(end_s * self.samplerate_sps)

        # test input-parameters
        if end_sample < start_sample:
            msg = (
                f"Cut & downsample for {self.file_path.name} failed because "
                f"end-mark ({end_s:.3f}) is before start-mark ({start_s:.3f})."
            )
            raise ValueError(msg)
        if ds_factor < 1:
            msg = f"Cut & downsample for {self.file_path.name} failed because factor < 1"
            raise ValueError(msg)
        if ((end_sample - start_sample) / ds_factor) < 1000:
            msg = (
                f"Cut & downsample (factor={ds_factor}) for {self.file_path.name} failed because "
                f"resulting sample-size is too small"
            )
            raise ValueError(msg)
        # TODO: small datasets might still be discarded as they are aligned to 0.1 s -> check
        # assemble file-name of output
        if not math.isclose(start_s, 0.0) or not math.isclose(end_s, self.runtime_s):
            start_str = f"{start_s:.3f}".replace(".", "s")
            end_str = f"{end_s:.3f}".replace(".", "s")
            cut_str = f".cut_{start_str}_to_{end_str}"
        else:
            cut_str = ""

        ds_str = f".downsample_x{round(ds_factor)}" if ds_factor > 1 else ""

        dst_file = self.file_path.resolve().with_suffix(cut_str + ds_str + ".h5")
        if dst_file.exists():
            self._logger.warning(
                "Cut & Downsample skipped because output-file %s already exists.", dst_file.name
            )
            return dst_file

        self._logger.debug(
            "Cut & Downsample '%s' from %.3f s to %.3f s with factor = %.1f ...",
            self.file_path.name,
            start_s,
            end_s,
            ds_factor,
        )

        # convert data
        with CoreWriter(
            dst_file,
            mode=self.get_mode(),
            datatype=self.get_datatype(),
            window_samples=self.get_window_samples(),
            cal_data=self.get_calibration_data(),
            verbose=get_verbose_level() > 2,
        ) as shpw:
            shpw["ds_factor"] = ds_factor
            shpw.store_hostname(self.get_hostname())
            shpw.store_config(self.get_config())
            self.downsample(
                self.ds_time,
                shpw.ds_time,
                start_n=start_sample,
                end_n=end_sample,
                ds_factor=ds_factor,
                is_time=True,
            )
            self.downsample(
                self.ds_voltage,
                shpw.ds_voltage,
                start_n=start_sample,
                end_n=end_sample,
                ds_factor=ds_factor,
            )
            self.downsample(
                self.ds_current,
                shpw.ds_current,
                start_n=start_sample,
                end_n=end_sample,
                ds_factor=ds_factor,
            )

        return dst_file

    def resample(
        self,
        data_src: h5py.Dataset | np.ndarray,
        data_dst: h5py.Dataset | np.ndarray | None,
        start_n: int = 0,
        end_n: int | None = None,
        samplerate_dst: float = 1000,
        *,
        is_time: bool = False,
    ) -> h5py.Dataset | np.ndarray | None:
        """Up- or down-sample the original trace-data.

        :param data_src: original iv-data
        :param data_dst: resampled iv-traces
        :param start_n: start index of the source
        :param end_n: end index of the source
        :param samplerate_dst: desired sampling rate
        :param is_time: time-array is handled differently than IV-Samples
        :return: resampled iv-data
        """
        self._logger.error("Resampling is still under construction - do not use for now!")
        if self.get_datatype() == EnergyDType.ivsurface:
            self._logger.warning("Resampling-Function was not written for IVSurfaces")
            return data_dst
        if not isinstance(start_n, int):
            raise TypeError("start_n must be an integer")
        if isinstance(end_n, int):
            end_n = min(len(data_src), end_n)
        elif isinstance(end_n, float):
            raise TypeError("end_n must be an integer")
        else:
            end_n = len(data_src)

        start_n = min(end_n, start_n)
        data_len = end_n - start_n
        if data_len == 0:
            self._logger.warning("resampling failed because of data_len = 0")
            return data_dst
        fs_ratio = samplerate_dst / self.samplerate_sps
        dest_len = math.floor(data_len * fs_ratio) + 1
        if fs_ratio <= 1.0:  # down-sampling
            slice_inp_len = min(self.max_elements, data_len)
            slice_out_len = round(slice_inp_len * fs_ratio)  # TODO: is that correct?
        else:  # up-sampling
            slice_out_len = min(self.max_elements, data_len * fs_ratio)
            slice_inp_len = round(slice_out_len / fs_ratio)
        iterations = math.ceil(data_len / slice_inp_len)

        if data_dst is None:
            data_dst = np.empty((dest_len,))
        elif isinstance(data_dst, (h5py.Dataset, np.ndarray)):
            data_dst.resize((dest_len,))

        slice_inp_now = start_n
        slice_out_now = 0

        if is_time:
            for _ in trange(
                0,
                iterations,
                desc=f"resampling {data_src.name if isinstance(data_src, h5py.Dataset) else ''}",
                leave=False,
                disable=iterations < 8,
                mininterval=1,
            ):
                tmin = data_src[slice_inp_now]
                slice_inp_now += slice_inp_len
                tmax = data_src[min(slice_inp_now, data_len - 1)]
                slice_out_ds = np.arange(
                    tmin, tmax, 1e9 / samplerate_dst
                )  # will be rounded in h5-dataset
                slice_out_nxt = slice_out_now + len(slice_out_ds)
                data_dst[slice_out_now:slice_out_nxt] = slice_out_ds
                slice_out_now = slice_out_nxt
        else:
            """
            resampler = samplerate.Resampler(
                "sinc_medium",
                channels=1,
            )  # sinc_best, _medium, _fastest or linear
            for _iter in trange(
                0,
                iterations,
                desc=f"resampling {data_src.name}",
                leave=False,
                disable=iterations < 8,
            ):
                slice_inp_ds = data_src[slice_inp_now : slice_inp_now + slice_inp_len]
                slice_inp_now += slice_inp_len
                slice_out_ds = resampler.process(
                    slice_inp_ds, fs_ratio, _iter == iterations - 1, verbose=True
                )
                # slice_out_ds = resampy.resample(slice_inp_ds, self.samplerate_sps,
                #                                 samplerate_dst, filter="kaiser_fast")
                slice_out_nxt = slice_out_now + len(slice_out_ds)
                # print(f"@{i}: got {len(slice_out_ds)}")  # noqa: E800
                data_dst[slice_out_now:slice_out_nxt] = slice_out_ds
                slice_out_now = slice_out_nxt
            resampler.reset()
            """

        if isinstance(data_dst, np.ndarray):
            data_dst.resize((slice_out_now,), refcheck=False)
        else:
            data_dst.resize((slice_out_now,))

        return data_dst

    def generate_plot_data(
        self,
        start_s: float | None = None,
        end_s: float | None = None,
        *,
        relative_timestamp: bool = True,
    ) -> dict | None:
        """Provide down-sampled iv-data that can be fed into plot_to_file().

        :param start_s: time in seconds, relative to start of recording
        :param end_s: time in seconds, relative to start of recording
        :param relative_timestamp: treat
        :return: down-sampled size of ~ self.max_elements
        """
        if self.get_datatype() == EnergyDType.ivsurface:
            self._logger.warning("Plot-Function was not written for IVSurfaces.")
        if not isinstance(start_s, (float, int)):
            start_s = 0
        if not isinstance(end_s, (float, int)):
            end_s = self.runtime_s
        start_s = max(0, start_s)
        end_s = min(self.runtime_s, end_s)
        start_sample = round(start_s * self.samplerate_sps)
        end_sample = round(end_s * self.samplerate_sps)
        if end_sample - start_sample < 5:
            self._logger.warning("Skip plot, because of small sample-size.")
            return None
        samplerate_dst = max(round(self.max_elements / (end_s - start_s), 3), 0.001)
        ds_factor = float(self.samplerate_sps / samplerate_dst)
        data: dict = {
            "name": self.get_hostname(),
            "time": self._cal.time.raw_to_si(
                self.downsample(
                    self.ds_time,
                    None,
                    start_sample,
                    end_sample,
                    ds_factor,
                    is_time=True,
                )
            ).astype(float),
            "voltage": self._cal.voltage.raw_to_si(
                self.downsample(self.ds_voltage, None, start_sample, end_sample, ds_factor)
            ),
            "current": self._cal.current.raw_to_si(
                self.downsample(self.ds_current, None, start_sample, end_sample, ds_factor)
            ),
            "start_s": start_s,
            "end_s": end_s,
        }
        if relative_timestamp:
            data["time"] -= self._cal.time.raw_to_si(self.ds_time[0])
        return data

    @staticmethod
    def assemble_plot(
        data: Mapping | Sequence, width: int = 20, height: int = 10, *, only_pwr: bool = False
    ) -> plt.Figure:
        """Create the actual figure.

        Due to the 50 mA limits of the cape the default units for current & power are mA & mW.

        :param data: plottable / down-sampled iv-data with some meta-data
                -> created with generate_plot_data()
        :param width: plot-width
        :param height: plot-height
        :param only_pwr: plot power-trace instead of voltage, current & power
        :return: figure
        """
        # TODO: allow choosing freely from I, V, P, GPIO
        if isinstance(data, Mapping):
            data = [data]
        if only_pwr:
            fig, ax = plt.subplots(1, 1, figsize=(width, height), layout="tight")
            axs = [ax]
            fig.suptitle("Power-Trace")
        else:
            fig, axs = plt.subplots(3, 1, sharex="all", figsize=(width, height), layout="tight")
            fig.suptitle("Voltage, current & power")
            axs[0].set_ylabel("voltage [V]")
            axs[1].set_ylabel("current [mA]")
            # last axis is set below

        for date in data:
            samples_n = min(len(date["time"]), len(date["voltage"]), len(date["current"]))
            if not only_pwr:
                axs[0].plot(
                    date["time"][:samples_n], date["voltage"][:samples_n], label=date["name"]
                )
                axs[1].plot(
                    date["time"][:samples_n],
                    date["current"][:samples_n] * 10**3,
                    label=date["name"],
                )
            axs[-1].plot(
                date["time"][:samples_n],
                date["voltage"][:samples_n] * date["current"][:samples_n] * 10**3,
                label=date["name"],
            )

        if len(data) > 1:
            axs[0].legend(loc="lower center", ncol=len(data))
        axs[-1].set_xlabel("time [s]")
        axs[-1].set_ylabel("power [mW]")
        for ax in axs:
            # deactivates offset-creation for ax-ticks
            ax.get_yaxis().get_major_formatter().set_useOffset(False)
            ax.get_xaxis().get_major_formatter().set_useOffset(False)
            # add a thin and light gray grid, TODO: add option to switch off?
            ax.grid(color="0.8", linewidth=0.5)
        return fig

    def plot_to_file(
        self,
        start_s: float | None = None,
        end_s: float | None = None,
        width: int = 20,
        height: int = 10,
        *,
        only_pwr: bool = False,
        show_gui: bool = False,
    ) -> Path | None:
        """Create (down-sampled) IV-Plots.

        Omitting start- and end-time will use the whole trace (full duration).

        :param start_s: time in seconds, relative to start of recording, optional
        :param end_s: time in seconds, relative to start of recording, optional
        :param width: plot-width
        :param height: plot-height
        :param only_pwr: plot power-trace instead of voltage, current & power
        """
        if not isinstance(self.file_path, Path):
            return None

        data = self.generate_plot_data(start_s, end_s)
        if data is None:
            return None

        start_str = f"{data['start_s']:.3f}".replace(".", "s")
        end_str = f"{data['end_s']:.3f}".replace(".", "s")
        plot_path = self.file_path.resolve().with_suffix(f".plot_{start_str}_to_{end_str}.png")
        if plot_path.exists():
            self._logger.warning("Plot exists, will skip & not overwrite!")
            return None
        self._logger.info("Plot generated, will be saved to '%s'", plot_path.name)
        fig = self.assemble_plot(data, width, height, only_pwr=only_pwr)
        plt.savefig(plot_path)
        if show_gui:  # opens pyplot-window
            plt.ion()
            plt.show(block=True)
        plt.close(fig)
        plt.clf()
        return plot_path

    @staticmethod
    def multiplot_to_file(
        data: list,
        plot_path: Path,
        width: int = 20,
        height: int = 10,
        *,
        only_pwr: bool = False,
        show_gui: bool = False,
    ) -> Path | None:
        """Create (down-sampled) IV-Multi-Plots (of more than one trace).

        :param data: plottable / down-sampled iv-data with some meta-data
            -> created with generate_plot_data()
        :param plot_path: optional
        :param width: plot-width
        :param height: plot-height
        :param only_pwr: plot power-trace instead of voltage, current & power
        """
        start_str = f"{data[0]['start_s']:.3f}".replace(".", "s")
        end_str = f"{data[0]['end_s']:.3f}".replace(".", "s")
        plot_path = (
            Path(plot_path).resolve().with_suffix(f".multiplot_{start_str}_to_{end_str}.png")
        )
        if plot_path.exists():
            log.warning("Plot exists, will skip & not overwrite!")
            return None
        fig = Reader.assemble_plot(data, width, height, only_pwr=only_pwr)
        plt.savefig(plot_path)
        if show_gui:  # opens pyplot-window
            plt.ion()
            plt.show(block=True)
        plt.close(fig)
        plt.clf()
        return plot_path
