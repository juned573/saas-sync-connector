"""The Stream abstraction every source implements."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, ClassVar, Literal

from .client import ApiClient

ColumnType = Literal["text", "integer", "boolean", "timestamp"]


@dataclass(frozen=True)
class Column:
    name: str
    type: ColumnType


class Stream(ABC):
    """One table's worth of data from a source (e.g. a repo's issues).

    Subclasses declare their schema and how to read records. A stream with a
    `cursor_field` supports incremental sync: the engine passes the last
    cursor value back in, and the stream only fetches newer records.
    """

    name: ClassVar[str]
    primary_key: ClassVar[tuple[str, ...]]
    columns: ClassVar[tuple[Column, ...]]
    cursor_field: ClassVar[str | None] = None  # None means full refresh only

    @property
    def state_key(self) -> str:
        return self.name

    @property
    def incremental(self) -> bool:
        return self.cursor_field is not None

    @abstractmethod
    def read(self, client: ApiClient, cursor: str | None) -> Iterator[dict[str, Any]]:
        """Yield flat records whose keys match `columns`."""


def dig(data: Any, path: str) -> Any:
    """Safe nested lookup: dig(item, "user.login")."""
    for key in path.split("."):
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data
