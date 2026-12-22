"""Command definitions for CLI."""

import logging
import sys
from pathlib import Path

import click
from shepherd_core.logger import get_verbose_level
from shepherd_core.logger import set_log_verbose_level

from .reader import Reader

logger = logging.getLogger("SHPData.cli")


def path_to_flist(data_path: Path, *, recurse: bool = False) -> list[Path]:
    """Every path gets transformed to a list of paths.

    Transformations:
    - if directory: list of files inside
    - if existing file: list with 1 element
    - or else: empty list
    """
    data_path = Path(data_path).resolve()
    h5files: list = []
    if data_path.is_file() and data_path.suffix.lower() == ".h5":
        h5files.append(data_path)
    elif data_path.is_dir():
        files = data_path.glob(
            "**/*.h5" if recurse else "*.h5"
        )  # for py>=3.12: case_sensitive=False
        h5files = [file for file in files if file.is_file()]
    return h5files


@click.group(context_settings={"help_option_names": ["-h", "--help"], "obj": {}})
@click.option(
    "--verbose",
    "-v",
    is_flag=True,
    help="Switch from info- to debug-level",
)
@click.pass_context  # TODO: is the ctx-type correct?
def cli(ctx: click.Context, *, verbose: bool) -> None:
    """Shepherd: Synchronized Energy Harvesting Emulator and Recorder."""
    set_log_verbose_level(logger, 3 if verbose else 2)
    if not ctx.invoked_subcommand:
        click.echo("Please specify a valid command")


@cli.command(short_help="Print version-info (combine with -v for more)")
def version() -> None:
    """Print version-info (combine with -v for more)."""
    from importlib import metadata  # ruff: ignore[import-outside-top-level]

    logger.debug("Python v%s", sys.version)
    logger.info("shepherd-data v%s", metadata.version("shepherd-data"))
    for package in ["shepherd-core", "h5py", "numpy", "click", "pydantic"]:
        logger.debug("%s v%s", package, metadata.version(package))


@cli.command(short_help="Validates a file or directory containing shepherd-recordings")
@click.argument("in_data", type=click.Path(exists=True, resolve_path=True))
@click.option(
    "--recurse",
    "-R",
    is_flag=True,
    help="Also consider files in sub-folders",
)
def validate(in_data: Path, *, recurse: bool = False) -> None:
    """Validate a file or directory containing shepherd-recordings."""
    files = path_to_flist(in_data, recurse=recurse)
    verbose_level = get_verbose_level()  # TODO: should be stored and passed in ctx
    valid_dir = True
    for file in files:
        logger.info("Validating '%s' ...", file.name)
        valid_file = True
        try:
            with Reader(file, verbose=verbose_level > 2) as shpr:
                valid_file &= shpr.is_valid()
                valid_file &= shpr.check_timediffs()
                valid_dir &= valid_file
                if not valid_file:
                    logger.error(" -> File '%s' was NOT valid", file.name)
        except TypeError:
            logger.exception("ERROR: Will skip file. It caused an exception.")
    sys.exit(int(not valid_dir))


@cli.command(short_help="Extracts recorded IVTrace and stores it to csv")
@click.argument("in_data", type=click.Path(exists=True, resolve_path=True))
@click.option(
    "--start",
    "-s",
    default=None,
    type=click.FLOAT,
    help="Start-point in seconds, will be 0 if omitted",
)
@click.option(
    "--end",
    "-e",
    default=None,
    type=click.FLOAT,
    help="End-point in seconds, will be maximum if omitted",
)
@click.option(
    "--ds-factor",
    "-f",
    default=1000,
    type=click.FLOAT,
    help="Downsample-Factor, if one specific value is wanted",
)
@click.option(
    "--separator",
    default=";",
    type=click.STRING,
    help="Set an individual csv-separator",
)
@click.option(
    "--raw",
    "-r",
    is_flag=True,
    help="Don't convert data to si-units",
)
@click.option(
    "--recurse",
    "-R",
    is_flag=True,
    help="Also consider files in sub-folders",
)
def extract(
    in_data: Path,
    start: float | None,
    end: float | None,
    ds_factor: float,
    separator: str,
    *,
    raw: bool = False,
    recurse: bool = False,
) -> None:
    """Extract recorded IVTrace and store them to csv."""
    files = path_to_flist(in_data, recurse=recurse)
    verbose_level = get_verbose_level()
    if not isinstance(ds_factor, (float, int)) or ds_factor < 1:
        ds_factor = 1000
        logger.info("DS-Factor was invalid was reset to 1'000")
    for file in files:
        logger.info("Extracting IV-Samples from '%s' ...", file.name)
        try:
            with Reader(file, verbose=verbose_level > 2) as shpr:
                out_file = shpr.cut_and_downsample_to_file(start, end, ds_factor=ds_factor)
                with Reader(out_file, verbose=verbose_level > 2) as shpd:
                    shpd.save_csv(shpd["data"], separator, raw=raw)
        except (TypeError, ValueError):
            logger.exception("ERROR: Will skip file. It caused an exception.")


@cli.command(
    short_help="Extracts metadata and logs from file or directory containing shepherd-recordings"
)
@click.argument("in_data", type=click.Path(exists=True, resolve_path=True))
@click.option(
    "--separator",
    "-s",
    default=";",
    type=click.STRING,
    help="Set an individual csv-separator",
)
@click.option(
    "--recurse",
    "-R",
    is_flag=True,
    help="Also consider files in sub-folders",
)
@click.option(
    "--debug",
    "-d",
    is_flag=True,
    help="Also extract system logs like kernel, ",
)
def extract_meta(
    in_data: Path, separator: str, *, recurse: bool = False, debug: bool = False
) -> None:
    """Extract metadata and logs from file or directory containing shepherd-recordings."""
    files = path_to_flist(in_data, recurse=recurse)
    verbose_level = get_verbose_level()
    for file in files:  # ruff: ignore[too-many-nested-blocks]
        logger.info("Extracting metadata & logs from '%s' ...", file.name)
        # TODO: add default exports (user-centric) and allow specifying --all or specific ones
        # TODO: could also be combined with other extractors (just have one)
        try:
            with Reader(file, verbose=verbose_level > 2) as shpr:
                shpr.save_metadata()
                if "uart" in shpr.h5file:
                    shpr.save_log(shpr["uart"])

                logs_meta = ["sheep", "kernel", "ntp", "ptp_log", "phc2sys_log"]
                logs_depr = ["shepherd-log", "dmesg", "exceptions"]
                for element in logs_meta + logs_depr:
                    if element in shpr.h5file:
                        if debug:
                            shpr.save_log(shpr[element])
                        # TODO: allow omitting timestamp,
                        #       also test if segmented uart is correctly written
                        shpr.warn_logs(element, show=True)
                if not debug:
                    continue
                csv_meta = ["ptp", "phc2sys", "sys_util", "pru_util", "power"]
                csv_depr = ["sysutil", "timesync"]
                for element in csv_meta + csv_depr:
                    if element in shpr.h5file:
                        shpr.save_csv(shpr[element], separator)
        except TypeError:
            logger.exception("ERROR: Will skip file. It caused an exception.")


@cli.command(short_help="Extract only UART-logs from shepherd-recordings")
@click.argument("in_data", type=click.Path(exists=True, resolve_path=True))
@click.option(
    "--recurse",
    "-R",
    is_flag=True,
    help="Also consider files in sub-folders",
)
@click.option(
    "--text-only",
    "-t",
    is_flag=True,
    help="Only output text and no timestamps",
)
def extract_uart(in_data: Path, *, recurse: bool = False, text_only: bool = False) -> None:
    """Log from file or directory containing shepherd-recordings."""
    files = path_to_flist(in_data, recurse=recurse)
    verbose_level = get_verbose_level()
    for file in files:
        logger.info("Extracting UART-log from '%s' ...", file.name)
        try:
            with Reader(file, verbose=verbose_level > 2) as shpr:
                if "uart" in shpr.h5file:
                    shpr.save_log(shpr["uart"], add_timestamp=not text_only)
                else:
                    logger.warning("No UART found in '%s' -> will skip", file.name)
        except TypeError:
            logger.exception("ERROR: Will skip file. It caused an exception.")


@cli.command(
    short_help="Decode uart from gpio-trace in file or directory containing shepherd-recordings"
)
@click.argument("in_data", type=click.Path(exists=True, resolve_path=True))
@click.option(
    "--recurse",
    "-R",
    is_flag=True,
    help="Also consider files in sub-folders",
)
@click.option(
    "--text-only",
    "-t",
    is_flag=True,
    help="Only output text and no timestamps",
)
def decode_uart(in_data: Path, *, recurse: bool = False, text_only: bool = False) -> None:
    """Decode UART from GPIO-trace in file or directory containing shepherd-recordings."""
    files = path_to_flist(in_data, recurse=recurse)
    verbose_level = get_verbose_level()
    for file in files:
        logger.info("Extracting uart from gpio-trace from from '%s' ...", file.name)
        try:
            with Reader(file, verbose=verbose_level > 2) as shpr:
                gpio_names = shpr.get_gpio_pin_names()
                if not isinstance(gpio_names, list):
                    continue
                for gpio_name in gpio_names:
                    logger.debug(" .. processing '%s'", gpio_name)
                    gpio_wfs = shpr.get_gpio_waveforms(gpio_name)
                    for gpio_name2, gpio_wf in gpio_wfs.items():
                        shpr.waveform_to_uart_log(gpio_name2, gpio_wf, add_timestamps=not text_only)
                # TODO: could also add parameter to get symbols instead of lines

        except TypeError:
            logger.exception("ERROR: Will skip file. It caused an exception.")


@cli.command(short_help="Extracts gpio-trace from file or directory containing shepherd-recordings")
@click.argument("in_data", type=click.Path(exists=True, resolve_path=True))
@click.option(
    "--separator",
    "-s",
    default=";",
    type=click.STRING,
    help="Set an individual csv-separator",
)  # TODO: also configure decimal point
@click.option(
    "--recurse",
    "-R",
    is_flag=True,
    help="Also consider files in sub-folders",
)
def extract_gpio(in_data: Path, separator: str, *, recurse: bool = False) -> None:
    """Extract UART from gpio-trace in file or directory containing shepherd-recordings."""
    files = path_to_flist(in_data, recurse=recurse)
    verbose_level = get_verbose_level()
    for file in files:
        logger.info("Extracting gpio-trace from from '%s' ...", file.name)
        try:
            with Reader(file, verbose=verbose_level > 2) as shpr:
                gpio_names = shpr.get_gpio_pin_names()
                if not isinstance(gpio_names, list):
                    continue
                for gpio_name in gpio_names:
                    logger.debug(" .. processing '%s'", gpio_name)
                    wfs = shpr.get_gpio_waveforms(gpio_name)
                    for name, wf in wfs.items():
                        shpr.waveform_to_csv(name, wf, separator)
        except TypeError:
            logger.exception("ERROR: Will skip file. It caused an exception.")


@cli.command(
    short_help="Creates an array of down-sampled files from "
    "file or directory containing shepherd-recordings"
)
@click.argument("in_data", type=click.Path(exists=True, resolve_path=True))
@click.option(
    "--ds-factor",
    "-f",
    default=None,
    type=click.FLOAT,
    help="Downsample-Factor, if one specific value is wanted",
)
@click.option(
    "--sample-rate",
    "-r",
    type=click.INT,
    help="Alternative Input to determine a downsample-factor (Choose One)",
)
@click.option(
    "--start",
    "-s",
    default=None,
    type=click.FLOAT,
    help="Start-point in seconds, will be 0 if omitted",
)
@click.option(
    "--end",
    "-e",
    default=None,
    type=click.FLOAT,
    help="End-point in seconds, will be maximum if omitted",
)
@click.option(
    "--recurse",
    "-R",
    is_flag=True,
    help="Also consider files in sub-folders",
)
def downsample(
    in_data: Path,
    ds_factor: float | None,
    sample_rate: int | None,
    start: float | None,
    end: float | None,
    *,
    recurse: bool = False,
) -> None:
    """Create an array of down-sampled files from file or dir containing shepherd-recordings."""
    files = path_to_flist(in_data, recurse=recurse)
    verbose_level = get_verbose_level()
    for file in files:
        file_factor = ds_factor
        try:
            with Reader(file, verbose=verbose_level > 2) as shpr:
                if file_factor is None and sample_rate is not None and sample_rate >= 1:
                    file_factor = shpr.samplerate_sps / sample_rate

                if isinstance(file_factor, (float, int)) and file_factor >= 1:
                    ds_list = [file_factor]
                else:
                    ds_list = [5, 25, 100, 500, 2_500, 10_000, 50_000, 250_000, 1_000_000]

                for factor_ in ds_list:
                    path_file = shpr.cut_and_downsample_to_file(start, end, factor_)
                    logger.info("Created %s", path_file.name)
        except (TypeError, ValueError):
            logger.exception("ERROR: Will skip file. It caused an exception.")


@cli.command(short_help="Plots IV-trace from file or directory containing shepherd-recordings")
@click.argument("in_data", type=click.Path(exists=True, resolve_path=True))
@click.option(
    "--start",
    "-s",
    default=None,
    type=click.FLOAT,
    help="Start-point in seconds, will be 0 if omitted",
)
@click.option(
    "--end",
    "-e",
    default=None,
    type=click.FLOAT,
    help="End-point in seconds, will be maximum if omitted",
)
@click.option(
    "--width",
    "-w",
    default=20,
    type=click.INT,
    help="Width-Dimension of resulting plot",
)
@click.option(
    "--height",
    "-h",
    default=10,
    type=click.INT,
    help="Height-Dimension of resulting plot",
)
@click.option(
    "--multiplot",
    "-m",
    is_flag=True,
    help="Plot all files (in directory) into one Multiplot",
)
@click.option(
    "--only-power",
    "-p",
    is_flag=True,
    help="Plot only power instead of voltage, current & power",
)
@click.option(
    "--recurse",
    "-R",
    is_flag=True,
    help="Also consider files in sub-folders",
)
@click.option(
    "--show-gui",
    "-g",
    is_flag=True,
    help="Open PyPlot-Window, which allows basic zoom & pan (in addition to plotting to file).",
)
# TODO: allow SVG-output
# TODO: allow opt-harvest iv-samples
def plot(
    in_data: Path,
    start: float | None,
    end: float | None,
    width: int,
    height: int,
    *,
    multiplot: bool,
    only_power: bool,
    recurse: bool = False,
    show_gui: bool = False,
) -> None:
    """Plot IV-trace from file or directory containing shepherd-recordings."""
    files = path_to_flist(in_data, recurse=recurse)
    verbose_level = get_verbose_level()
    multiplot = multiplot and len(files) > 1
    data = []
    for file in files:
        logger.info("Generating plot for '%s' ...", file.name)
        try:
            with Reader(file, verbose=verbose_level > 2) as shpr:
                if multiplot:
                    date = shpr.generate_plot_data(start, end, relative_timestamp=True)
                    if date is None:
                        continue
                    data.append(date)
                else:
                    shpr.plot_to_file(
                        start, end, width, height, only_pwr=only_power, show_gui=show_gui
                    )
        except TypeError:
            logger.exception("ERROR: Will skip file. It caused an exception.")
    if multiplot:
        logger.info("Got %d datasets to plot", len(data))
        mpl_path = Reader.multiplot_to_file(
            data, in_data, width, height, only_pwr=only_power, show_gui=show_gui
        )
        if mpl_path:
            logger.info("Plot generated and saved to '%s'", mpl_path.name)
        else:
            logger.info("Plot not generated, path was already in use.")


@cli.command(
    short_help="Converts Energy-Environments to optimized harvesting-format for the testbed"
)
@click.argument("in_data", type=click.Path(exists=True, resolve_path=True))
@click.option("--recurse", "-R", is_flag=True, help="Also consider files in sub-folders")
@click.option("--force", "-f", is_flag=True, help="Overwrite all output-files")
def convert_harvest(in_data: Path, *, recurse: bool = False, force: bool = False) -> None:
    """Validate a file or directory containing shepherd-recordings."""
    from shepherd_core.hrv_format import Writer as HrvWriter  # ruff: ignore[import-outside-top-level]
    from tqdm import tqdm  # ruff: ignore[import-outside-top-level]

    files = path_to_flist(in_data, recurse=recurse)

    had_error = False
    for file in files:
        file_out = file.with_suffix(".hrv5")
        if file_out.exists():
            if force:
                file_out.unlink()
            else:
                logger.info("Skipping '%s' as it already exists.", file_out.name)
                continue

        logger.info("Converting '%s' ...", file.name)
        try:
            with Reader(file, verbose=True) as shpr:
                dtype = shpr.get_datatype()
                wsamp = shpr.get_window_samples()
                with HrvWriter(
                    file_out, datatype=dtype, window_samples=wsamp, verbose=True
                ) as hrvw:
                    gen_data = tqdm(
                        shpr.read(omit_timestamps=True),
                        total=shpr.chunks_n,
                        desc="Chunk",
                        leave=False,
                        mininterval=1,
                    )
                    for _, v_, c_ in gen_data:
                        hrvw.append_iv_data_si(voltage=v_, current=c_)
        except (TypeError, ValueError) as xpt:
            logger.warning("ERROR during conversion: %s", xpt)
            continue
    sys.exit(int(had_error))


if __name__ == "__main__":
    logger.info("This File should not be executed like this ...")
    cli()
