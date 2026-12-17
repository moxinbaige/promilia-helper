import csv
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from time import time

from diagnostics import LOG_DIRECTORY
from kibo_maps import REGIONS as REGION_NAMES


RECORDS_PATH = LOG_DIRECTORY / "特殊奇波记录.sqlite3"
MAP_SIZE = 8192
BEIJING = timezone(timedelta(hours=8))


@dataclass(frozen=True)
class KiboRecord:
    time_bj: str
    region: str
    x: float
    y: float
    route: str
    source: str
    accuracy_m: float | None


def _record(observed_at, region, x, y, route, source, accuracy_m):
    time_bj = datetime.fromtimestamp(observed_at, BEIJING).strftime("%Y-%m-%d %H:%M:%S")
    return KiboRecord(time_bj, region, x, y, route, source, accuracy_m)


def record_sighting(region, x, y, route="", *, source="小地图", accuracy_m=None,
                    path=RECORDS_PATH, now=None, dedup_radius_px=120.0, dedup_seconds=60.0) -> KiboRecord | None:
    """Store a coordinate in the 8192 × 8192 regional map, or return None for a recent duplicate."""
    x, y = float(x), float(y)
    if region not in REGION_NAMES or not (0 <= x < MAP_SIZE and 0 <= y < MAP_SIZE):
        raise ValueError("特殊奇波的地图区域或坐标无效。")
    if accuracy_m is not None:
        accuracy_m = float(accuracy_m)
        if not isfinite(accuracy_m) or accuracy_m < 0:
            raise ValueError("坐标的估计误差必须为非负数。")
    if any(not isfinite(value) or value < 0 for value in (dedup_radius_px, dedup_seconds)):
        raise ValueError("去重的半径和时长必须为非负数。")
    observed_at = time() if now is None else float(now)
    if not isfinite(observed_at):
        raise ValueError("发现时间无效。")
    record = _record(observed_at, region, x, y, route, source, accuracy_m)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS sightings (
            id INTEGER PRIMARY KEY,
            observed_at REAL NOT NULL,
            region TEXT NOT NULL,
            x REAL NOT NULL,
            y REAL NOT NULL,
            route TEXT NOT NULL,
            source TEXT NOT NULL,
            accuracy_m REAL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS sightings_region_time ON sightings(region, observed_at)")
        recent = db.execute("""SELECT 1 FROM sightings
            WHERE region = ? AND observed_at BETWEEN ? AND ?
              AND (x - ?) * (x - ?) + (y - ?) * (y - ?) <= ? LIMIT 1""",
                            (region, observed_at - dedup_seconds, observed_at,
                             x, x, y, y, dedup_radius_px ** 2))
        if recent.fetchone() is not None:
            return None
        db.execute("""INSERT INTO sightings (observed_at, region, x, y, route, source, accuracy_m)
                     VALUES (?, ?, ?, ?, ?, ?, ?)""",
                   (observed_at, region, x, y, route, source, accuracy_m))
    return record


def list_sightings(path=RECORDS_PATH) -> tuple[KiboRecord, ...]:
    """Return the saved sightings from newest to oldest."""
    path = Path(path)
    if not path.exists():
        return ()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        table = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sightings'")
        if table.fetchone() is None:
            return ()
        rows = db.execute("""SELECT observed_at, region, x, y, route, source, accuracy_m
                            FROM sightings ORDER BY observed_at DESC, id DESC""")
        return tuple(_record(*row) for row in rows)


def _csv_text(value):
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def export_sightings_csv(destination, *, path=RECORDS_PATH) -> int:
    """Export observations as a UTF-8 CSV and return the number of rows."""
    destination = Path(destination)
    if destination.resolve() == Path(path).resolve():
        raise ValueError("导出位置与特殊奇波记录重叠。")
    records = list_sightings(path)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="", dir=destination.parent,
                                suffix=".tmp", delete=False) as output:
            temporary = Path(output.name)
            writer = csv.writer(output)
            writer.writerow(("时间（北京时间）", "地图", "X（地图像素）", "Y（地图像素）", "航线", "识别来源", "估计误差（米）"))
            writer.writerows((record.time_bj, REGION_NAMES[record.region], record.x, record.y, _csv_text(record.route),
                              _csv_text(record.source), record.accuracy_m) for record in records)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return len(records)
