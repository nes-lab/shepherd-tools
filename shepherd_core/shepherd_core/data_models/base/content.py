"""Base-Model for all content."""

from datetime import datetime
from typing import Annotated
from typing import Self
from uuid import uuid4

from pydantic import Field
from pydantic import StringConstraints
from pydantic import model_validator

from shepherd_core.logger import log
from shepherd_core.version import core_version

from .shepherd import ShpModel

# constr -> to_lower=True, max_length=16, regex=r"^[\w]+$"
# ⤷ Regex = AlphaNum
IdInt64 = Annotated[int, Field(ge=0, le=2**64 - 1)]
NameStr = Annotated[str, StringConstraints(max_length=60, pattern=r"^[^<>:;,?\"\*|\/\\]+$")]
# ⤷ Regex = FileSystem-Compatible ASCII
SafeStr = Annotated[str, StringConstraints(pattern=r"^[ -~]+$")]
# ⤷ Regex = All Printable ASCII-Characters with Space


def id_default() -> int:
    """Generate a unique ID - usable as default value.

    Note: IdInt in mongoDB can currently handle 8 bytes (16 hex-values)
    """
    return int(uuid4().hex[-7:], 16)


class ContentModel(ShpModel):
    """Base-Model for content with generalized properties."""

    id: int = Field(
        description="Unique ID",
        default_factory=id_default,
    )
    name: NameStr
    """ ⤷ name of virtual content, models can be (also) queried by this slug."""

    # TODO: add hash of the content? if applicable (fw, eenv)

    description: Annotated[SafeStr | None, Field(description="Required when public")] = None
    comment: SafeStr | None = None
    created: datetime = Field(default_factory=datetime.now)
    updated_last: datetime = Field(default_factory=datetime.now)
    deprecated: str | None = None
    """ ⤷ deprecation-comments provoke a warning during validation of model."""
    # TODO: add dedicated 'inherit_from' field?

    # Ownership & Access
    owner: NameStr | None = None
    group: NameStr | None = None
    """ ⤷ University or Subgroup """
    visible2group: bool = False
    visible2all: bool = False

    sw_ver: Annotated[str, Field(default=core_version)]
    """ ⤷ store core-version with content for compatibility management."""

    def __str__(self) -> str:
        return self.name

    @model_validator(mode="after")
    def content_validation(self) -> Self:
        is_visible = self.visible2group or self.visible2all
        if is_visible and self.description is None:
            raise ValueError(
                "Public instances require a description (check visible2*- and description-field)"
            )
        if is_visible and (self.owner is None or self.group is None):
            raise ValueError(
                "Public instances require a owner & group (check ownership- & access-fields)"
            )
        if isinstance(self.deprecated, str) and len(self.deprecated) > 0:
            log.warning(f"Content {self.name} is deprecated: {self.deprecated}")
        return self
