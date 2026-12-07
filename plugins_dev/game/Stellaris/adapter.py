import json
import os
import re
import sqlite3
import subprocess
from functools import partial
from pathlib import Path, PurePosixPath

from yh_mods_manager_sdk import (
    GameAdapter, GamePaths, GameSettingChoice, ModProfile, Platform, PluginPage, PluginPageContext,
    ProfileExport, ProfileImporter, VersionCompatibilityAnalyzer,
)

from .descriptor import Descriptor, MANAGED_HEADER
from .detector import StellarisDetector, user_directory
from .dlc import scan_dlc
from .launcher_db import LAUNCHER_DATABASE_NAME, sync_playset
from .load_config import disabled_dlc_references, read_load_config, require_direct_path, write_atomic, write_load_config
from .mod_parser import StellarisMod, StellarisModParser
from .playset import export_playset, import_playset


_SYNC_SETTING = "playset_sync"
_DEFAULT_SYNC = "both"


def _matches_supported_version(game_version: str, supported_version: str) -> bool:
    current = game_version.casefold().removeprefix("v")
    supported = supported_version.casefold().removeprefix("v")
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", supported):
        supported += ".*"
    # A trailing wildcard also accepts a game version without that component.
    suffix = r"(?:\..*)?" if supported.endswith(".*") else ""
    pattern = ".*".join(map(re.escape, re.split(r"\*+", supported.removesuffix(".*"))))
    return re.fullmatch(pattern + suffix, current) is not None


def _registry_entry(mod: StellarisMod, user_dir: Path) -> tuple[str, str | None]:
    reference = PurePosixPath(mod.original_id)
    if (reference.parent != PurePosixPath("mod") or reference.suffix.lower() != ".mod"
            or "\\" in reference.name):
        raise ValueError(f"Invalid Stellaris mod reference: {mod.original_id}")
    if mod.payload is None or mod.descriptor is None or not mod.payload.exists():
        raise ValueError(f"Mod files are missing: {mod.name}")

    payload = mod.payload.resolve()
    for filename in (reference.name, f"yhmm_registered_{reference.name}"):
        registry_file = user_dir / "mod" / filename
        try:
            existing = Descriptor.read(registry_file)
        except FileNotFoundError:
            return f"mod/{filename}", mod.descriptor.for_payload(payload)
        except ValueError:
            continue
        if existing.text.startswith(MANAGED_HEADER):
            content = mod.descriptor.for_payload(payload)
            return f"mod/{filename}", None if existing.text == content else content
        target = existing.payload(user_dir)
        if target is not None and target.resolve() == payload:
            return f"mod/{filename}", None
    raise ValueError(f"Descriptor name is already in use: {mod.original_id}")


def _register_mods(user_dir: Path, mods: list[StellarisMod]) -> list[tuple[str, StellarisMod]]:
    entries: dict[str, tuple[StellarisMod, str | None]] = {}
    for mod in mods:
        if mod.source.type == "builtin":
            continue
        reference, content = _registry_entry(mod, user_dir)
        if reference in entries:
            raise ValueError(f"Multiple mods use the same descriptor: {reference}")
        entries[reference] = mod, content
    if any(content is not None for _, content in entries.values()):
        directory = user_dir / "mod"
        require_direct_path(directory)
        directory.mkdir(parents=True, exist_ok=True)
    for reference, (_, content) in entries.items():
        if content is not None:
            write_atomic(user_dir / reference, content)
    return [(reference, mod) for reference, (mod, _) in entries.items()]


class StellarisAdapter(GameAdapter):
    def create_detector(self) -> StellarisDetector:
        return StellarisDetector(self._config)

    def validate_game_dir_path(self, path: str) -> bool:
        return bool(path and self._executable(Path(path)))

    def validate_required_paths(self, paths: GamePaths) -> tuple[bool, list[str]]:
        if self.validate_game_dir_path(paths.game_dir_path):
            return True, []
        return False, ["Stellaris executable not found"]

    def _executable(self, game_dir: Path) -> Path | None:
        for item in self._config.path_validation.get_executable_paths():
            path = game_dir / item
            if path.is_file():
                return path.resolve()
        return None

    def detect_game_version(self, paths: GamePaths) -> str:
        if paths.game_dir_path:
            try:
                version_file = Path(paths.game_dir_path) / self._config.path_validation.version_file
                data = json.loads(version_file.read_text(encoding="utf-8-sig"))
                if isinstance(data, dict):
                    version = data.get("rawVersion") or data.get("version")
                    match = re.search(r"\b\d+(?:\.\d+)+", str(version).lstrip("vV"))
                    if match:
                        return match[0]
            except (OSError, ValueError):
                pass
        return paths.game_version

    def load_game_metadata(self, paths: GamePaths):
        return super().load_game_metadata(paths.with_version(self.detect_game_version(paths)))

    def get_mod_parser(self, paths: GamePaths, i18n=None) -> StellarisModParser:
        return StellarisModParser(self._config, paths.with_version(self.detect_game_version(paths)), i18n)

    def create_background_analyzer(self) -> VersionCompatibilityAnalyzer:
        return VersionCompatibilityAnalyzer(matches_version=_matches_supported_version)

    def get_default_profile_options(self, paths: GamePaths) -> dict:
        _, config = read_load_config(user_directory(paths) / "dlc_load.json")
        return {"disabled_dlcs": config["disabled_dlcs"]}

    @staticmethod
    def _translate(manager_collection, key, *args):
        translation_key = f"plugin.Stellaris.{key}"
        i18n = manager_collection.get_i18n()
        return i18n.tr(translation_key, *args) if i18n else translation_key

    def get_profile_export(self, manager_collection) -> ProfileExport:
        label = partial(self._translate, manager_collection)

        def write(name, profile, path):
            disabled = disabled_dlc_references(profile.game_options)
            omitted = export_playset(Path(path), name, profile)
            notes = []
            if omitted:
                notes.append(label("playset_export_omitted", len(omitted), ", ".join(omitted[:5])))
            if disabled:
                notes.append(label("playset_export_dlc"))
            return "\n".join(notes)

        return ProfileExport(label("playset_export"), write)

    def get_profile_import(self, manager_collection) -> ProfileImporter:
        def read(path):
            mods = manager_collection.get_mod_manager().get_all_mods()
            return import_playset(Path(path), self.game_id, mods)

        return ProfileImporter(self._translate(manager_collection, "playset_import"), read)

    def get_game_setting_choices(self, manager_collection) -> list[GameSettingChoice]:
        label = partial(self._translate, manager_collection)
        return [GameSettingChoice(
            _SYNC_SETTING, label("playset_sync_setting"),
            tuple((mode, label(f"playset_sync_{mode}")) for mode in ("both", "save", "launch", "off")),
            _DEFAULT_SYNC,
        )]

    def on_profile_saved(self, manager_collection, name: str, profile: ModProfile) -> str:
        config_manager = manager_collection.get_config_manager()
        mod_manager = manager_collection.get_mod_manager()
        if config_manager is None or mod_manager is None:
            return ""
        if config_manager.get_game_setting(_SYNC_SETTING, _DEFAULT_SYNC) not in ("both", "save"):
            return ""
        paths = config_manager.get_game_paths()
        if not paths.game_dir_path:
            return ""
        user_dir = user_directory(paths)
        if not (user_dir / LAUNCHER_DATABASE_NAME).is_file():
            return self._translate(manager_collection, "playset_database_missing")
        try:
            mods = [mod for mod_id in profile.mod_order if (mod := mod_manager.get_mod_by_id(mod_id)) is not None]
            disabled = disabled_dlc_references(profile.game_options)
            entries = _register_mods(user_dir, mods)
        except (OSError, ValueError) as error:
            return self._translate(manager_collection, "playset_sync_failed", str(error))
        return self._sync_launcher_playset(manager_collection, paths, user_dir, name, entries, disabled)

    def _sync_launcher_playset(self, manager_collection, paths: GamePaths, user_dir: Path, name: str,
                               entries: list[tuple[str, StellarisMod]], disabled: list[str]) -> str:
        label = partial(self._translate, manager_collection)
        try:
            dlcs_written = sync_playset(
                user_dir, name, entries, disabled, Path(paths.game_dir_path), self.detect_game_version(paths),
            )
        except FileNotFoundError:
            return label("playset_database_missing")
        except (OSError, ValueError, sqlite3.Error) as error:
            return label("playset_sync_failed", str(error))
        if not dlcs_written and disabled:
            return label("playset_dlc_table_missing")
        return ""

    def save_mod_order(self, manager_collection, config_dir_path: str = None) -> tuple[bool, str]:
        config_manager = manager_collection.get_config_manager()
        mod_manager = manager_collection.get_mod_manager()
        if config_manager is None or mod_manager is None:
            return False, "Stellaris configuration or mod manager is unavailable"
        paths = config_manager.get_game_paths()
        user_dir = Path(config_dir_path) if config_dir_path else user_directory(paths)
        profile = config_manager.get_active_profile()
        options = profile.game_options if profile is not None else {}
        name = config_manager.get_last_profile_name() if profile is not None else ""
        try:
            entries, disabled = self._write_mod_order(user_dir, mod_manager.get_enabled_mods(), options)
        except (OSError, ValueError) as error:
            return False, f"Unable to write {user_dir / 'dlc_load.json'}: {error}"
        if name and paths.game_dir_path and config_manager.get_game_setting(_SYNC_SETTING, _DEFAULT_SYNC) in ("both", "launch"):
            return True, self._sync_launcher_playset(manager_collection, paths, user_dir, name, entries, disabled)
        return True, ""

    @staticmethod
    def _write_mod_order(
        user_dir: Path, enabled_mods: list[StellarisMod], options: dict,
    ) -> tuple[list[tuple[str, StellarisMod]], list[str]]:
        config_path = user_dir / "dlc_load.json"
        previous, config = read_load_config(config_path)
        if "disabled_dlcs" in options:
            config["disabled_dlcs"] = disabled_dlc_references(options)
        entries = _register_mods(user_dir, enabled_mods)
        config["enabled_mods"] = [reference for reference, _ in entries]
        write_load_config(config_path, previous, config)
        return entries, config["disabled_dlcs"]

    def launch_game_native(self, manager_collection) -> tuple[bool, str]:
        return self._launch(manager_collection, steam=False)

    def launch_game_steam(self, manager_collection) -> tuple[bool, str]:
        return self._launch(manager_collection, steam=True)

    def _launch(self, manager_collection, *, steam: bool) -> tuple[bool, str]:
        config_manager = manager_collection.get_config_manager()
        if config_manager is None:
            return False, "Stellaris configuration is unavailable"
        paths = config_manager.get_game_paths()
        if not paths.game_dir_path:
            return False, "Stellaris installation directory is required"
        game_dir = Path(paths.game_dir_path).resolve()
        exe = self._executable(game_dir)
        if exe is None:
            return False, f"Stellaris executable not found in {game_dir}"
        user_dir = user_directory(paths).resolve()
        success, message = self.save_mod_order(manager_collection, str(user_dir))
        if not success:
            return False, message

        # The Paradox launcher can replace dlc_load.json with its active playset when it runs.
        env = os.environ.copy()
        if steam:
            env.update(SteamAppId=self.game_steam_app_id, SteamGameId=self.game_steam_app_id)
        flags = subprocess.DETACHED_PROCESS if Platform.current() == Platform.WINDOWS else 0
        try:
            subprocess.Popen([str(exe), f"-userdir={user_dir.as_posix()}"], cwd=game_dir, env=env, creationflags=flags)
        except OSError as error:
            return False, str(error)
        return True, message

    def get_pages(self, manager_collection) -> list[PluginPage]:
        def label(key, *args):
            translated = self._translate(manager_collection, key, *args)
            return translated if translated != f"plugin.Stellaris.{key}" else ""

        return [PluginPage(
            "stellaris_dlc", label("dlc_page"), partial(self._create_dlc_page, manager_collection, label),
            details_signal=lambda widget: getattr(widget, "details_changed", None), before_mod_sort=True,
        )]

    def _create_dlc_page(self, manager_collection, label, context: PluginPageContext):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QLabel

        from .dlc_page import StellarisDlcPage

        config_manager = manager_collection.get_config_manager()
        paths = config_manager.get_game_paths() if config_manager else GamePaths()
        message = "game_dir_required"
        if self.validate_game_dir_path(paths.game_dir_path):
            categories = scan_dlc(Path(paths.game_dir_path), self.detect_game_version(paths), config_manager.get_language())
            if categories:
                return StellarisDlcPage(categories, label, context)
            message = "dlc_empty"
        placeholder = QLabel(label(message))
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder.setWordWrap(True)
        return placeholder

