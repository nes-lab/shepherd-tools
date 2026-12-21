from pathlib import Path

import numpy as np
import pytest
from shepherd_core.decoder_waveform import Uart


@pytest.fixture
def example_path() -> Path:
    return Path(__file__).resolve().parent.parent.parent / "examples"


def test_decode_uart(example_path: Path) -> None:
    uwd = Uart.from_file(example_path / "uart_raw2.csv")
    res = uwd.decode()
    _ = res.get_symbols()
    _ = res.get_lines()
    _ = res.get_text()


def _uart_waveform(
    text: str, baud: float, skew_bit: float, jitter_bit: float, seed: int = 1
) -> np.ndarray:
    """Synthetic 8N1 edge events with rising edges delayed by skew_bit (slow rise).

    Gaussian per-edge jitter; edges are redrawn when they would come closer than
    0.1 bit to their predecessor (physical edges can not swap order).
    """
    rng = np.random.default_rng(seed)
    levels = [1] * 20
    for char in text.encode():
        levels += [0] + [(char >> i) & 1 for i in range(8)] + [1, 1]
    levels += [1] * 20
    lv = np.array(levels, dtype=np.int8)
    idx = np.flatnonzero(np.diff(lv)) + 1
    val = lv[idx]
    ideal = idx + np.where(val == 1, skew_bit, 0.0)
    jitter = rng.normal(0, jitter_bit, len(ideal))
    for _ in range(100):
        bad = np.flatnonzero(np.diff(ideal + jitter) < 0.1)
        if len(bad) == 0:
            break
        jitter[bad] = rng.normal(0, jitter_bit, len(bad))
    ts = (ideal + jitter) * 1e9 / baud + 1e6
    ts = np.concatenate([[0.0], ts])
    val = np.concatenate([[1], val])
    return np.column_stack([np.rint(ts), val]).astype(np.int64)


TEXT = "The quick brown fox jumps over the lazy dog 0123456789.\n" * 20


@pytest.mark.parametrize(("baud", "skew_bit"), [(2e6, 0.45), (2e6, -0.45), (3e6, 0.4)])
@pytest.mark.parametrize("baud_hint", [True, False])
def test_decode_uart_asymmetric_edges(baud: float, skew_bit: float, *, baud_hint: bool) -> None:
    events = _uart_waveform(TEXT, baud, skew_bit, jitter_bit=0.1)
    hint = baud if baud_hint else None
    skew_ns = skew_bit * 1e9 / baud

    res = Uart(events, baud_rate=hint).decode()  # default: estimate skew
    assert res.text == TEXT
    assert res.edge_skew_ns == pytest.approx(skew_ns, abs=0.02 * 1e9 / baud)
    assert res.baud_rate == pytest.approx(baud, rel=1e-3)

    res = Uart(events, baud_rate=hint, edge_skew_ns=skew_ns).decode()  # given skew
    assert res.text == TEXT

    res = Uart(events, baud_rate=hint, edge_skew_ns=0).decode()  # legacy, uncompensated
    assert res.text != TEXT


def test_decode_uart_symmetric_edges_unchanged() -> None:
    events = _uart_waveform(TEXT, 921_600, skew_bit=0.0, jitter_bit=0.1)
    res_auto = Uart(events).decode()
    res_off = Uart(events, edge_skew_ns=0).decode()
    assert res_auto.text == res_off.text == TEXT
    assert abs(res_auto.edge_skew_ns) < 0.02 * 1e9 / 921_600


def test_decode_uart_with_recorder_dropouts() -> None:
    """Lost blocks of edges (recorder buffer overrun) leave long LOW phases.

    They must neither flip the polarity detection (more long LOW than HIGH phases)
    nor keep the framing misaligned once the stream resumes mid-frame.
    """
    lines = "".join(f"line {i:04d}: The quick brown fox jumps.\n" for i in range(300))
    events = _uart_waveform(lines, 1e6, skew_bit=0.0, jitter_bit=0.08)
    drop_at = [1500, 4000, 6500, 9000, 11500]
    keep = np.ones(len(events), dtype=bool)
    for i in drop_at:
        i0 = i + np.flatnonzero(events[i:, 1] == 0)[0]  # last kept edge is falling -> LOW gap
        i1 = i0 + 300 + np.flatnonzero(events[i0 + 300 :, 1] == 1)[0]  # resume with rising
        keep[i0 + 1 : i1] = False
    events = events[keep]

    uart = Uart(events, baud_rate=1e6)
    res = uart.decode()
    assert not uart.inversion
    assert uart.resyncs == len(drop_at)
    assert res.frame_error.sum() <= len(drop_at) + 1

    decoded = res.text.split("\n")
    intact = [line + "\n" for line in decoded[:-1] if line + "\n" in lines]
    # every dropout destroys at most the two lines it touches
    assert len(intact) >= len(decoded) - 1 - 2 * len(drop_at)
    assert len(intact) > 200
