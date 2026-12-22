"""UART - Decoder.

Features:

- 1 bit Start (LOW)
- 1 .. **8** .. 64 bit data-frame
- **1**, 1.5, 2 bit stop (HIGH) - don't care?
- **no**, even, odd parity bit (there are more, see sigrok-link) - TODO
- **LSB** / MSB first - detectable with dict-compare - TODO
- **no** inversion

Missing:

- detect bitOrder
- detect dataframe length
- detect parity

More Info:

https://en.wikipedia.org/wiki/Universal_asynchronous_receiver-transmitter
https://sigrok.org/wiki/Protocol_decoder:Uart

"""

from enum import StrEnum
from pathlib import Path

import numpy as np
from typing_extensions import deprecated

from shepherd_core.logger import log


class Parity(StrEnum):
    """Options for parity-property of UART data-frame."""

    no = "no"
    even = "odd"
    odd = "even"


class BitOrder(StrEnum):
    """Options for bit-order-property of UART data-frame."""

    msb = msb_first = "msb"
    lsb = lsb_first = "lsb"


@deprecated("Not robust enough for testbed-recordings > 115 kbaud.")
class Uart:
    """Specialized UART decoder."""

    TRYOUT_SIZE: int = 10_000  # speedup for large datasets

    def __init__(
        self,
        content: Path | np.ndarray,
        *,
        ts_is_nanoseconds: bool = False,
        baud_rate: int | None = None,
        frame_length: int | None = 8,
        inversion: bool | None = None,
        parity: Parity | None = Parity.no,
        bit_order: BitOrder | None = BitOrder.lsb_first,
        delimiter: str = ",",
    ) -> None:
        """Provide a file with two columns: TS & Signal.

        Constraints:
        - timestamp -> seconds with fraction
        - signal -> can be analog or digital

        Note: class-parameters that are None (above) get auto-detected
          (some detectors still missing).
        """
        if isinstance(content, Path):
            content: np.ndarray = np.loadtxt(content.as_posix(), delimiter=delimiter, skiprows=1)
            # TODO: if float fails load as str -
            #  cast first col as np.datetime64 with ns-resolution, convert to delta

        # verify table
        if content.shape[1] != 2:
            raise TypeError("Input should have 2 rows -> (comma-separated) timestamp & value")
        if len(content) < 16:
            raise TypeError("Input is too short (under 16 state-changes)")
        # verify timestamps, chunked to avoid trouble with large dsets
        chunk_size = 10**7
        event_size = len(content)
        for start2_offset in range(0, event_size, chunk_size):
            # goal: [1:] - [:-1] but with the right boundary-value included
            end1_offset = min(event_size, start2_offset + chunk_size + 1)
            end2_offset = max(start2_offset, end1_offset - 1)
            start1_offset = end1_offset - end2_offset + start2_offset
            time_steps = (
                content[start1_offset:end1_offset, 0] - content[start2_offset:end2_offset, 0]
            )
            if any(time_steps < 0):
                pos_negative = np.where(time_steps < 0)[0][:6]
                msg = (
                    f"Timestamps are not continuous. Examples:"
                    f"\n\tindex  {pos_negative + start2_offset}"
                    f"\n\tstep   {time_steps[pos_negative]}"
                    f"\n\ttstamp {content[pos_negative, 0] - content[0, 0]}"
                )
                raise TypeError(msg)

        # prepare samples & process params (order is important)
        if ts_is_nanoseconds:  # 8.0 < math.log10(content[8, 0]) < 10.0
            self.events_ts_ns = content[:, 0].astype(np.uint64)
        else:
            self.events_ts_ns = (1e9 * content[:, 0]).astype(np.uint64)

        self.events_val = self._convert_analog2digital(content)
        self._filter_redundant_states()
        if len(self.events_val) < 16:
            raise TypeError("Too few valid signal transitions")

        self.baud_rate: int = (
            baud_rate if baud_rate is not None else self.detect_baud_rate(verbose=True)
        )
        self.tick_ns: float = 1e9 / max(1, self.baud_rate)

        if baud_rate is None:
            log.info("Baud rate was detected as: %d", self.baud_rate)

        self._add_duration()

        self.inversion: bool = inversion if inversion is not None else self.detect_inversion()
        self.half_stop: bool = self.detect_half_stop()  # not needed ATM

        # TODO: add detectors
        self.parity: Parity = parity if parity is not None else Parity.no
        self.bit_order: BitOrder = bit_order if bit_order is not None else BitOrder.lsb_first
        self.frame_length: int = frame_length if frame_length is not None else 8

        if not (0 < self.frame_length <= 64):
            raise ValueError("Dataframe length is out of bound (0, 64]")
        if self.parity != Parity.no:
            raise ValueError("Parities beside 'no' are not supported ATM")
        if self.bit_order != BitOrder.lsb_first:
            raise ValueError("Only bit-order LSB-first is supported ATM")

        if self.inversion:
            log.debug("inversion was detected / issued -> will invert signal")
            self.events_val = ~self.events_val
        if self.detect_inversion():
            log.error("Signal still inverted?!? Check parameters and input")

        # results
        self.events_symbols: np.ndarray | None = None
        self.events_lines: np.ndarray | None = None
        self.text: str | None = None

    @staticmethod
    def _convert_analog2digital(events: np.ndarray, *, invert: bool = False) -> np.ndarray:
        """Divide dimension in two, divided by mean-value."""
        data = events[:, 1]
        mean = np.mean(data)
        if invert:
            return (data <= mean).astype(np.bool)

        return (data >= mean).astype(np.bool)

    def _filter_redundant_states(self) -> None:
        """Sum of two sequential states is always 1 (True + False) if alternating."""
        data_0 = self.events_val
        data_1 = np.concatenate([[not data_0[0]], data_0[:-1]])
        data_f = data_0 + data_1
        self.events_val = self.events_val[data_f == 1]
        self.events_ts_ns = self.events_ts_ns[data_f == 1]
        if hasattr(self, "events_dur_ns"):
            raise RuntimeError("This should have been only called before duration was calculated")
        if len(data_0) > len(self.events_val):
            log.debug(
                "filtered out %d/%d events (redundant)",
                len(data_0) - len(self.events_val),
                len(data_0),
            )

    def _add_duration(self) -> None:
        """Calculate third column -> duration of state in [baud-ticks]."""
        if hasattr(self, "events_dur_ns"):
            log.warning("Tried to add state-duration, but it seems already present")
            return
        if not hasattr(self, "tick_ns"):
            raise ValueError("Make sure that baud-rate was calculated before running add_dur()")
        self.events_dur_ns = (self.events_ts_ns[1:] - self.events_ts_ns[:-1]).astype(np.uint64)
        self.events_dur_ticks = self.events_dur_ns.astype(np.float32) / self.tick_ns
        # remove last sample to make all evens same length
        self.events_ts_ns = self.events_ts_ns[:-1]
        self.events_val = self.events_val[:-1]

    def detect_inversion(self) -> bool:
        """Analyze bit-state during long pauses (unchanged states).

        - pause should be HIGH for non-inverted mode (default)
        - assumes maximum frame size of 64 bit + x for safety
        """
        for frame_size in (64, 32, 16, 8):
            pauses = self.events_dur_ticks[: self.TRYOUT_SIZE] >= frame_size + 1
            states_1 = self.events_val[: self.TRYOUT_SIZE]
            pause_states = states_1[pauses]
            mean_state: float = pause_states.mean()
            if 0.1 < mean_state < 0.9:
                continue
            return mean_state < 0.5
        log.error("Inversion could not be detected in pause-sections")
        return False  # default fallback

    def detect_baud_rate(self, *, verbose: bool = False) -> int:
        """Analyze the smallest step."""
        events_ts = self.events_ts_ns[: self.TRYOUT_SIZE]
        dur_steps = events_ts[1:] - events_ts[:-1]
        def_step = np.percentile(dur_steps[dur_steps > 0], 10)
        for _ in range(10):
            mean_ticks: float = dur_steps[
                (dur_steps >= 0.6 * def_step) & (dur_steps <= 1.2 * def_step)
            ].mean()
            if verbose:
                log.info(
                    "Baud-Guesser: 10th percentile = %d, window = [%d, %d], got mean/final = %d",
                    round(1e9 / def_step),
                    round(1e9 / (0.6 * def_step)),
                    round(1e9 / (1.2 * def_step)),
                    round(1e9 / mean_ticks),
                )
            def_step = mean_ticks
        return round(1e9 / mean_ticks)

    def detect_half_stop(self) -> bool:
        """Look into the spacing between time-steps to determine use of half stop."""
        durs_tick = self.events_dur_ticks[: self.TRYOUT_SIZE]  # speedup for large datasets
        return np.sum((durs_tick > 1.333) & (durs_tick < 1.667)) > 0
        # TODO: should be at least 1/8 ... 1/32 of len

    def detect_dataframe_length(self) -> int:
        """Try to determine length of dataframe.

        Algo will look for longest pauses & accumulate steps until
        a state with uneven step-size is found.
        """
        raise NotImplementedError

    def get_symbols(self, *, force_redo: bool = False) -> np.ndarray:
        """Extract symbols from events.

        Ways to detect EOF:
        - long pause on HIGH
        - off_tick pause on high
        - bit_pos > max

        # TODO:
            - slowest FN -> speedup with numba or parallelization?
            - dset could be divided (long pauses) and threaded for speedup.
        """
        if force_redo:
            self.events_symbols = None
        if self.events_symbols is not None:
            return self.events_symbols

        pos_df: int | None = None
        symbol: int = 0
        t_start: float | None = None
        content: list = []
        event_size: int = min(
            len(self.events_ts_ns), len(self.events_val), len(self.events_dur_ticks)
        )

        for index_ in range(event_size):
            value = self.events_val[index_]
            steps = self.events_dur_ticks[index_]
            if steps > self.frame_length:
                if value:
                    # long pause on High -> reset frame
                    if pos_df is not None:
                        content.append([t_start, chr(symbol)])
                        t_start = None
                        symbol = 0
                    pos_df = None
                else:
                    log.debug("Error - Long pause - but SigLow (@%d)", self.events_ts_ns[index_])
                continue
            if pos_df is None and value == 0:
                # Start of frame (first low after pause / EOF)
                pos_df = 0
                steps -= 1
                t_start = self.events_ts_ns[index_]
            if pos_df is not None:
                if round(steps) >= 1 and value:
                    chunk = min(steps, self.frame_length - pos_df - 1)
                    lshift = min(pos_df, self.frame_length - 1)
                    symbol += (2 ** round(chunk) - 1) << lshift
                pos_df = max(0, pos_df + round(steps))
                off_tick = abs(steps - round(steps)) > 0.1
                if pos_df >= self.frame_length or (off_tick and value):
                    # end of frame -> reset
                    if pos_df is not None:
                        content.append((t_start, chr(symbol)))
                        t_start = None
                        symbol = 0
                    pos_df = None
                    if off_tick and value == 0:
                        log.debug(
                            "Error - Off-sized step - but SigLow (@%d)", self.events_ts_ns[index_]
                        )
        self.events_symbols = np.concatenate(content).reshape((len(content), 2))
        # TODO: numpy is converting timestamp to string -> must be added as tuple (ts, symbol)
        # symbol_events[:, 0] = symbol_events[:, 0].astype(float)  # ruff: ignore[commented-out-code]
        # ⤷ does not work
        return self.events_symbols

    def get_lines(self, *, force_redo: bool = False) -> np.ndarray:
        r"""Timestamped symbols to line, cut at \r, \r\n or \n."""
        if force_redo:
            self.events_lines = None
        if self.events_lines is not None:
            return self.events_lines
        if self.events_symbols is None:
            self.get_symbols()

        content = []
        semi_stop = False
        t_start = None
        line = ""
        for time, symbol in self.events_symbols:
            if symbol == "\n" or semi_stop:
                if symbol == "\n":
                    line += symbol
                content.append((t_start, line))
                semi_stop = False
                t_start = None
                line = ""
                if not semi_stop:
                    continue
            if symbol == "\r":
                semi_stop = True

            if t_start is None:
                t_start = time
            line += symbol
        self.events_lines = np.concatenate(content).reshape((len(content), 2))
        return self.events_lines

    def get_text(self, *, force_redo: bool = False) -> str:
        """Remove timestamps and just return the whole string."""
        if force_redo:
            self.text = None
        if self.text is not None:
            return self.text
        if self.events_lines is None:
            self.get_lines()
        self.text = "".join(self.events_lines[:, 1])
        return self.text
