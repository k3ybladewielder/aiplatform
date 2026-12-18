"""CLI entrypoint for aiplatform-ml."""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from aiplatform_ml.domain.result import Err
from aiplatform_ml.effects.api import create_app
from aiplatform_ml.effects.bootstrap import ensure_serving_workers
from aiplatform_ml.effects.io import query_duckdb, scan_parquet, sink_parquet
from aiplatform_ml.effects.simulator_io import SimConfig, generate_bronze_dataset
from aiplatform_ml.transformations.silver import bronze_to_silver

MAX_CLI_EVENTS = 5_000_000


def _cmd_generate(data_root: Path, total_events: int) -> int:
    if not (1 <= total_events <= MAX_CLI_EVENTS):
        print(f"[ERROR] --events must be between 1 and {MAX_CLI_EVENTS}")
        return 1

    bronze_dir = data_root / "bronze"
    silver_path = data_root / "silver" / "events.parquet"

    cfg = SimConfig(total_events=total_events)
    gen_res = generate_bronze_dataset(bronze_dir, cfg, base_dir=data_root)
    if isinstance(gen_res, Err):
        print(f"[ERROR] Bronze generation failed: {gen_res.error}")
        return 1

    scan_res = scan_parquet(gen_res.value["events"], base_dir=data_root)
    if isinstance(scan_res, Err):
        print(f"[ERROR] Scan failed: {scan_res.error}")
        return 1

    silver_res = bronze_to_silver(scan_res.value)
    if isinstance(silver_res, Err):
        print(f"[ERROR] Silver validation failed: {silver_res.error}")
        return 1

    sink_res = sink_parquet(silver_res.value, silver_path, base_dir=data_root)
    if isinstance(sink_res, Err):
        print(f"[ERROR] Silver sink failed: {sink_res.error}")
        return 1

    summary = query_duckdb(
        """
        SELECT tenant_id, COUNT(*) AS n_events,
               ROUND(AVG(amount_brl), 2) AS avg_brl,
               ROUND(AVG(label) * 100, 2) AS pos_rate_pct
        FROM read_parquet(?)
        GROUP BY tenant_id
        ORDER BY n_events DESC
        """,
        params=[str(silver_path)],
        allowed_dir=data_root / "silver",
    )
    print(f"[OK] Silver written to {silver_path}")
    for row in summary:
        print(f"  tenant={row[0]} | events={row[1]} | avg_brl={row[2]} | pos_rate={row[3]}%")
    return 0


def _cmd_serve(data_root: Path, host: str, port: int) -> int:
    if not (1 <= port <= 65535):
        print("[ERROR] --port must be between 1 and 65535")
        return 1
    registry_dir = data_root / "registry"
    workers = ensure_serving_workers(registry_dir, n_features=3)
    app = create_app(workers)
    print(f"[OK] Serving ONNX workers ({list(workers.keys())}) at http://{host}:{port}/docs")
    uvicorn.run(app, host=host, port=port, log_level="info")
    return 0


def main() -> int:
    """Parse CLI arguments and dispatch."""
    parser = argparse.ArgumentParser(prog="aiplatform-ml")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="Generate 365-day XYZ Bronze & Silver data")
    gen.add_argument("--data-root", type=Path, default=Path("../../.data"))
    gen.add_argument("--events", type=int, default=600_000)

    srv = sub.add_parser("serve", help="Train/load ONNX models and start FastAPI Swagger UI")
    srv.add_argument("--data-root", type=Path, default=Path("../../.data"))
    srv.add_argument("--host", type=str, default="127.0.0.1")
    srv.add_argument("--port", type=int, default=8000)

    args = parser.parse_args()
    if args.command == "generate":
        return _cmd_generate(args.data_root, args.events)
    if args.command == "serve":
        return _cmd_serve(args.data_root, args.host, args.port)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
