from pathlib import Path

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
