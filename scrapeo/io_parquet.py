from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _cell(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def write_parquet_rows(rows: list[dict[str, Any]], path: Path) -> None:
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as e:
        raise SystemExit(
            "Parquet requiere pyarrow. Instala: pip install pyarrow  (o pip install scrapeo[parquet])"
        ) from e

    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        pq.write_table(pa.table({}), path)
        return

    keys = sorted({k for r in rows for k in r})
    cols: dict[str, list[str | None]] = {k: [_cell(r.get(k)) for r in rows] for k in keys}
    table = pa.table({k: pa.array(v, type=pa.string()) for k, v in cols.items()})
    pq.write_table(table, path)
