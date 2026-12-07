import json
import sqlite3
import time
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from .dlc import scan_dlc
from .load_config import dlc_key, require_direct_path
from .mod_parser import StellarisMod
from .playset import workshop_platform_id


LAUNCHER_DATABASE_NAME = "launcher-v2.sqlite"


_RegistryKey = tuple[str, str | None]


def _registry_key(mod: StellarisMod) -> _RegistryKey:
    platform = workshop_platform_id(mod.source)
    if platform is not None:
        return platform[0], platform[2]
    if mod.source.type == "local":
        return "local", None
    raise ValueError(f"Missing or unsupported platform ID: {mod.name}")


class _ModRegistry:
    """Index registrations and resolved paths for one launcher transaction."""

    def __init__(self, db: sqlite3.Connection, user_dir: Path, keys: set[_RegistryKey]):
        self._db = db
        self._user_dir = user_dir
        self._paths: dict[Path, Path] = {}
        self._used_references = set()
        self._by_platform = defaultdict(set)
        self._by_reference = defaultdict(set)
        self._by_payload = defaultdict(set)
        if not keys:
            return

        rows = db.execute("SELECT id, source, steamId, pdxId, gameRegistryId, dirPath, archivePath FROM mods")
        for mod_id, source, steam_id, pdx_id, reference, directory, archive in rows:
            self._used_references.add(reference)
            item_id = {"steam": steam_id, "pdx": pdx_id}.get(source)
            key = (source, item_id)
            if key in keys:
                self._index(key, mod_id, reference, directory, archive)

    def _canonical_path(self, path: Path) -> Path:
        if path not in self._paths:
            self._paths[path] = path.resolve()
        return self._paths[path]

    def _index(self, key: _RegistryKey, mod_id: str, reference: str | None,
               directory: str | None, archive: str | None) -> None:
        self._by_platform[key].add(mod_id)
        self._by_reference[key, reference].add(mod_id)
        for is_archive, path in ((False, directory), (True, archive)):
            if path:
                payload = self._canonical_path(self._user_dir / path)
                self._by_payload[key, is_archive, payload].add(mod_id)

    def resolve(self, key: _RegistryKey, reference: str, mod: StellarisMod) -> str:
        payload = self._canonical_path(mod.payload)
        is_archive = payload.is_file()
        by_reference = self._by_reference.get((key, reference), set())
        by_payload = self._by_payload.get((key, is_archive, payload), set())
        candidates = by_payload & by_reference or by_payload or by_reference
        source, item_id = key
        if not candidates and item_id is not None:
            candidates = self._by_platform.get(key, set())
        if len(candidates) > 1:
            raise ValueError(f"Multiple launcher registrations match {mod.name}")
        if candidates:
            return next(iter(candidates))
        if reference in self._used_references:
            raise ValueError(f"The launcher registry reference is already in use: {reference}")

        mod_id = str(uuid4())
        steam_id = item_id if source == "steam" else None
        pdx_id = item_id if source == "pdx" else None
        directory = None if is_archive else str(payload)
        archive = str(payload) if is_archive else None
        self._db.execute(
            """INSERT INTO mods (id, gameRegistryId, source, steamId, pdxId, displayName, status,
                                 dirPath, archivePath, tags, requiredVersion, version)
               VALUES (?, ?, ?, ?, ?, ?, 'ready_to_play', ?, ?, ?, ?, ?)""",
            (mod_id, reference, source, steam_id, pdx_id, mod.name, directory, archive,
             json.dumps(mod.official_tags, ensure_ascii=False), next(iter(mod.supported_versions), None),
             mod.version or None),
        )
        self._used_references.add(reference)
        self._index(key, mod_id, reference, directory, archive)
        return mod_id


def sync_playset(user_dir: Path, name: str, entries: list[tuple[str, StellarisMod]],
                 disabled_dlcs: list[str], game_dir: Path, game_version: str) -> bool:
    """Update the manager's named local playset and report whether DLC states were written."""
    path = user_dir / LAUNCHER_DATABASE_NAME
    require_direct_path(path)
    if not path.is_file():
        raise FileNotFoundError(path)
    if path.stat().st_nlink > 1:
        raise OSError(f"Stellaris launcher database has another filesystem link: {path}")

    catalog = scan_dlc(game_dir, game_version, language=None)
    registrations = [(_registry_key(mod), reference, mod) for reference, mod in entries]
    disabled = {dlc_key(reference) for reference in disabled_dlcs}
    dlcs = {entry.paradox_id: entry.included_in_base_game or dlc_key(entry.reference) not in disabled
            for group in catalog.values() for entry in group if entry.paradox_id}
    playset_id = str(uuid5(NAMESPACE_URL, f"https://github.com/IdealNightOcean/YHModsManager/stellaris/playsets/{name}"))
    now = time.time_ns() // 1_000_000
    with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=rw", uri=True, timeout=1)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT pdxId FROM playsets WHERE id = ?", (playset_id,)).fetchone()
        if current is not None and current["pdxId"] is not None:
            raise ValueError(f"The launcher playset is linked to a Paradox account: {name}")

        registry = _ModRegistry(db, user_dir, {key for key, _, _ in registrations})
        mod_ids = [registry.resolve(key, reference, mod) for key, reference, mod in registrations]
        if len(set(mod_ids)) != len(mod_ids):
            raise ValueError("Multiple mods resolve to the same launcher mod UUID")

        if current is None:
            active = db.execute("SELECT 1 FROM playsets WHERE isActive = 1 AND isRemoved = 0").fetchone()
            db.execute(
                """INSERT INTO playsets (id, name, isActive, loadOrder, createdOn, updatedOn, syncState)
                   VALUES (?, ?, ?, 'custom', ?, ?, 'NOT_ELIGIBLE')""",
                (playset_id, name, active is None, now, now),
            )
        else:
            db.execute(
                """UPDATE playsets SET name = ?, loadOrder = 'custom', updatedOn = ?, isRemoved = 0
                   WHERE id = ?""",
                (name, now, playset_id),
            )
        db.execute("DELETE FROM playsets_mods WHERE playsetId = ?", (playset_id,))
        db.executemany(
            "INSERT INTO playsets_mods (playsetId, modId, enabled, position) VALUES (?, ?, 1, ?)",
            ((playset_id, mod_id, position) for position, mod_id in enumerate(mod_ids)),
        )

        has_dlc_table = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'playsets_dlcs'"
        ).fetchone()
        if has_dlc_table is None:
            return False

        db.execute("DELETE FROM playsets_dlcs WHERE playsetId = ?", (playset_id,))
        db.executemany(
            "INSERT INTO playsets_dlcs (playsetId, dlcId, enabled) VALUES (?, ?, ?)",
            ((playset_id, dlc_id, enabled) for dlc_id, enabled in dlcs.items()),
        )
    return True
