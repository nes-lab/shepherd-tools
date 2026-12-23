r"""Helper FN to avoid unwanted behavior.

On WinOS Path("\xyz") gets transformed to "/xyz", but not on linux.
When sending an experiment via fastapi, this bug gets triggered.
"""

import posixpath
from collections.abc import Iterable
from pathlib import Path
from pathlib import PurePath
from pathlib import PurePosixPath
from typing import Annotated
from typing import Any

from pydantic import PlainSerializer


def _as_posix(path: PurePath) -> str:
    return path.as_posix().replace("\\", "/")


PosixSerializer = PlainSerializer(_as_posix, return_type=str, when_used="json")
PathPosix = Annotated[Path, PosixSerializer]
# TODO: replace Path with PathPosix in models for cleaner exports


def path_posix(path: Path) -> Path:
    r"""Help Linux to get from "\xyz" to "/xyz".

    This isn't a problem on WinOS and gets triggered when sending experiments via fastapi.
    """
    return Path(path.as_posix().replace("\\", "/"))


def path_to_str(old: Any) -> Any:
    r"""Allow platform-independent pickling of ShpModel.

    Helper Fn
    Posix-Paths (/xyz/abc) in WindowsPath gets converted to \\xyz\\abc when exported
    intended usage: pickle.dump(path_to_str(model.model_dump()))
    Works recursively on dicts, lists, tuples & sets.
    """
    if isinstance(old, PurePath):
        return old.as_posix().replace("\\", "/")
    if isinstance(old, dict):
        return {key: path_to_str(value) for key, value in old.items()}
    if isinstance(old, (list, tuple, set, frozenset)):
        return type(old)(path_to_str(value) for value in old)
    return old


def path_is_contained(path: PurePath | str, allowed_paths: Iterable[PurePath | str]) -> bool:
    """Check that a (remote, posix) path lies inside one of the allowed directories.

    Paths are evaluated for the observer (linux), so they are handled as posix-strings:
    - backslashes get converted (see path_posix())
    - relative paths and paths containing '..' get rejected (no traversal out of the allowlist)
    - '.' and duplicate slashes get normalized
    Symlinks can not be resolved here, as the path lives on another machine.
    """
    raw = (path.as_posix() if isinstance(path, PurePath) else str(path)).replace("\\", "/")
    # ⤷ python<=3.10 needs .as_posix(), otherwise it adds '//'
    pure = PurePosixPath(raw)
    if not pure.is_absolute() or ".." in pure.parts:
        return False
    norm = PurePosixPath(posixpath.normpath(raw))
    for allowed_path in allowed_paths:
        allowed_raw = (
            allowed_path.as_posix() if isinstance(allowed_path, PurePath) else str(allowed_path)
        ).replace("\\", "/")
        allowed_pure = PurePosixPath(allowed_raw)
        if not allowed_pure.is_absolute() or ".." in allowed_pure.parts:
            continue  # misconfigured allowlist-entry
        if norm.is_relative_to(PurePosixPath(posixpath.normpath(allowed_raw))):
            return True
    return False
