"""Helpers so migrations stay safe after 0002_full_schema's create_all."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


def has_table(name: str) -> bool:
    return inspect(op.get_bind()).has_table(name)


def has_column(table: str, column: str) -> bool:
    cols = inspect(op.get_bind()).get_columns(table)
    return any(c["name"] == column for c in cols)


def has_index(table: str, name: str) -> bool:
    indexes = inspect(op.get_bind()).get_indexes(table)
    return any(i["name"] == name for i in indexes)


def add_column_if_missing(table: str, column: sa.Column) -> None:
    if not has_column(table, column.name):
        op.add_column(table, column)


def create_index_if_missing(name: str, table: str, cols: list[str], **kwargs) -> None:
    if not has_index(table, name):
        op.create_index(name, table, cols, **kwargs)
