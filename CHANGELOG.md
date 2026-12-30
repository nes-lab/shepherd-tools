# History of Changes

## v2026.12.5 unreleased

- pin current h5py-libver to v110 (constrained by sheep)

## v2026.12.4

- model.check()
  - has now `full`-parameter that does enable demanding tests (auto-enabled)
  - EProfiles now do a read-tests that accesses the last index of datasets
- model.exists() now also checks if path is a file

## v2026.12.3

### Core-Lib

- content.name can now be up to 60 chars (from 50)
- fix sheep-compat of core-reader & -writer
- add multiprocessing to the slowest model.check() -> to avoid drawbacks it was implemented in .check_mp()
- add verbose mode to model.exists()

### EEnvs

- add eenv-generator for voltage-ramps
- speed up eenv-generators for on-off-markov and multivariate-random-walk
- speed up metadata generators for all eenv-generators and -converters (also add progressbar)

## v2026.12.2

- fix path-format (posix) in eenv fixtures
- add new PathPosix type for models
- regenerate metadata of eenvs & add multiprocessing to the slowest generators

## v2026.12.1

- default compression of recordings was changed from gzip1 to lzf
  - main reason is to fix sync-drift of the observers
  - despite the less effective compression of lzf it tends to run better on the testbed
  - main caveat - lzf is not native for hdf5, but the official lib includes it
  - in the near future the testbed-server will re-compress the files before download to make them fully standard-conform
- establish mnemonic fast-path for expensive energy()-calculation
- speed up energy-calculation of Reader and simulations by using numpy
- speed up timediff-calculation by using numpy
- reduce big-chunk-mode to 5x instead of 10x (default is 10 kSamples)
- improve debug-output of core- & hrv-reader
- reduce update-rate of tqdm-progressbar
- speed up core-tests
- speed up unittest by using parallel processing
- add workaround for known Windows Tcl/matplotlib bug
- speed up GH-workflows
- lots of various small bugfixes regarding wrong results

### Extended EEnvs

The energy environments got extended to 4 h and 40 nodes for future-safety.
At the same time they are now compressed with gzip6 and shuffle.
The bonito-recordings compress from 524 to 179 kbit/s and the synthetic data goes down from 270 to 10 kbit/s.

### New UART-Decoder for GPIO-Recordings

While the UART-logger uses Linux tools on the observer and is therefore bound to max 460 kbaud, this tool can decode higher baud rates from the gpio recordings.
Tests showed it working with 920 kbaud streamed from the [nRF-Benchmark](https://github.com/nes-lab/shepherd-targets/tree/main/firmware/nrf52_benchmark_uart)-firmware.
The decoder will give the user information about the process (see log below).
Framing errors may happen at the beginning & end of a recording due to the decoupled targets.
So this will report 0 to 2 errors - depending on the activity of the target.
If the error count increases (like in the 1 MBaud log below) it is helpful to look at the edge margin.
With an edge margin number close to 0.5 the algorithm can't decode the actual bit-values reliably.
Lowering the bitrate should improve the situation.
Not every framing error results in a wrongly decoded symbol due to nature of UART-frames containing more than the raw data.

```text
tgt_gpio01_uart_Tx: baud=115953 (bit 8624.21 ns), 2780602 symbols, 2 framing errors, worst edge margin 0.245 bit
tgt_gpio01_uart_Tx: baud=231905 (bit 4312.11 ns), 5556546 symbols, 1 framing errors, worst edge margin 0.147 bit
tgt_gpio01_uart_Tx: baud=470631 (bit 2124.81 ns), 10252161 symbols, 2 framing errors, worst edge margin 0.251 bit
tgt_gpio01_uart_Tx: baud=941226 (bit 1062.44 ns), 17354473 symbols, 2 framing errors, worst edge margin 0.496 bit
tgt_gpio01_uart_Tx: baud=999943 (bit 1000.06 ns), 18661559 symbols, 17 framing errors, worst edge margin 0.500 bit
```

### UART-Decoder - Update 1

Improve UART-decoder by estimating the asymmetry in edge-skew.
This helps to increase the error-margin at higher baud rates.

Legacy:

```text
tgt_gpio01_uart_Tx: baud=941226 (bit 1062.44 ns), 17354473 symbols, 2 framing errors, worst edge margin 0.496 bit
tgt_gpio01_uart_Tx: baud=999943 (bit 1000.06 ns), 18661559 symbols, 17 framing errors, worst edge margin 0.500 bit
```

With compensation:

```text
tgt_gpio01_uart_Tx: baud=941286 (bit 1062.38 ns), 17354542 symbols, 1 framing errors, worst edge margin 0.488 bit, edge skew -3.3 ns
tgt_gpio01_uart_Tx: baud=1000136 (bit 999.86 ns), 18661559 symbols, 19 framing errors, worst edge margin 0.498 bit, edge skew -9.7 ns
```

### UART-Decoder - Update 2

Improve UART-decoder by adding a frame-resync and detect polarity by trial decoding.
This helps in some edge-cases at very high data-rates.
In this case data has been dropped several times by the recorder due to high backpressure.

```text
tgt_gpio01_uart_Tx: baud=1000129 (bit 999.87 ns), 18501749 symbols, 12948511 framing errors, worst edge margin 0.500 bit, edge skew -10.0 ns
tgt_gpio01_uart_Tx: baud=1000129 (bit 999.87 ns), 18501751 symbols, 13 framing errors, worst edge margin 0.500 bit, edge skew -10.0 ns
```

## v2026.11.2

- fix TestbedClient()

## v2026.11.1

- reader: add access-check for large files that prints warnings if error is detected (observed on 32bit ArmV7)
- `SystemLogging()`-Model
  - add parameter for sync-threshold (`sync_offset_threshold`) - relax if experiments fail to sync due to high demands
  - allow ignoring irrelevant errors that come from outside of shepherd (`ignore_unrelated_errors`)
- `EnergyEnvironments()`-Model
  - add `.power_mean()`-property for getting mean-power
  - add `.rescale_factor`-parameter to scale up/down the available power
  - add `.time_start_offset`-parameter to begin emulation at later point in EEnv
- user-facing models - add disclaimer for missing SI Units on most model-parameters
- fix conversion of .elf to .hex on newer ubuntu-versions
- uart-decoder is more verbose and helpful in case of errors
- `subprocess.run()` - drop shell-requirement and be more explicit/clean about used outputs
- update tooling

## v2026.10.2

CoreLib

- fix compression-enum (was mixed type)
- allowed samplerates are now: 10, 100, 1000, 10000 (added), 100000 Hz
- make writer more efficient with less group-lookups
- add warning in UART-Logging for 460 kBaud

Warning

The Observer (Beaglebone Green) can handle 460 kBaud over linux-serial, BUT
there is only a 64 byte hardware-buffer that has to be emptied in time
@ 460 kbaud that is ~ 1 ms of data -> most likely data will be lost, without any notice
-> use gpio-tracing & waveform decoding to capture higher baud-rates

Other

- deprecate py310 (it's EOL)
- add rumdl to lint markdown files

## v2026.10.1

- improve conformity of csv-output
- improve robustness and error-reporting of waveform decoder
- improve compressibility of datasets
  - adding `shuffle=True` shrinks the synthetic dataset DOWN to 17.2 % (factor 5.8x)
  - increasing chunk-size from 0.1 s to 1 s shrinks synthetic down to 7.83 % (factor 12.7x)
  - 10 s chunks only reduced another 17 % (down to 6.7 %), but it will increase RAM-usage on sheep substantially
  - bonito compresses from 384 GiB (zenodo) down to 29.1 GiB (was 81.2 GiB)
  - synthetic is now 59.3 GiB (was 758 GiB)
- increased specs of synthetic dataset
  - all variants from 20 to 30 nodes
  - static voltage from 1 h to 4 h
- allow gzip6 for shepherd-files
- increase gzip-compression of synthetic traces to level 6 (gzip6) for smaller timeseries (roughly 2.5x smaller files)
  - bonito compresses to 27.7 GiB (not worth the overhead)
- add reader/writer-prototypes for specialized harvesting-format
  - it directly precomputes the memory-layout between userspace & PRU
  - saves space & computational overhead on testbed

| type \ GiB    | baseline 1h/20n | shuffle/chunk | gzip6    | gzip6x   |
|---------------|-----------------|---------------|----------|----------|
| bonito        | 81.3            | **29.2**      | 27.7     | (29.2)   |
| random walk   | 23.2            | 3.9           | 3.0      | 4.5/30n  |
| on off markov | 361.1           | 33.9          | 15.5     | 23.3/30n |
| on off window | 357.4           | 25.1          | 10.3     | 15.5/30n |
| static        | 16.5            | 1.1           | 0.4      | 1.7/4h   |
| TOTAL         | 840 GiB         | 93.2 GiB      | 56.9 GiB | 74.2 GiB |

Speed-Benchmark on a Beaglebone Green (compiled from [testbench_direct_rw](https://github.com/nes-lab/shepherd/blob/main/software/python-package/tests_manual/testbench_direct_rw_results.md)):

| type \ 60 s trace | static R | static W | random R | random W) |
|-------------------|----------|----------|----------|-----------|
| none-base         | 2.970 s  | 11.593 s | 2.988 s  | 10.646 s  |
| lzf-base          | 4.024 s  | 17.988 s | 3.588 s  | 26.893 s  |
| gzip1-base        | 5.960 s  | 21.154 s | 6.777 s  | 29.791 s  |
| none-shuffle      | 3.882 s  | 12.330 s | 3.886 s  | 11.226 s  |
| lzf-shuffle       | 3.994 s  | 10.913 s | 4.231 s  | 20.715 s  |
| gzip1-shuffle     | 4.901 s  | 12.583 s | 5.932 s  | 22.650 s  |
| gzip6-shuffle     | 4.947 s  | 14.875 s | 5.847 s  | 24.561 s  |

## v2026.8.1

- bugfix for missing CLI command `extract-uart`

## v2026.7.1

- all CLI-tools exit non-zero when receiving external signal
- adapt fixtures to current testbed structure
- add new logs for ptp and phc to automatic extractor (`extract-meta`)

## v2026.6.1

- make extraction of GPIO more robust (avoid exception if not available)
- allow to skip auto-deduction when using Firmware.from_firmware() by setting `arch`-argument
  - example: `Firmware.from_firmware(file_path, arch="nrf52")`
- inform about deducted firmware arch (if deducted)

## v2026.5.1

- additional model parameters are now ignored instead of forbidden
  - a dedicated root-validator is warning about them though
  - avoiding exceptions should be more user-friendly as it won't raise exceptions
  - this should help with longterm compat between versions
  - old behavior can be activated with `raise_for_extra_fields()`
- add `--show-gui`/`-g` to data-CLI to show a pyplot-GUI (allows zooming)
- make `.model_dump()` more yaml-friendly with less special types
- TestbedClient
  - add `.is_connected()`
  - allow dry-running to get a positive status (for unittests)
- virtualHarvesterConfig - ivSurface-recording
  - bugfix - unlock full voltage range
  - add `cutout_cycles`-parameter
  - add `enable_automatic_cutout` parameter
  - improve documentation of some parameters
  - documentation for cutout modes can be found here: <https://github.com/nes-lab/shepherd/blob/main/docs/user/virtual_harvester.md#ivsurface---transition-cutout>

## v2026.4.2

This update brings performance improvements, fewer bugs and removes limitations that are problematic for additional future testbeds.

**Breaking Changes:** The whole shepherd-software-stack will have to be updated.

- major changes to internal imports of sub-modules, but API for the user should have stayed the same.
- infrastructural validation of datamodels while creating experiments are now disabled by default -> this will be done by the client
- modernize usage of `version` (now only hardcoded in pyproject.toml), `__version__` in `__init__.py` was removed
- rename config-structure of shepherd-core to core_config
  - non-constant entries are now changed to lowercase (.testbed_name, .testbed_url, .validate_infrastructure)
- WebClient is now named TestbedClient - it pulls status of testbed and get info about available resources:
  - content like energy-environments, virtual-source configurations, ...
  - testbed-components like target-boards, observer including positions, ...

### Performance Optimizations

User-facing API should load ~ 5x faster, see <https://github.com/nes-lab/shepherd/issues/150> for benchmarks.

- avoided importing several Models in higher level `__init__.py` (kept User-interface)
  - mostly targeting non-user-facing models previously imported in `core.__init__` and `core.data_models.__init__`
- refactored PRU-config-models (HarvesterPRUConfig, ConverterPRUConfig, StoragePRUConfig)
- hide highlevel: CalibrationCape, CalibrationEmulator, CalibrationHarvester, CalibrationPair, CalibrationSeries
- avoided instantiating expensive models that are defaults for other models more than once
- moved expensive but rare imports into their respective sub-functions
- replaced pyYAML with rYAML (speeds up loading fixtures)
  - reduce IDs of datamodels to 8byte (from 16) to prevent a bug in rYAML
- hide highlevel: WebClient, Inventory, fw-tools
- improve fixture-client
  - loading files with less validation -> is now done during unittesting
  - fix caching on sheep
- moved Compression-enum to content/enum_datatypes

### Other

- Writer now fails on filepaths without valid suffix
- fix missing EEnvs in fixtureClient
- content-models don't need ownership details (owner & group) if not also set to publicly visible
- add support for instantiating neutral (root-model) virtualHarvesterConfig (this avoids edge-case-handling)
- add instantiators for content and testbed-components: `instantiate_content()` and `instantiate_component`
- test fixture-data extensively
- make harvester-settings less dependent on actual IDs
- avoid implicit instantiation of `Testbed()` i.e. in `.from_xp()`-functions to avoid funky behavior
- add zizmor to find vulnerabilities in GH actions
  - explicitly clear permissions of GH-actions and reduce elevation-surface
- remove dead code
- explicit file-encoding for text is now utf-8
- add "SKEH-HAR" EEnv Dataset to TODO-list

## v2026.4.1

- shepherd-data CLI
  - add `--text-only`-switch to `extract-uart` and `decode-uart` commands (removed timestamps and prints text like on console)
  - extract waveforms more efficiently (less RAM usage, might have exploded on large files)
  - `decode-uart` now probes every pin and saves as file if UART was found
- vsrc-model
  - add two-state power-good behavior of PRU
  - mirror the use of safe math FNs of PRU code in python
- data-models
  - remove .id from testbed-modes (Cape, Observer, ...) when not needed (use name to reference data)
  - Target.id becomes optional and reflects usage in Testbed
  - FixtureClients respects optional .id
- fixtures
  - add pin-mapping of cape v2.5
  - add fixtures for 30 new capes v2.5
  - add fixtures for 30 new targets v1.3e
  - reorder testbed nodes to reflect current installation
- improved comparison of Eenvs (needed error margin)
- doc
  - extend harvester-metadata for bonito
  - improve doc for power-good thresholds

## v2026.2.4

- fix and test implementations of .is_contained() -> for webserver
- improve check()-chatter for energy-envs

## v2026.2.3

Bugfix-Release

- mark mockup content-fixtures as deprecated (to discourage using them)
- firmware-content avoids raising an exception in .exists()
- improve implementation of firmware.exists() & .check()

## v2026.2.1

Improved implementation of EnergyEnvironments.

Scalar environment-recordings are called EnergyProfiles (only temporal dimension).
EnergyEnvironments are metadata representations of spatio-temporal energy-recordings.

### Features

- environments hold >= 1 profile / recording
- allows mapping profiles to individual targets (in target config)
- emit warning if single EEnv is used more than once to avoid unwanted correlation effects
  - exception to that rule if EEnv allows for it (repetition_ok)
  - checked on local TargetConfig-level and more global on experiment-level
- avoid funky behavior & hidden mechanics
- environments can be composed (add single profiles, list of profiles or a 2nd environment)
- offer structured metadata (dict) for information about the environment
- access elements similar to list[]-syntax for single items and slices

### Profiles embed generalized metadata

- duration of the recording,
- maximum harvestable energy,
- flag to signal a valid recording file,
- flag to signal that repetitions are okay -> typically used by
  static / synthetic traces that don't cause unwanted correlation effects

### Typical additional metadata keys for Energy Environments

- recording-tool/generation-script,
- maximum harvestable energy -> already hardcoded
- location (address/GPS),
- site-description (building/forest),
- weather,
- node specific data, like
  - transducer used
  - location within experiment

### Additional Changes

- be less strict when using unavailable features (only warn now)
- catch some potential bugs
- store core-version within content-models (for improved debugging after rollout)
- add multiprocessed pooling for EEnv converters and generators
- add, update and improve metadata for EEnvs
- add unittests for new EEnv-Models
- add metadata for EEnv-Generator & -converters
- vsource: add getters that decode converter_mode-state
- add pathlib-workaround for pickle.load() while restoring a task
- add helper-fns to file-based content-models (firmware, eenv) to verify data (file exists and is still unchanged)
- repair generator scripts
- add support for py314 for packages
- pin core-version for shepherd-data
- limit simulations for unittests to speedup workflows (>15min to <3)
- update deprecated metadata in pyproject.toml
- file-based content-models (eenvs & firmware) now have helper functions for verification (.check() and .exists())
- wording: artificial eenvs are now called synthetic eenvs
- content - increase name-length from 32 to 50 and add deprecation-comment & warning-system
- deprecate old "eenv_static_..." energy-environments

### Internal Changes

- workflows use py314 as default
- workflows use uv fully
- mark classes and methods as final if they should not be overloaded
- switch to prek instead of pre-commit
- switch to ty instead of mypy and pyright
- update tooling
- add prototype for hdf5 without time-dataset (can save 50x storage on synthetic data)

## v2025.10.1

New Battery-Model

- adds config, simulation model and simulator for a battery model
  - The battery model was extended to support simulating various capacitors and replaces the previous capacitor-model
- available simulation models are
  - the original KiBaM model
  - the extended KiBaMPlus
  - the simplified KiBaMSimple
  - the actual fixed-point VirtualStorageModel for the PRU (based on KiBaMSimple)
- fixtures are generated via `virtual_storage_fixture_creator.py`, try to mimic actual parts and cover
  - some LiPos & Lead Acid batteries
  - ideal capacitors
  - tantals
  - MLCC (with planned DC-Bias-Effect)
  - super-caps
- `core/examples/simulations` contains several virtual experiments comparing these models
- fixed regressions in Shp.Reader() to restore performance of virtual harvester
- adapt py-port of virtual harvester to latest c-code

Modifications to KiBam by [@jonkub](https://github.com/jonkub):

- omit transient voltages (step 4 & 5, expensive calculation)
- omit rate capacity effect (step 1, expensive calculation)
- replace two expensive Fn by LuT
  - mapping SoC to open circuit voltage (step 3)
  - mapping SoC to series resistance (step 4)
- add self discharge resistance (step 2a)
- support signaling 0 % SoC by nulling voltage

Compared to the current shepherd capacitor (charge-based), it:

- supports emulation of battery types like lipo and lead acid (non-linear SOC-to-V_OC mapping)
- has a parallel leakage resistor instead of an oversimplified leakage current
- a series resistance is added to improve model matching
- as a drawback the open circuit voltage is quantified and shows steps (LuT with 128 entries)

## v2025.08.1

- allow configuring battery in vsource
- allow configuring energy environment with multiple recordings
- relax validation
  - EmulationTask can start in past
- fix race-condition when deriving folder name of Tasks
- allow installing packets with .\[all]
- CLI commands with recursion changed from `-a` to `-R`
- change default hdf5-compression to gzip (instead of non-native lzf)
- make ELF-patcher safer to use (will create tmp-copy of file)
- eEnv-generators - add solar with ivsurface
- migrate dev-environment from pipenv to uv

## v2025.06.4

- PowerTracing
  - remove .discard_voltage & .discard_current
  - rename .calculate_power to .only_power
  - allow .only_power, which will be calculated during recording (I&V will be discarded automatically)
  - allow .samplerate to be 10, 100, 1000, 100_000 (original samples will be binned with .mean())
  - both new options can be mixed
- remove deprecated fields in Experiment, Systemlogging, Tasks, ObserverTasks, TestbedTasks, EmulationTask, HarvestTask
- remove deprecated Reader.buffers_n
- Shpmodel - bugfix for pickling model
- drop support for python 3.9 -> support is now v3.10 to 3.13

## v2025.06.3

- fix pickle-process
  - only include builtins
  - pre-convert pathlib.Path(), as it is platform-dependent

## v2025.06.2

- correct paths when deriving task-sets (on windows is works automatically, on Linux it doesn't)
- tasks can now be checked if paths are contained in allowed lists
- rename core.logger.logger to core.logger.log (avoids name collision)
- add pickle-export to ShpModel and tasks, Model also has loader

## v2025.06.1

- cli-cmd `extract-uart` is renamed to `decode-uart` - to better describe what it does
- cli-cmd `extract-uart` now only saves the UART-log (decoded from Linux on observer)
- cli-cmd `extract-meta` now mainly saves a YAML that describes the content of the hdf5-file (add `--debug` for all system-logs)
- update all links and referenced for moving repos to `nes-lab`
- add beta of new generators for energy-environments
- add converter for
- adding firmware is now less prone to raise exception - ARCH and MCU can be added manually
- experiment now suggests its own directory-name
- added reader.get_time_start()
- establish a user-changeable config (former Reader.commons)
- deprecation of experiment-fields: id, created, abort_on_error, owner_id
- deprecation of ObserverTasks-fields: owner_id, abort_on_error
- deprecation of TestbedTasks-fields: owner_id, email_results
- deprecation of abort_on_error-field in: EmulationTask, HarvestTask, owner_id, email_results

## v2025.05.3

- fix naming of `UartTracer` in favor of separate `UartLogger` (**breaking change, required for sheep v0.9.0**)
- `UartLogger` allows setting baudrate, parity, stopbits, bytesize
- `GPIOTracer` can now be used to mask off unwanted pins
  - `.gpio` receives a list of int that corresponds with GPIO-number of TargetPort (new 2025 edge connector)
- change ID generation for compat with WebAPI
- allow publishing to PyPI by dispatch
- add separate mock testbed into fixtures (will be replaced soon, by testbed-client)
- deprecate `.abort_on_error`
- detailed doc for harvester config

## v2025.05.2

- GitHub-workflows
  - clean up
  - fix release to PyPI
  - avoid workflows running twice (PR & push)
  - only release when a commit in main is tagged with `v*.*.*`

## v2025.05.1

- add separate ~~`UartTracer`~~ `UartLogger` with new config options (**breaking change, required for sheep v0.9.0**) instead of misusing GPIOTracer
- usage of not (yet) implemented features in an `Experiment()` now raises an exception
- establish consistent naming scheme
  - `IVTrace` for a stream of `IVSample`s and `IVSurface` for a stream of `IVCurve`s
  - buffers & blocks are now chunks -> `Reader.CHUNK_SAMPLES_N`, `Reader.chunks_n`, `Reader.read()`
- fix plotting for large datasets
- fix potential bugs resulting from unequal array size for faulty data (i.e. energy calculation)
- plotting: add a thin & light gray grid
- downsampling: prime the state of downsampler to NOT start at zero
- fix detection of negative timejumps
- adapt fixtures to the newest target and use sleep-firmware as default for nRF52
- fix exception messages that falsely used string-format-style
- rename system-logging services (**breaking change, required for sheep v0.9.0**, now `kernel`, `time_sync` and `sheep` instead of dmesg, ptp and shepherd)
- simplify examples

## v2025.04.2

- drop python 3.8 support
- supported python is now 3.9 - 3.13
- heavy changes in typesystem - mypy was used to find possible bugs (NOTE: still work in progress)
- user facing interfaces should be safer to use
- pathlib now has `.with_stem()` to simplify code (py 3.9+)
- rename constants to upper-case
  - 1-to-1: samplerate_sps_default,
  - `core.Reader().mode_dtype_dict` -> `.MODE_TO_DTYPE`
  - `core.Reader().samples_per_buffer` -> `.BUFFER_SAMPLES_N`
- replace relative imports from parent with absolute ones

## v2025.04.1

- Core.Reader.read_buffers()
  - safer access to data
  - allow custom segmentation
- avoid usage of os-package in favor of pathlib
  - also transforms get_files() into one-liner
- CLI commands that take h5-files can now search recursively if path is given
- improve link visualizer script (draws nodes and links on map)
- fix bugs discovered by mypy (and use clearer types)
- generalize function-arguments if possible (dict -> Mapping, list -> Sequence or Iterable)
- update deps

## v2025.02.2

- task programmer - reduce default data rate
- firmware verification - properly detect ARM as nRF52 and reduce rejection-rate of hex-detector for nRF52

## v2025.02.1

- Core.Reader
  - bugfix to properly detect `None` voltage steps in synthetic static energy-environments (mainly relevant for emulation on sheep)
  - added typecasting to prevent overflow in u64-format while calculating file-duration in ._refresh_file_stats() (relevant for non-valid test-data)
- update deps

## v2024.11.3

- Core.Reader can now determine voltage_step from source-file
- HarvesterPRUConfig.from_vhrv() needs voltage_step IF input is IVCurve for emulation
  - same for init() of VirtualSourceModel
  - this fixes a bug that could ruin emulations with ivsurface / curves (#72)

## v2024.11.2

- adapt fixtures to recent testbed-restructure
- update tooling

## v2024.11.1

- CLI
  - add cutting to extraction-command
  - add cutting to downsampling-command
  - add version-command
  - fix console-output (not appearing)
  - update unittests
- Core.Writer
  - fixed unwanted modification of params (cal, mode, dtype, windows_size)
  - update unittests to prevent similar behavior
- Data.Reader - add cut_and_downsample_to_file()
- vTarget - fix diode model
- vSrc
  - fix pwr_good not enabling when c_out is too large
  - converter is now disabled at startup
- vHrv - emulate the VOC-search-window, include currents (before: output voltage stayed at MPP with current = 0)

## v2024.9.1

- virtual harvester
  - allow direct pass-through
  - cv-harvester can now extrapolate (linear around current set-point) which makes it more responsive and reduces error
- virtual source
  - add feedback-path to harvester (to control cv-harvester) when no boost-converter is used
  - bring changes from pru-code to py
  - simulation can now plot several internal states
  - simulation example now runs several models through the jogging-dataset and creates plots and data
- virtual targets
  - improve current targets
  - add diode+resistor target (to emulate a diode for burning energy)
  - add exemplary instantiations of some targets
- shp-reader - improve calculation of file-stats

## v2024.8.2

- add hdf5-file based simulations
  - targets: resistive, constant-current and constant-power; each controllable by pwr_good
  - source / emulation
  - harvest
  - update examples accordingly `shepherd_core/example/simulation_xyz.py`
- remove progress-bar when task is finished

## v2024.8.1

- plotting: disable creation of tick-offset
- cal: add si-unit
- add `shepherd_core/example/vsource_emulation.py` that processes hdf5-recordings and also generates them
- add `shepherd_core/examples/eenv_generator.py` to create static energy environments
- virtual source model
  - fix off-by-1 error in rows of efficiency-LUTs
  - remove limiting-behavior of boost-regulator
  - add residue-feature to calibration-converters
  - bq25504 - to not cut-off output, increase capacity to 100 uF and adapt pwr-good-voltages (close to DK)
- harvester model
  - fix voc-harvesting
  - improve windowing setting for ingested ivcurve
  - port behavior from PRU
  - port behavior from PRU
- ivcurve-harvesting-fixture: make 110 Hz version the new default
- isc-voc-harvesting-fixture: give 4x more time to settle
- hdf5-writer: only modify non-None elements
- hdf5-reader: improve samplerate calculation

## v2024.7.4

- fix two bugs in calibration
- plotting
  - re-enable plotting of ivsurfaces / curves (but still warn about it)
  - add plot for power (IV combined)
  - add option to only plot power
  - switch from uA & uW to mA & mW for plots

## v2024.7.3

- fixture-cache -> limit usage to sheep / bbone
- include lib-version in experiment- and wrapper-data
- tb-client - improve query of data
- create AbstractBaseClass for tb-client to allow dedicated Clients like `FixturesClient`, `WebClient`, `DbClient`
- `extra/gen_firmwares.py` shows size of different firmwares (elf, hex, embedded-yaml, embedded-json)
  - yaml / json does embed elf with zstd-compression level20 and base64-encoding

```text
saved FW ./content/fw/nes_lab/nrf52_rf_test/build.elf
 -> size-stat: {'elf': 860904, 'hex': 4340, 'yaml': 232007, 'json': 231932}
saved FW ./content/fw/nes_lab/nrf52_deep_sleep/build.elf
 -> size-stat: {'elf': 619088, 'hex': 799, 'yaml': 170395, 'json': 170320}
saved FW ./content/fw/nes_lab/nrf52_rf_survey/build.elf
 -> size-stat: {'elf': 799636, 'hex': 123517, 'yaml': 287927, 'json': 287852}
```

## v2024.7.2

- inventory - bugfix for beagle-info
- extract - more robust file-handling
- extract-uart - more robust waveform decoding
- extract-meta - more robust operation
- add script to generate plot of link-matrix

## v2024.7.1

- core - replace scipy-code with numpy to remove dependency
- inventory - add storage-stats and beagle-version-info
- ivonny - explain parameters, obfuscated shockley diode equation
- update deps & tooling

## v2024.5.1

- move config to root-level
- add newest log-names to meta-extractor
- fix advice in error-text
- update deps

## v2024.4.2

- fix import-bug regarding fixtures
- warn when fixtures are empty
- fix relative imports (be as specific as possible)
- fix lots of lint warnings
- improve documentation
- improve error-handling

## v2024.4.1

- add UUID to models
- improve docstrings to be used by shepherd-doc
- improved docs
- switch fully to pyproject.toml
- update deps
- (extra) testbed-layout-table: add fields
- represent current testbed-structure

## v2023.12.1

- optimize reader.read_buffers() to allow omitting timestamp (less overhead)
- change default compression to lzf
- weaken errors / warnings for missing timestamps
- toolchain: replace isort, black, flake8, pylint by ruff

## v2023.11.1

- warn about errors during test-run during validation (default when opening shepherd-files)
- update testbed-structure (changed positions, composition and added two nodes)
- extend GH-Actions (with unittests) to windows & macOS
- fix inventory

## v2023.10.3

- add warning-system for errors in log
- improve verbosity and messages

## v2023.10.2

- fix exit-fn
- allow checking presence of variables in model (if X in Y)
- more efficient coding
- cleanup try-import-code
- cleanup singletons

## v2023.10.1

- updated extraction of included data
- improved handling of faulty files
- supported python is now 3.8 - 3.12
- lots of linting, more pythonic style and interface-improvements
- add timezone to datetime-objects
- more explicit typing

## v2023.9.9

- lots of bugfix
- validate data vs data_type on firmware
- offer example for generic experiment definitions
- shepherd_data: also export stdout-log

## v2023.9.8

- new example and generators
- lots of small bugfixes

## v2023.9.7

- refine content-paths and path-handling of the testbed
- rework data-generators in '/extra'
- testbed-client - add ownership-data if none was provided
- observer-task now has optional start-time and the other models can react to that
- update content-fixtures
- file-based content now has a local-flag to show it has to be copied to the testbed
- discard older fixture-buffer (1 day)

## v2023.9.6

- fix workflows
- latest pydantic-update 2.4 brings some speed improvement for sheep (<10%)

## v2023.9.4

- update fixtures with real testbed-data
- refine testbed-models
  - objects with active=False can't be used in experiment
  - target.id is now used as selector and is also encouraged to be dynamic to shape the testbed (see layout-map in doc)
- integrate gpio-decoder into reader
  - .gpio_to_waveforms()
  - .gpio_to_uart()
- rework GitHub workflow to all release and publish by tagging a commit

## v2023.9.3

- uart-decoder: baudrate-detection more robust
- shpModel: change export to make sure set-parameters get exported
- generators: enable rec of uart
- refactor verbosity-system
- GitHubWorkflow refactoring
- add waveform-extraction for shepherd-data - cmd: extract-uart

## v2023.9.2

- breaking change: cores BaseReader and BaseWriter just become Reader & Writer

## v2023.09.0

- allow negative values when converting raw to SI-units
- lift restriction for pandas < v2
- update dependencies and fix incompats & warnings
- warn when files are not overwritten
- create data-generators for the testbed (./extra)
- improve file-handling
- bugfixes for task-handling
- update documentation
- update IPv4-representation
- extend model with more representation-types (yaml, str, dict, ...)

## v2023.08.8

- further fixes for datetimes
- make shpModel even more like a dict
- fix name-collisions
- add CapeData from Sheep
- extend User.active
- add output_paths to task-sets and make them compatible with prepare_tasks() & extract_tasks()

## v2023.08.7

- move to pydantic V2 with `bump-pydantic`
  - disadvantage 1: min-string-size for models had to be reduced from 4 to 1, due to different local overwriting-rules
  - disadvantage 2: its 60% slower on BBone

## v2023.08.6

- add zstd-compression for embedded fw
- derive fw-name if not provided
- only mock uninstalled modules / packages
- speedup on BBone from 47 s to ~10 s
  - hash-default-value in user-model took 25 s
  - loading fixtures took 6 s (now pickled on first use)
  - scipy.stats takes 4.4 s to import in cal_measurement
  - requests takes 1.3 s to import in testbed_client
  - next slowest external module are: numpy 1.5 s, pwnlib.elf 1.4 s

## v2023.08.5

- ELF-support by default

## v2023.08.4

- add and use fw-helper-fn: compare_hash(), base64_to_hash()
- allow to generate fw-mod from fw-model
- cleanup import-system for pwntools (dependencies caused trouble on windows & BBone)

## v2023.08.3

- improve handling of uninstalled submodules (elf, inventory)
- add helper FNs for fw_tools, including utests
- fix missing imports
- add hash to fw-model

## v2023.08.2

- fix missing imports
- better handle uninstalled sub-modules

## v2023.08.1

- add inventory-functionality
- add uart-waveform decoder
- improve codequality & extend unittests
- update dependencies
- add this changelog
