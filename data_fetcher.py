"""The only public data clients. No account IDs or screenshots are sent here."""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import requests


ARAM = "https://data.dtodo.cn/api/client/v1"
IES = "https://data.v2.iesdev.com/api/v1/query_objects/prod/lol/aram_mayhem_augments"
APP_DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
CACHE = APP_DIR / "cache"
LOG = logging.getLogger(__name__)
ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, requests.RequestException)


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def rate(value: Any) -> float | None:
    """Both API rates are fractions. Reject out-of-range and nonfinite values."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if not isinstance(value, bool) and 0 <= number <= 1 else None


def count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return int(number) if math.isfinite(number) and number.is_integer() and number >= 0 else None


@dataclass(frozen=True)
class GlobalStats:
    augment_id: int
    patch: str
    win_rate: float | None
    num_games: int | None
    pick_rate: float | None
    tier: int | None
    augment_stage_stats: list | dict | None


def parse_iesdev(payload: dict | list, patch: str) -> dict[int, GlobalStats]:
    """Keep one snapshot per augment. Never add duplicate dates or mix patches."""
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("iesdev 缺少 data 列表")
    result, dates = {}, {}
    for row in rows:
        if not isinstance(row, dict) or str(row.get("patch")) != patch:
            continue
        aid, stats = count(row.get("augment_id")), row.get("stats")
        if not aid or not isinstance(stats, dict):
            continue
        dt = str(row.get("dt") or "")
        if aid in dates and dates[aid] >= dt:
            continue
        dates[aid] = dt
        stages = row.get("augment_stage_stats", stats.get("augment_stage_stats"))
        result[aid] = GlobalStats(
            aid, patch, rate(stats.get("win_rate")), count(stats.get("num_games")),
            rate(stats.get("pick_rate")), count(stats.get("tier")),
            stages if isinstance(stages, (dict, list)) else None,
        )
    return result


@dataclass(frozen=True)
class Snapshot:
    version: str
    patch: str
    updated: str
    augments: dict[int, dict]
    champions: dict[int, dict]
    items: dict[int, dict]
    stats: dict[int, GlobalStats] = field(default_factory=dict)
    stats_updated: str = ""


@dataclass(frozen=True)
class Refresh:
    snapshot: Snapshot | None
    data_status: str
    stats_status: str = ""


def _version(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9][0-9A-Za-z_-]*(?:\.[0-9A-Za-z_-]+)*", value):
        raise ValueError("无效 dataVersion")
    return value


def _write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _save(path: Path, payload: dict) -> None:
    _write(path, json.dumps(payload, ensure_ascii=False, separators=(",", ":"),
                            allow_nan=False).encode("utf-8"))


def _read(path: Path) -> dict:
    result = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(result, dict):
        raise ValueError("缓存格式错误")
    return result


def _get_json(url: str) -> dict:
    response = requests.get(url, timeout=(4, 12), allow_redirects=False)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("API 返回格式错误")
    return data


def _index(doc: dict, version: str, resource: str, patch: str) -> dict[int, dict]:
    if doc.get("dataVersion") != version or doc.get("gamePatch", patch) != patch:
        raise ValueError(f"{resource} 版本不一致")
    if doc.get("resource", resource) != resource:
        raise ValueError(f"{resource} 文件类型错误")
    rows = doc["data"]
    if not isinstance(rows, list) or not rows or len(rows) != doc.get("total", len(rows)):
        raise ValueError(f"{resource} 数据不完整")
    # items.json contains unnamed placeholders such as item 2008 in 16.24.4.
    index = {int(r["id"]): r for r in rows if isinstance(r, dict)
             and count(r.get("id")) and isinstance(r.get("name"), str)
             and (r["name"] or resource == "items")}
    if len(index) != len(rows):
        raise ValueError(f"{resource} 索引无效")
    for key, row in index.items():
        row["id"] = key
        if row.get("stats") is not None and not isinstance(row["stats"], dict):
            raise ValueError(f"{resource} 统计格式无效")
    return index


class DataFetcher:
    def __init__(self, root: str | Path = CACHE):
        self.root = Path(root)

    def _folder(self, version: str) -> Path:
        return self.root / _version(version)

    def load(self) -> Snapshot | None:
        """Local only. The pointer is committed last, after all three indexes."""
        try:
            meta = _read(self.root / "current.json")
            version, patch = _version(meta["dataVersion"]), meta["gamePatch"]
            folder = self._folder(version)
            snapshot = Snapshot(version, patch, meta["updated"], *[
                _index(_read(folder / f"{name}.json"), version, name, patch)
                for name in ("augments", "champions", "items")
            ])
        except ERRORS:
            return None
        try:
            extra = _read(folder / "iesdev.json")
            return replace(snapshot, stats=parse_iesdev(extra, patch), stats_updated=extra["updated"])
        except ERRORS:
            return snapshot

    def _download(self, version: str, path: str) -> dict:
        return _get_json(f"{ARAM}/data/{_version(version)}/{path}.json")

    def refresh(self, previous: Snapshot | None = None) -> Refresh:
        """Run off the GUI thread. A broken update leaves the last good version live."""
        cached = previous or self.load()
        try:
            config = _get_json(f"{ARAM}/config")
            version = _version(config["dataVersion"])
            patch = str(config.get("gamePatch") or ".".join(version.split(".")[:2]))
            if cached and cached.version == version and cached.patch == patch:
                snap = cached
            else:
                resources = ("augments", "champions", "items")
                with ThreadPoolExecutor(max_workers=3) as pool:
                    docs = list(pool.map(lambda key: self._download(version, key), resources))
                indexes = [_index(doc, version, key, patch)
                           for key, doc in zip(resources, docs)]
                snap = Snapshot(version, patch, now(), *indexes)
                for key, doc in zip(resources, docs):
                    _save(self._folder(version) / f"{key}.json", doc)
                _save(self.root / "current.json", {
                    "dataVersion": version, "gamePatch": patch, "updated": snap.updated,
                })
        except ERRORS as exc:
            LOG.warning("aramgg 更新失败 %s", exc)
            return Refresh(cached, "aramgg 不可用 · 旧缓存" if cached else "aramgg 不可用 · 无缓存",
                           "全局统计未更新")
        try:
            payload = _get_json(IES)
            stats = parse_iesdev(payload, patch)
            if not stats or not stats.keys() & snap.augments.keys():
                raise ValueError("无本版本的海克斯")
            updated = now()
            _save(self._folder(version) / "iesdev.json",
                  {"updated": updated, "data": payload["data"]})
            snap = replace(snap, stats=stats, stats_updated=updated)
            status = "" if any(s.num_games is not None for s in stats.values()) else "全局场次未提供"
        except ERRORS as exc:
            LOG.warning("iesdev 更新失败 %s", exc)
            status = "iesdev 不可用 · 旧统计" if snap.stats else "iesdev 不可用"
        return Refresh(snap, "已同步", status)

    @staticmethod
    def _validate_detail(data: dict, version: str, cid: int) -> dict:
        if (data.get("dataVersion") != version or data.get("championId") != cid
                or not isinstance(data.get("champion", {}), dict)
                or data.get("champion", {}).get("id", cid) != cid
                or not isinstance(data.get("augments"), list)):
            raise ValueError("英雄详情无效或版本不一致")
        for field in ("augments", "items"):
            rows = data.get(field, [])
            if not isinstance(rows, list) or any(
                not isinstance(row, dict) or not count(row.get("id")) for row in rows
            ):
                raise ValueError(f"英雄详情 {field} 缺少有效 ID")
        return data

    def detail(self, snapshot: Snapshot, cid: int, *, offline: bool = False) -> dict | None:
        if cid not in snapshot.champions:
            return None
        version = snapshot.version
        path = self._folder(version) / "champions" / f"{cid}.json"
        try:
            return self._validate_detail(_read(path), version, cid)
        except ERRORS:
            if offline:
                return None
        data = self._download(version, f"champions/{int(cid)}")
        self._validate_detail(data, version, cid)
        _save(path, data)
        return data

    def icon(self, kind: str, entity_id: int) -> Path:
        return self.root / "icons" / kind / f"{int(entity_id)}.png"

    def ensure_icon(self, kind: str, row: dict) -> bool:
        """Only the two aramgg CDN paths explicitly advertised by the index."""
        if kind not in ("champion", "item"):
            return False
        path = self.icon(kind, row["id"])
        if path.is_file():
            return True
        url = f"https://cdn.dtodo.cn/hextech/{kind}-icons/{int(row['id'])}.png"
        if row.get("iconUrl") != url:
            return False
        try:
            response = requests.get(url, timeout=(3, 6), allow_redirects=False)
            response.raise_for_status()
            content = response.content
            if content.startswith(b"\x89PNG\r\n\x1a\n") and len(content) <= 1_000_000:
                _write(path, content)
                return True
        except ERRORS as exc:
            LOG.debug("图标不可用 %s", exc)
        return False

    def prefetch(self, snap: Snapshot) -> tuple[int, int]:
        """Optional offline preparation via published shards, then missing details."""
        version = snap.version
        try:
            manifest = self._download(version, "manifest")
            if manifest["dataVersion"] != version:
                raise ValueError("manifest 版本错误")
            shards = [e["path"][:-5] for e in manifest["files"]
                      if re.fullmatch(r"champion-shards/\d+\.json", e["path"])]
        except ERRORS:
            shards = []

        def shard(key: str) -> None:
            try:
                data = self._download(version, key)
                for cid, value in data["champions"].items():
                    cid = int(cid)
                    if cid not in snap.champions:
                        continue
                    detail = dict(value, dataVersion=data["dataVersion"], championId=cid)
                    self._validate_detail(detail, version, cid)
                    _save(self._folder(version) / "champions" / f"{cid}.json", detail)
            except ERRORS as exc:
                LOG.warning("分片不可用 %s", exc)

        def fetch(cid: int) -> dict | None:
            try:
                return self.detail(snap, cid)
            except ERRORS as exc:
                LOG.warning("英雄 %s 无法缓存 %s", cid, exc)
                return None

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(shard, shards))
            details = list(filter(None, pool.map(fetch, snap.champions)))
            ids = {r["id"] for d in details for r in d.get("items", [])}
            icons = [("champion", c) for c in snap.champions.values()]
            icons += [("item", snap.items[i]) for i in ids if i in snap.items]
            done = sum(pool.map(lambda pair: self.ensure_icon(*pair), icons))
        return len(details), done
