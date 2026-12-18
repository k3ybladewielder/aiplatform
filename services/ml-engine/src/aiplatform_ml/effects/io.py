"""Streaming Parquet ZSTD and DuckDB I/O boundary with path confinement."""

from __future__ import annotations

from pathlib import Path

import duckdb
import polars as pl

from aiplatform_ml.domain.result import Err, IOErrorInfo, Ok, Result


def _validate_path(path: Path, base_dir: Path | None) -> IOErrorInfo | None:
    if path.is_symlink():
        return IOErrorInfo(path=str(path), reason="Symlink paths are not allowed")
    if base_dir is not None:
        resolved_base = base_dir.resolve()
        resolved_target = path.resolve()
        if not resolved_target.is_relative_to(resolved_base):
            return IOErrorInfo(path=str(path), reason="Path escapes allowed base directory")
    return None


def scan_parquet(path: Path, base_dir: Path | None = None) -> Result[pl.LazyFrame, IOErrorInfo]:
    """Lazily scan a Parquet file or directory within an optional confined base directory."""
    err_info = _validate_path(path, base_dir)
    if err_info is not None:
        return Err(err_info)
    if not path.exists():
        return Err(IOErrorInfo(path=str(path), reason="Path does not exist"))
    return Ok(pl.scan_parquet(path))


def sink_parquet(
    lf: pl.LazyFrame,
    path: Path,
    base_dir: Path | None = None,
) -> Result[Path, IOErrorInfo]:
    """Stream a LazyFrame to Parquet with ZSTD compression within optional base_dir."""
    err_info = _validate_path(path, base_dir)
    if err_info is not None:
        return Err(err_info)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lf.sink_parquet(path, compression="zstd")
        return Ok(path)
    except OSError as exc:
        return Err(IOErrorInfo(path=str(path), reason=str(exc)))


def query_duckdb(
    sql: str,
    params: list[object] | None = None,
    allowed_dir: Path | None = None,
) -> list[tuple[object, ...]]:
    """Execute a parameterized query on an isolated in-memory DuckDB connection."""
    with duckdb.connect(":memory:") as con:
        if allowed_dir is not None:
            resolved = str(allowed_dir.resolve())
            con.execute("SET allowed_directories = [?]", [resolved])
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
        rel = con.execute(sql, params or [])
        return rel.fetchall()
