"""Handling firmware for targets.

TODO: should be more generalized - currently only supports msp & nRF
"""

from pathlib import Path
from typing import Annotated
from typing import Any
from typing import Self
from typing import final

from pydantic import StringConstraints
from pydantic import model_validator
from pydantic import validate_call
from typing_extensions import Unpack

from shepherd_core.data_models.base.content import ContentModel
from shepherd_core.data_models.testbed.mcu import MCU
from shepherd_core.logger import log
from shepherd_core.testbed_client import tb_client

from .enum_datatypes import FirmwareDType

suffix_to_DType: dict = {
    # derived from wikipedia
    ".hex": FirmwareDType.base64_hex,
    ".ihex": FirmwareDType.base64_hex,
    ".ihx": FirmwareDType.base64_hex,
    ".elf": FirmwareDType.base64_elf,
    ".bin": FirmwareDType.base64_elf,
    ".o": FirmwareDType.base64_elf,
    ".out": FirmwareDType.base64_elf,
    ".so": FirmwareDType.base64_elf,
}

base64_to_path_DType: dict = {
    FirmwareDType.base64_hex: FirmwareDType.path_hex,
    FirmwareDType.base64_elf: FirmwareDType.path_elf,
}

arch_to_mcu: dict = {
    "em_msp430": {"name": "msp430fr"},
    "msp430": {"name": "msp430fr"},
    "arm": {"name": "nrf52"},
    "nrf52": {"name": "nrf52"},
}

FirmwareStr = Annotated[str, StringConstraints(min_length=3, max_length=8_000_000)]


@final
class Firmware(ContentModel, title="Firmware of Target"):
    """meta-data representation of a data-component."""

    # General Metadata & Ownership -> see ContentModel

    mcu: MCU

    data: Path | FirmwareStr
    data_type: FirmwareDType
    data_hash: str | None = None
    data_2_copy: bool = True
    """ ⤷ signals that file has to be copied to testbed"""

    @model_validator(mode="before")
    @classmethod
    def query_database(cls, values: dict[str, Any]) -> dict[str, Any]:
        values, _ = tb_client.complete_resource_model(cls.__name__, values)
        # crosscheck type with actual data
        dtype = values.get("data_type")
        if dtype in {
            FirmwareDType.base64_hex,
            FirmwareDType.base64_elf,
        }:
            try:
                from shepherd_core import fw_tools  # ruff: ignore[import-outside-top-level]

                dhash = fw_tools.base64_to_hash(values.get("data"))
            except ValueError:
                raise ValueError("Embedded Firmware seems to be faulty") from None
            if values.get("data_hash") is not None and dhash != values.get("data_hash"):
                raise ValueError("Embedded Firmware and Hash do not match!")
        elif dtype in {
            FirmwareDType.path_hex,
            FirmwareDType.path_elf,
        }:
            try:
                pdata = Path(values.get("data"))
                values["data"] = pdata
            except (SyntaxError, NameError):
                raise ValueError("Firmware-Path is invalid") from None
        return values

    @classmethod
    def from_firmware(
        cls,
        file: Path,
        *,
        embed: bool = True,
        **kwargs: Unpack[dict],
    ) -> Self:
        """Embeds firmware and tries to fill parameters.

        ELF -> mcu und data_type are deducted automatically.
        HEX -> must supply mcu or arch manually.

        To avoid auto-deduction and the need for local tooling (elf-tools, binutils, objutils)
        the user can set the arch-argument to 'msp430' or 'nrf52'
        """
        from shepherd_core import fw_tools  # ruff: ignore[import-outside-top-level]

        # TODO: use new determine_type() & determine_arch() and also allow to not embed
        kwargs["data_hash"] = fw_tools.file_to_hash(file)
        if embed:
            kwargs["data"] = fw_tools.file_to_base64(file)
            kwargs["data_2_copy"] = False
        else:
            kwargs["data"] = Path(file).as_posix()
            kwargs["data_2_copy"] = True

        if "data_type" not in kwargs:
            kwargs["data_type"] = suffix_to_DType[file.suffix.lower()]

        if kwargs["data_type"] == FirmwareDType.base64_hex:
            if "arch" in kwargs:  # avoid auto-deduction of arch
                arch = kwargs.pop("arch")
                # ⤷ will also remove entry from dict
            elif fw_tools.is_hex_msp430(file):
                arch = "msp430"
            elif fw_tools.is_hex_nrf52(file):
                arch = "nrf52"
            else:
                raise ValueError("File is not a suitable HEX for the Testbed")
            if "mcu" not in kwargs:
                kwargs["mcu"] = arch_to_mcu[arch]

        # verification of ELF - warn if something is off
        # -> adds ARCH if it is able to derive
        if kwargs["data_type"] == FirmwareDType.base64_elf:
            if "arch" in kwargs:  # avoid auto-deduction of arch
                arch = kwargs.pop("arch")
                # ⤷ will also remove entry from dict
            else:
                arch = fw_tools.read_arch(file)
                if arch is None:
                    msg = (
                        "Arch of Firmware couldn't be deducted - "
                        "please specify arch (msp430 | nrf52) manually."
                    )
                    raise TypeError(msg)
                try:
                    if "msp430" in arch and not fw_tools.is_elf_msp430(file):
                        raise ValueError("File is not a ELF for msp430")
                    if ("nrf52" in arch or "arm" in arch) and not fw_tools.is_elf_nrf52(file):
                        raise ValueError("File is not a ELF for nRF52")
                except RuntimeError:
                    log.warning(
                        "ObjCopy not found -> Arch of Firmware (= %s) can't be verified", arch
                    )
                log.debug("ELF-File '%s' has arch: %s", file.name, arch)
            if "mcu" not in kwargs:
                kwargs["mcu"] = arch_to_mcu[arch]

        if not embed:
            kwargs["data_type"] = base64_to_path_DType[kwargs["data_type"]]

        if "name" not in kwargs:
            kwargs["name"] = file.name
        return cls(**kwargs)

    def compare_hash(self, data: Path | str | None = None) -> bool:
        if self.data_hash is None:
            return True

        from shepherd_core import fw_tools  # ruff: ignore[import-outside-top-level]

        if data is None:
            # use included data if nothing is provided
            data = self.data

        if isinstance(data, Path) and data.is_file():
            hash_new = fw_tools.file_to_hash(data)
            match = self.data_hash == hash_new
        elif isinstance(data, str):
            hash_new = fw_tools.base64_to_hash(data)
            match = self.data_hash == hash_new
        else:
            match = False

        if not match:
            log.warning("FW-Hash does not match with stored value!")
            # TODO: it might be more appropriate to raise here
        return match

    @validate_call
    def extract_firmware(self, file: Path) -> Path:
        """Store embedded fw-data in file.

        - file-suffix is derived from data-type and adapted
        - if provided path is a directory, the firmware-name is used
        """
        from shepherd_core import fw_tools  # ruff: ignore[import-outside-top-level]

        if file.is_dir():
            file /= self.name
        file_new = fw_tools.extract_firmware(self.data, self.data_type, file)
        self.compare_hash(file_new)
        return file_new

    def exists(self, *, verbose: bool = False) -> bool:
        """Check if embedded file exists."""
        if self.data_type in {FirmwareDType.path_hex, FirmwareDType.path_elf}:
            if not isinstance(self.data, Path):
                log.warning(
                    f"Firmware.data is not a Path (but type-property claims so) -> {self.name}"
                )
                return False
            valid = Path(self.data).exists()
            if verbose and not valid:
                log.error(f"Firmware-File not found! {self.data}")
                return False
            valid &= Path(self.data).is_file()
            if verbose and not valid:
                log.error(f"Firmware-Path is not a File! {self.data}")
                return False
            return valid
        return True

    def check(self, *, full: bool = True) -> bool:  # ruff: ignore[unused-method-parameter]
        """Check if embedded file is still valid or unchanged."""
        valid = self.exists(verbose=False)
        if self.data_type in {FirmwareDType.base64_elf, FirmwareDType.base64_hex}:
            valid &= isinstance(self.data, str)
            # TODO: could also begin unpacking base64
            # TODO: could also verify hex, elf

        return valid & self.compare_hash()
