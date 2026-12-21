"""Robust UART decoder for event-based (edge-timestamped) GPIO recordings.

Why a new decoder?
------------------
At high baud rates (>= 230 kbaud) the recorded edge timestamps carry a jitter of
roughly +-300 ns per edge (sampling loop of the PRU). At 921.6 kbaud this is
~30 % of a bit. The old decoder fails for three reasons:

1. baud detection is skewed due to wrong assumptions & math-model
2. every state-duration is rounded on its own and errors accumulate,
3. a frame is aborted whenever a duration is "off-tick" by > 0.1 bit.

This decoder instead

1. estimates the bit period with a least-squares fit over *all* durations
   (multi-bit durations average the jitter out, the fit is ~0.01 % exact),
2. places every edge on a bit grid relative to a locally averaged clock phase
   (circular mean over neighboring edges = non-causal PLL), so a single edge may
   deviate up to ~0.5 bit without causing an error,
3. reconstructs the sampled bit stream and frames it like a real UART
   (start bit -> N data bits -> stop bit, resync on next falling edge),
   while flagging framing errors instead of silently producing garbage,
4. compensates asymmetric edges: rising and falling edges have different
   slew rates, so with a fixed logic threshold one edge type is detected
   systematically later. LOW phases then measure ``k*T + skew`` and HIGH phases
   ``k*T - skew``. The skew is estimated as half the difference of the circular
   mean residuals of LOW- and HIGH-durations (circular mean = robust against
   the large per-edge jitter) and subtracted from every rising edge
   (falling edges stay the time-reference, they mark the start bits).
   Without compensation every edge loses ``|skew| / 2`` of its 0.5-bit margin.

Assumptions: 8N1-style frames (data length configurable, no parity), LSB first,
idle = HIGH (non-inverted; inversion is detected automatically).
Everything is vectorized with numpy, only the frame chain needs a light loop.

Features for the Future (TODO)

- improve memory footprint for large datasets by chunking

"""

from dataclasses import dataclass
from pathlib import Path
from typing import Self

import numpy as np

from shepherd_core.logger import log


@dataclass
class UartResult:
    """Decoded output of UART."""

    baud_rate: float
    bit_ns: float
    ts_ns: np.ndarray  # timestamp of start-bit (falling edge) per symbol
    symbols: np.ndarray  # uint8 / uint64 data per symbol
    frame_error: np.ndarray  # bool, stop bit was LOW
    edge_margin: np.ndarray  # per edge: |distance to grid| in bits (0 = perfect, 0.5 = ambiguous)
    edge_skew_ns: float = 0.0  # delay of rising vs. falling edges that was compensated

    @property
    def text(self) -> str:
        return bytes(self.symbols.astype(np.uint8)).decode("latin-1")

    def get_text(self) -> str:
        """Compatibility-function."""
        return self.text

    def get_lines(self) -> list[tuple[int, str]]:
        r"""Timestamped lines, cut after \n."""
        txt = self.text
        out: list[tuple[int, str]] = []
        start = 0
        while start < len(txt):
            end = txt.find("\n", start)
            end = len(txt) if end < 0 else end + 1
            out.append((int(self.ts_ns[start]), txt[start:end]))
            start = end
        return out

    def get_symbols(self) -> list[tuple[int, str]]:
        """Timestamped individual symbols."""
        txt = self.text
        out: list[tuple[int, str]] = []
        for index_, symbol in enumerate(txt):
            out.append((int(self.ts_ns[index_]), symbol))
        return out

    def validate(self) -> None:
        frame_errors = self.frame_error.sum()
        if frame_errors > 1:
            log.warning(
                f"Uart-Decoder noticed {frame_errors} framing errors "
                "(to be expected at start & end)"
            )
        edge_margin = self.edge_margin.max()
        if edge_margin > 0.495:
            log.warning(
                f"Uart-Decoder noticed a max distance to grid of {edge_margin:.3f} bit "
                "(~0.5 bit causes faulty decoding) -> try to reduce baud-rate"
            )

    def print_statistic(self, name: str) -> None:
        log.info(
            f"{name}: baud={self.baud_rate:.0f} (bit {self.bit_ns:.2f} ns), "
            f"{len(self.symbols)} symbols, {int(self.frame_error.sum())} framing errors, "
            f"worst edge margin {self.edge_margin.max():.3f} bit, "
            f"edge skew {self.edge_skew_ns:.1f} ns"
        )


class Uart:
    """Decode UART from edge events (timestamp in ns, logic value)."""

    def __init__(
        self,
        events: np.ndarray,
        *,
        baud_rate: float | None = None,
        frame_length: int = 8,
        stop_bits: float = 1,
        inversion: bool | None = None,
        idle_bits: float = 12.0,
        phase_window: int = 64,
        refine_baud: bool = True,
        edge_skew_ns: float | None = None,
    ) -> None:
        """Prepare data to be processed as UART.

        :param events: Nx2 array, col0 = timestamp [ns], col1 = level (bool / 0 / 1)
        :param baud_rate: nominal baud rate (hint); None -> auto-detect
        :param frame_length: data bits per frame
        :param stop_bits: number of stop bits (only used for framing distance)
        :param inversion: None -> auto-detect via idle-level
        :param idle_bits: constant-level time [bits] that splits the stream into bursts
        :param phase_window: edges used for local clock-phase averaging (PLL bandwidth)
        :param refine_baud: fit the bit period to the data (recommended, MCUs are off-nominal)
        :param edge_skew_ns: delay [ns] of rising edges relative to falling edges
            (physical levels, before inversion) caused by asymmetric slew rates.
            None -> estimate from the data, 0 -> no compensation (legacy behavior),
            value -> use as given. Rising edges get shifted by -edge_skew_ns.
        """
        if events.shape[1] != 2:
            raise TypeError(
                "Input should have 2 rows -> (comma-separated) timestamp [ns] & bit-value"
            )
        ts = np.asarray(events[:, 0]).astype(np.int64)
        val = np.asarray(events[:, 1]).astype(bool)
        # keep only real transitions
        keep = np.concatenate([[True], val[1:] != val[:-1]])
        self.ts = ts[keep]
        self.val = val[keep]
        if len(self.ts) < 32:
            raise ValueError("Too few signal transitions to decode")
        if np.any(np.diff(self.ts) < 0):
            raise ValueError("Timestamps are not monotonic")

        self.frame_length = frame_length
        self.stop_bits = stop_bits
        self.idle_bits = idle_bits
        self.phase_window = phase_window

        dur_ns = np.diff(self.ts).astype(np.float64)
        self.bit_ns = self.detect_bit_period(dur_ns, baud_rate, refine=refine_baud)

        self.edge_skew_ns = 0.0
        if edge_skew_ns != 0:
            if edge_skew_ns is None:
                self.edge_skew_ns = self.estimate_edge_skew(dur_ns, self.val)
            else:
                self.edge_skew_ns = float(edge_skew_ns)
            self.ts = self.compensate_edge_skew(self.ts, self.val, self.edge_skew_ns)
            dur_ns = np.diff(self.ts).astype(np.float64)
        self.inversion = self.detect_inversion(dur_ns) if inversion is None else inversion
        if self.inversion:
            self.val = ~self.val

    # ------------------------------------------------------------------ detection

    def detect_bit_period(
        self,
        dur_ns: np.ndarray,
        baud_hint: float | None,
        *,
        refine: bool = True,
    ) -> float:
        """Least-squares bit period: T = sum(d) / sum(round(d/T)), iterated.

        Long durations dominate the fit, so per-edge jitter averages out.
        """
        sample = dur_ns[:2_000_000]
        # combine edge intervals of LOW & HIGH phase -> is free of edge-skew
        sample = sample[:-1] + sample[1:]
        min_bits = 2

        bit = (
            1e9 / baud_hint
            if baud_hint is not None
            else self._coarse_bit_period(sample, min_bits=min_bits)
        )
        if not refine:
            return bit
        for _ in range(20):
            use = sample[
                (sample > (min_bits - 0.5) * bit)
                & (sample < (self.frame_length + min_bits + 0.5) * bit)
            ]
            k = np.rint(use / bit)
            bit_new = use.sum() / k.sum()
            if abs(bit_new - bit) < 1e-4:
                bit = bit_new
                break
            bit = bit_new
        return float(bit)

    def estimate_edge_skew(self, dur_ns: np.ndarray, val: np.ndarray) -> float:
        """Delay [ns] of rising edges relative to falling edges (physical levels).

        LOW phase (falling -> rising edge) measures ``k*T + skew``,
        HIGH phase (rising -> falling edge) measures ``k*T - skew``.
        The circular mean of ``duration mod T`` per phase type is insensitive to
        wrap-around of jittered durations; a small error of T shifts both
        means alike and cancels in the difference.
        Unambiguous for ``|skew| < T/2``.
        """
        dur_ns = np.asarray(dur_ns, dtype=np.float64)[:2_000_000]
        level = np.asarray(val[:-1], dtype=bool)[: len(dur_ns)]  # level during each duration
        inside = dur_ns < (self.frame_length + 1.5) * self.bit_ns  # skip idle phases
        z = np.exp(2j * np.pi * dur_ns / self.bit_ns)
        z_low = z[inside & ~level]
        z_high = z[inside & level]
        if len(z_low) < 16 or len(z_high) < 16:
            return 0.0
        res_low = np.angle(z_low.mean()) / (2 * np.pi) * self.bit_ns
        res_high = np.angle(z_high.mean()) / (2 * np.pi) * self.bit_ns
        return float((res_low - res_high) / 2)

    @staticmethod
    def compensate_edge_skew(ts: np.ndarray, val: np.ndarray, skew_ns: float) -> np.ndarray:
        """Shift rising edges (physical level) by -skew; falling edges are the reference."""
        shift = round(skew_ns)
        if shift == 0:
            return ts
        out = ts - np.where(np.asarray(val, dtype=bool), shift, 0)
        # a shift beyond a neighboring edge (pulse shorter than skew) must not reorder events
        return np.maximum.accumulate(out)

    def _coarse_bit_period(self, dur_ns: np.ndarray, min_bits: int = 1) -> float:
        """Comb search: largest period for which durations are integer multiples."""
        d = dur_ns[(dur_ns > 0)][:200_000]
        p05 = np.percentile(d, 5) / min_bits
        candidates = np.linspace(0.7 * p05, 2.0 * p05, 600)
        errors = []
        for c in candidates:
            sel = d[d < (self.frame_length + min_bits + 1) * c]
            x = sel / c
            errors.append(np.mean(np.abs(x - np.rint(x))) if len(sel) > 100 else 1.0)
        errors = np.asarray(errors)
        # subharmonics (c/2, c/3) fit equally well -> take the largest good candidate
        good = candidates[errors <= errors.min() + 0.02]
        return float(good.max())

    def detect_inversion(self, dur_ns: np.ndarray, sample_size: int = 100_000) -> bool:
        """Trial-decode a sample with both polarities, keep the one with fewer framing errors.

        The idle-level vote (long pauses must be HIGH) is fooled by recorder
        dropouts: a lost block of GPIO samples shows up as a long phase at an
        arbitrary level. With wrong polarity the stop bit is data dependent,
        so ~50 % of frames fail - that is a much clearer signal.
        """
        n = min(len(self.ts), sample_size)
        if n >= 64:
            events = np.column_stack([self.ts[:n], self.val[:n]])
            errors = []
            for inv in (False, True):
                try:
                    res = Uart(
                        events,
                        baud_rate=self.baud_rate,
                        refine_baud=False,
                        frame_length=self.frame_length,
                        stop_bits=self.stop_bits,
                        inversion=inv,
                        idle_bits=self.idle_bits,
                        phase_window=self.phase_window,
                        edge_skew_ns=0,  # self.ts is already compensated
                    ).decode()
                    errors.append(float(res.frame_error.mean()))
                except (ValueError, RuntimeError):
                    errors.append(1.0)
            if abs(errors[0] - errors[1]) > 0.05:
                return errors[1] < errors[0]
        return self._detect_inversion_by_idle(dur_ns)

    def _detect_inversion_by_idle(self, dur_ns: np.ndarray) -> bool:
        """Idle (long pauses) must be HIGH for non-inverted UART."""
        long_ = dur_ns > (self.frame_length + 2) * self.bit_ns
        if long_.sum() == 0:
            # continuous stream: LOW (start bit) follows the stop-bit HIGH -> count runs
            return False
        return float(self.val[:-1][long_].mean()) < 0.5

    @property
    def baud_rate(self) -> float:
        return 1e9 / self.bit_ns

    # ------------------------------------------------------------------ decoding

    def _bit_indices(self) -> tuple[np.ndarray, np.ndarray]:  # ruff: ignore[too-many-locals]
        """Integer bit position of every edge + its grid-margin.

        Positions are continuous across the whole recording; idle gaps are
        resynchronized (new phase reference) so drift does not accumulate.
        """
        dur_ns = np.diff(self.ts)
        # burst boundaries: long phases, HIGH = idle, LOW = break or recorder dropout
        # (lost block of samples) -> resynchronize the clock phase in both cases
        gap = dur_ns > self.idle_bits * self.bit_ns
        burst_id = np.concatenate([[0], np.cumsum(gap)])
        starts = np.flatnonzero(np.concatenate([[True], gap]))
        t_ref = self.ts[starts][burst_id]

        x = (self.ts - t_ref).astype(np.float64) / self.bit_ns  # position in bits since burst start
        # local clock phase: circular mean of fractional part over neighboring edges
        z = np.exp(2j * np.pi * x)
        w = self.phase_window
        cs = np.concatenate([[0], np.cumsum(z)])
        idx = np.arange(len(z))
        lo = np.maximum(idx - w // 2, 0)
        hi = np.minimum(idx + w // 2 + 1, len(z))
        # do not average across burst boundaries
        b_lo = starts[burst_id]
        b_hi = np.append(starts[1:], len(z))[burst_id]
        lo = np.maximum(lo, b_lo)
        hi = np.minimum(hi, b_hi)
        phase = np.angle(cs[hi] - cs[lo])
        # the phase drifts slowly (clock mismatch, PTP corrections of the recorder);
        # unwrap it per burst, otherwise a wrap at +-0.5 bit shifts positions by one bit
        for b0, b1 in zip(starts, np.append(starts[1:], len(z)), strict=True):
            phase[b0:b1] = np.unwrap(phase[b0:b1])
        phase /= 2 * np.pi
        pos = np.rint(x - phase)
        margin = np.abs(x - phase - pos)
        # make positions globally monotonic: offset every burst by its true gap
        burst_off = np.rint((self.ts[starts] - self.ts[0]) / self.bit_ns)
        pos += burst_off[burst_id]
        return pos.astype(np.int64), margin

    def decode(self) -> UartResult:  # ruff: ignore[too-many-locals]
        pos, margin = self._bit_indices()
        val, ts = self.val, self.ts
        if np.any(np.diff(pos) < 0):
            raise RuntimeError("Bit positions not monotonic - clock tracking lost")
        if np.any(np.diff(pos) == 0):
            # several edges within one bit cell -> glitch (pulse < 0.5 bit).
            # keep only the last edge of a group, and only if the group size is odd
            # (even group = pulse(s) that return to the previous level)
            _, first, count = np.unique(pos, return_index=True, return_counts=True)
            last = first + count - 1
            ok = np.zeros(len(pos), dtype=bool)
            ok[last[count % 2 == 1]] = True
            self.glitches = int(len(pos) - ok.sum())
            pos, margin, val, ts = pos[ok], margin[ok], val[ok], ts[ok]
        else:
            self.glitches = 0

        # sampled bit stream (level per bit cell)
        pos -= pos[0]
        tail = int(np.ceil(self.frame_length + 2 + self.stop_bits))
        run = np.diff(np.append(pos, pos[-1] + tail))
        bits = np.repeat(val.astype(np.uint8), run)

        # frame starts: chain over falling edges
        falls = pos[~val]
        # next start bit can follow earliest after the (first) stop bit
        frame_bits = 1 + self.frame_length + 1
        falls = falls[falls + frame_bits <= len(bits)]
        nxt = np.searchsorted(falls, falls + frame_bits, side="left")
        stop_ok = bits[falls + self.frame_length + 1] == 1
        # long LOW phases (break or recorder dropout = lost block of samples):
        # the line resumes mid-frame, so the first falling edge after it is likely a data bit
        dur_low = (np.diff(pos) > self.idle_bits) & ~val[:-1]
        resume = np.searchsorted(falls, pos[1:][dur_low], side="left")
        resync = {
            int(j): self._resync_frame(j, falls, nxt, stop_ok) for j in resume if j < len(falls)
        }
        self.resyncs = len(resync)
        chain = []
        j, n = 0, len(falls)
        nxt_l = nxt.tolist()
        while j < n:
            j = resync.get(j, j)
            chain.append(j)
            j = nxt_l[j]
        start = falls[np.asarray(chain, dtype=np.int64)]

        # extract data bits LSB first
        offs = np.arange(1, self.frame_length + 1)
        data_bits = bits[start[:, None] + offs[None, :]].astype(np.uint64)
        weights = np.uint64(1) << np.arange(self.frame_length, dtype=np.uint64)
        symbols = (data_bits * weights).sum(axis=1)
        stop = bits[start + self.frame_length + 1]
        if self.frame_length <= 8:
            symbols = symbols.astype(np.uint8)

        # timestamp of start bit
        ts_start = ts[0] + np.rint(start * self.bit_ns).astype(np.int64)
        idx_fall = np.searchsorted(pos, start)
        exact = (idx_fall < len(pos)) & (pos[np.minimum(idx_fall, len(pos) - 1)] == start)
        ts_start[exact] = ts[idx_fall[exact]]

        return UartResult(
            baud_rate=self.baud_rate,
            bit_ns=self.bit_ns,
            ts_ns=ts_start,
            symbols=symbols,
            frame_error=stop == 0,
            edge_margin=margin,
            edge_skew_ns=self.edge_skew_ns,
        )

    def _resync_frame(
        self,
        j0: int,
        falls: np.ndarray,
        nxt: np.ndarray,
        stop_ok: np.ndarray,
        lookahead: int = 8,
    ) -> int:
        """Choose the falling edge after j0 that starts a frame, judged by the following frames.

        Candidates lie within one frame after falls[j0]; each is chained for
        `lookahead` frames and the one with the fewest stop-bit errors wins
        (earliest on a tie, so an idle line keeps its first falling edge).
        """
        frame_bits = 1 + self.frame_length + 1
        j_end = int(np.searchsorted(falls, falls[j0] + frame_bits, side="left"))
        best, best_err = j0, lookahead + 1
        for cand in range(j0, max(j_end, j0 + 1)):
            err, k = 0, cand
            for _ in range(lookahead):
                if k >= len(falls):
                    break
                err += int(not stop_ok[k])
                k = int(nxt[k])
            if err < best_err:
                best, best_err = cand, err
        return best

    @classmethod
    def from_shepherd(cls, file: Path, pin_name: str = "uart_Tx") -> Self:
        from shepherd_core import Reader  # ruff: ignore[import-outside-top-level]

        with Reader(file, verbose=False) as shp:
            _, wf = shp.get_gpio_waveforms(name=pin_name).popitem()
        return cls(wf)

    @classmethod
    def from_file(
        cls, file: Path, *, ts_is_nanoseconds: bool = False, delimiter: str = ","
    ) -> Self:
        content: np.ndarray = np.loadtxt(file.as_posix(), delimiter=delimiter, skiprows=1)
        # TODO: if float fails load as str -
        #  cast first col as np.datetime64 with ns-resolution, convert to delta
        if content.shape[1] != 2:
            raise TypeError("Input should have 2 rows -> (comma-separated) timestamp & value")
        if len(content) < 16:
            raise TypeError("Input is too short (under 16 state-changes)")
        if not ts_is_nanoseconds:
            content[:, 0] *= 1e9
        return cls(content)
