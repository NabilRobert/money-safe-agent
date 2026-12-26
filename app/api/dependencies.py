"""Shared route dependencies: a database session per request."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.db import get_sessionmaker


def open_session() -> Iterator[Session]:
    with get_sessionmaker()() as session:
        yield session


SessionDependency = Annotated[Session, Depends(open_session)]
