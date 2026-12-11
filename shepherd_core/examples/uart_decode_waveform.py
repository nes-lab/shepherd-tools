"""Demonstrates decoding of a sampled waveform to UART-symbols."""

from pathlib import Path
from timeit import timeit

from shepherd_core.decoder_waveform import Uart
from shepherd_core.logger import log

# file captured with logic analyzer, 15.5k events (2700 symbols, 61 lines)
trace = Path(__file__).parent / "uart_raw2.csv"
uwd = Uart.from_file(trace)
res = uwd.decode()

sym = res.get_symbols()
lne = res.get_lines()
txt = res.get_text()
log.info(txt)

do_analysis = False
if do_analysis:
    l0 = timeit("uwd = Uart.from_file(trace)", globals=globals(), number=1000)
    l1 = timeit("res = uwd.decode()", globals=globals(), number=100)
    l2 = timeit("res.get_symbols()", globals=globals(), number=1000)
    l3 = timeit("res.get_lines()", globals=globals(), number=1000)
    l4 = timeit("res.get_text()", globals=globals(), number=1000)
    print("t_init\t", l0)
    print("t_deco\t", l1 * 10)
    print("t_symb\t", l2)
    print("t_line\t", l3)
    print("t_text\t", l4)
    # Results:
    # t_init  5.8   [ms/run]
    # t_symb  70.4  [!!!!!]
    # t_line  3.9
    # t_text  0.1
