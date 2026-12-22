"""Access-Class for an optimized file-format.

This is only needed internally by the testbed.
It directly precomputes the memory-layout between userspace & PRU.

TODO:
- prototype to explore performance-gains
- static envs are smaller than core-format (1/5) BUT real world almost doubles??
    -> useless for testbed-use
"""

from .reader import Reader
from .writer import Writer

__all__ = ["Reader", "Writer"]
