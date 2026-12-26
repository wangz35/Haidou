"""Cache Taiwanese display names against one validated, Simplified Chinese snapshot."""

from __future__ import annotations

from collections import Counter, defaultdict
import ctypes
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import sys
import unicodedata

from data_fetcher import ARAM, ERRORS, Snapshot, _get_json, _index, _read, _save, _version


LOCALE = "zh-TW"
RESOURCES = ("champions", "augments", "items")
# Same two shop items as aramkit.item_catalog, localized for patch 16.24 only.
_EXTRA_ITEMS = {3039: "終末戰戟", 124011: "破曉綻放之劍"}


@lru_cache(maxsize=1)
def _nls_mapper():
    if sys.platform != "win32":
        return None
    from ctypes import wintypes as wt

    try:
        mapper = ctypes.WinDLL("kernel32").LCMapStringEx
    except (OSError, AttributeError):
        return None
    mapper.argtypes = [wt.LPCWSTR, wt.DWORD, wt.LPCWSTR, ctypes.c_int, wt.LPWSTR,
                       ctypes.c_int, wt.LPVOID, wt.LPVOID, ctypes.c_ssize_t]
    mapper.restype = ctypes.c_int
    return mapper


def _simplify(text: str) -> str:
    """RapidOCR may output simplified glyphs even for a Taiwanese game title."""
    mapper = _nls_mapper()
    if mapper is None:
        return text
    out = ctypes.create_unicode_buffer(2 * len(text) + 1)
    # LCMAP_SIMPLIFIED_CHINESE. Pass -1 to include the terminating NUL.
    n = mapper(LOCALE, 0x02000000, text, -1, out, len(out), None, None, 0)
    return out.value if n > 1 else text


def _normalize(text: str) -> str:
    # Match the exact OCR comparison. Punctuation can distinguish two augments.
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


@dataclass(frozen=True, slots=True)
class TaiwanNames:
    champions: dict[int, dict]
    augments: dict[int, str]
    items: dict[int, str]

    def ocr_aliases(self, snap: Snapshot) -> dict[str, str]:
        """Map Taiwanese text to the existing canonical labels, never to another ID."""
        canonical = Counter(_normalize(row["name"]) for row in snap.augments.values())
        owners = defaultdict(set)
        candidates = {}
        for aid, row in snap.augments.items():
            owners[_normalize(row["name"])].add(aid)
            name = self.augments.get(aid)
            if not name or row.get("enabled") is False:
                continue
            for label in (name, _simplify(name)):
                owners[_normalize(label)].add(aid)
                candidates[label] = row["name"]
        return {label: name for label, name in candidates.items()
                if len(owners[_normalize(label)]) == 1 and canonical[_normalize(name)] == 1}


def _text(value, *, allow_empty=False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise ValueError("繁中名称缺失")
    return value.strip()


def _validate_ids(snap: Snapshot, key: str, doc: dict) -> dict[int, dict]:
    if doc.get("locale") != LOCALE or doc.get("gamePatch") != snap.patch:
        raise ValueError(f"{key} 语言或补丁不匹配")
    rows = _index(doc, snap.version, key, snap.patch)
    original = getattr(snap, key)
    if rows.keys() != original.keys():
        raise ValueError(f"{key} ID 集合不匹配")
    for rid, row in rows.items():
        ref = original[rid]
        if key == "champions" and (not row.get("alias") or row["alias"] != ref.get("alias")):
            raise ValueError(f"英雄 {rid} 英文别名不匹配")
        if key == "augments" and (
            not row.get("key") or row["key"] != ref.get("key")
            or type(row.get("rarity")) is not int or row["rarity"] != ref.get("rarity")
            or row.get("rarityName") != ref.get("rarityName")
        ):
            raise ValueError(f"海克斯 {rid} 标识或品质不匹配")
    return rows


def _decode(snap: Snapshot, saved: dict) -> TaiwanNames:
    """Ensure even a cached bundle is complete before exposing any of its names."""
    if (saved.get("locale") != LOCALE or saved.get("gamePatch") != snap.patch
            or saved.get("dataVersion") != snap.version):
        raise ValueError("繁中缓存语言或版本错误")
    extra = _EXTRA_ITEMS if snap.patch == "16.24" else {}
    for resource in RESOURCES:
        ids = set(getattr(snap, resource))
        if resource == "items":
            ids.update(extra)
        rows = saved[resource]
        if not isinstance(rows, dict) or rows.keys() != {str(i) for i in ids}:
            raise ValueError(f"繁中 {resource} 缓存不完整")
    champions = {int(i): {"name": _text(row["name"]), "title": _text(row["title"])}
                 for i, row in saved["champions"].items()}
    augments = {int(i): _text(name) for i, name in saved["augments"].items()}
    # Item 2008 is an unnamed placeholder in both locales.
    items = {int(i): _text(name, allow_empty=snap.items.get(int(i), {}).get("name") == "")
             for i, name in saved["items"].items()}
    return TaiwanNames(champions, augments, items)


class LanguageStore:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _path(self, snap: Snapshot) -> Path:
        return self.root / _version(snap.version) / f"{LOCALE}.json"

    def load(self, snap: Snapshot) -> TaiwanNames | None:
        try:
            return _decode(snap, _read(self._path(snap)))
        except ERRORS:
            return None

    def refresh(self, snap: Snapshot) -> TaiwanNames:
        cached = self.load(snap)
        if cached is not None:
            return cached
        base = f"{ARAM}/data/{_version(snap.version)}/{LOCALE}"
        return self.install(snap, {key: _get_json(f"{base}/{key}.json") for key in RESOURCES})

    def install(self, snap: Snapshot, docs: dict[str, dict]) -> TaiwanNames:
        path = self._path(snap)
        indexes = {key: _validate_ids(snap, key, docs[key]) for key in RESOURCES}
        names = {key: {str(i): row["name"] for i, row in indexes[key].items()}
                 for key in ("augments", "items")}
        if snap.patch == "16.24":
            for iid, name in _EXTRA_ITEMS.items():
                names["items"].setdefault(str(iid), name)
        bundle = {
            "locale": LOCALE, "dataVersion": snap.version, "gamePatch": snap.patch,
            "champions": {str(i): {"name": _text(row["name"]), "title": _text(row["title"])}
                          for i, row in indexes["champions"].items()},
            **names,
        }
        result = _decode(snap, bundle)
        _save(path, bundle)
        return result
