"""Generators for Energy-Environments.

These energy environments are used for shepherd and are available on the testbed.
All scripts are reproducible, so users can create exact copies.
It is also possible to increase runtime and node-count for future extensions while
keeping the original timeframes identical.
The scripts offer

- static traces
- stepped voltage-ramps (down, up, alternating) with constant current
- random on-off-pattern with fixed periodic window-length and duty cycle
- on-off-pattern with random on-duration and duty cycle
- synthetic solar IV-surface - based on multivariate random walk

"""
