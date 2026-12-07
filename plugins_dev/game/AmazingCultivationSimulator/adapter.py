"""
了不起的修仙模拟器游戏适配器
实现规范化插件接口

使用SDK开发，无需主程序源码
"""

import csv
import logging
import os
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .detector import ACSDetector
from .mod_parser import ACSModParser
from .game_config import write_config
from yh_mods_manager_sdk import (
    Mod,
    GameMetadata,
    ModMetadata,
    GameAdapter,
    PluginConfig,
    GamePaths,
    I18nProtocol,
    PlatformUtils,
    ManagerCollectionProtocol,
    PluginMenuItem,
    PluginResult,
)

logger = logging.getLogger(__name__)


class ACSAdapter(GameAdapter):
    """了不起的修仙模拟器游戏适配器
    
    实现规范化插件接口：
    - 强制要求：路径验证、游戏元数据、Mod元数据、生命周期处理
    - 可选功能：自动检测
    
    遵循规则P3：使用GamePaths聚合类管理路径
    """

    def __init__(self, config: Optional[PluginConfig] = None):
        super().__init__(config)
        self._init_path_config()

    def _init_path_config(self):
        pass

    def _get_required_paths(self) -> Dict[str, str]:
        if self._config and self._config.path_validation:
            return self._config.path_validation.get_required_paths()
        return {}

    def _get_executable_paths(self) -> List[str]:
        if self._config and self._config.path_validation:
            return self._config.path_validation.get_executable_paths()
        return []

    def get_mod_parser(self, paths: GamePaths,
                       i18n: Optional["I18nProtocol"] = None) -> ACSModParser:
        return ACSModParser(
            config=self._config,
            paths=paths,
            i18n=i18n
        )

    def detect_game_version(self, paths: GamePaths) -> str:
        return ""

    def create_detector(self) -> ACSDetector:
        return ACSDetector(self._config)

    def validate_required_paths(self, paths: GamePaths) -> Tuple[bool, List[str]]:
        errors = []

        if not paths.game_dir_path:
            errors.append("Game directory path is required")
            return False, errors

        if not os.path.exists(paths.game_dir_path):
            errors.append(f"Game directory not found: {paths.game_dir_path}")
            return False, errors

        for name, rel_path in self._get_required_paths().items():
            full_path = os.path.join(paths.game_dir_path, rel_path)
            if not os.path.exists(full_path):
                errors.append(f"Required path missing: {name} ({rel_path})")

        return len(errors) == 0, errors

    def load_game_metadata(self, paths: GamePaths) -> GameMetadata:
        return super().load_game_metadata(paths)

    def load_mod_metadata(self, mod: Mod) -> ModMetadata:
        metadata = super().load_mod_metadata(mod)

        return metadata

    def on_pre_initialize(self, context: Dict[str, Any]) -> Tuple[bool, str]:
        paths_data = context.get("paths")
        if not paths_data:
            game_dir_path = context.get("game_dir_path", "")
            if not game_dir_path:
                return True, ""
            paths = GamePaths(game_dir_path=game_dir_path)
        else:
            paths = paths_data

        valid, errors = self.validate_required_paths(paths)
        if not valid:
            return False, "; ".join(errors)

        return True, ""

    def on_initialize(self, context: ManagerCollectionProtocol) -> Tuple[bool, str]:
        return super().on_initialize(context)

    def on_startup_complete(self, context: Dict[str, Any]) -> None:
        pass

    @staticmethod
    def get_menu_items() -> List[PluginMenuItem]:
        return [PluginMenuItem(id="acs_apply_order", label="应用 Mod 排序到游戏")]

    def on_menu_action(self, action_id: str, manager_collection: ManagerCollectionProtocol):
        if action_id != "acs_apply_order":
            return None
        success, error = self.write_mod_order(manager_collection)
        if not success:
            return PluginResult.error(error)
        return PluginResult.ok("Mod 排序和启用状态已应用到游戏。")

    @staticmethod
    def get_mod_order_file_path(manager_collection: ManagerCollectionProtocol) -> Optional[str]:
        config_manager = manager_collection.get_config_manager()
        if not config_manager:
            return None
        configured = config_manager.get_config_dir_path()
        if configured:
            candidate = Path(configured)
            if candidate.is_dir():
                candidate /= "GlobalData.gsave"
            if candidate.is_file():
                return str(candidate)
        game_dir = config_manager.get_game_dir_path()
        if game_dir:
            return str(Path(game_dir) / "saves" / "GlobalData.gsave")
        return None

    def write_mod_order(self, manager_collection: ManagerCollectionProtocol,
                        config_dir_path: Optional[str] = None) -> Tuple[bool, str]:
        if config_dir_path:
            path = Path(config_dir_path)
            if path.is_dir():
                path /= "GlobalData.gsave"
        else:
            selected = self.get_mod_order_file_path(manager_collection)
            if not selected:
                return False, "请先配置了不起的修仙模拟器的游戏目录。"
            path = Path(selected)
        if not path.is_file():
            return False, f"未找到游戏配置：{path}。请先启动一次游戏并保存 Mod 设置，然后退出游戏。"
        mod_manager = manager_collection.get_mod_manager()
        if not mod_manager:
            return False, "Mod 管理器不可用。"
        try:
            self._check_game_closed()
            enabled_mods = mod_manager.get_enabled_mods()
            # These accessors exist in both the SDK and released host versions;
            # some hosts expose the full list only through an all_mods property.
            all_mods = enabled_mods + mod_manager.get_disabled_mods()
            write_config(path, enabled_mods, all_mods)
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
            logger.warning("Failed to apply ACS mod order: %s", error)
            return False, f"无法应用 Mod 排序，原游戏配置未被覆盖：{error}"
        return True, ""

    @staticmethod
    def _check_game_closed():
        # The game caches global data and would overwrite external edits on exit.
        names = {"acs.exe", "amazing cultivation simulator.exe"}
        if os.name == "nt":
            result = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                                    capture_output=True, check=True, timeout=10,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            rows = csv.reader(result.stdout.decode("utf-8", errors="replace").splitlines())
            running = any(row and row[0].casefold() in names for row in rows)
        else:
            # Proton/Wine exposes the Windows executable in /proc/PID/cmdline.
            running = False
            for process in Path("/proc").glob("[0-9]*/cmdline"):
                try:
                    args = process.read_bytes().decode("utf-8", errors="replace").split("\0")
                except OSError:
                    continue
                if any(arg.replace("\\", "/").rsplit("/", 1)[-1].casefold() in names for arg in args):
                    running = True
                    break
        if running:
            raise ValueError("请先完全退出了不起的修仙模拟器，再应用 Mod 排序")

    def save_mod_order(self, manager_collection: ManagerCollectionProtocol,
                       config_dir_path: Optional[str] = None) -> Tuple[bool, str]:
        return self.write_mod_order(manager_collection, config_dir_path)

    def get_launch_executable(self, game_dir_path: str) -> Optional[str]:
        for exe_name in self._get_executable_paths():
            exe_path = os.path.join(game_dir_path, exe_name)
            if os.path.exists(exe_path):
                return exe_path
        return None

    def launch_game_native(self, manager_collection: "ManagerCollectionProtocol") -> Tuple[bool, str]:
        config_manager = manager_collection.get_config_manager()
        if not config_manager:
            return False, "config_manager not available"

        game_dir_path = config_manager.get_game_dir_path()
        if not game_dir_path:
            return False, "Game directory not configured"

        exe_path = self.get_launch_executable(game_dir_path)
        if not exe_path or not os.path.exists(exe_path):
            return False, "ACS executable not found"

        return self._launch_with_order(
            manager_collection, lambda: PlatformUtils.launch_executable(exe_path, working_dir=game_dir_path)
        )

    def launch_game_steam(self, manager_collection: "ManagerCollectionProtocol") -> Tuple[bool, str]:
        return self._launch_with_order(
            manager_collection, lambda: PlatformUtils.launch_steam_url(self.game_steam_app_id)
        )

    def _launch_with_order(self, manager_collection: ManagerCollectionProtocol,
                           launch: Callable[[], PluginResult]) -> Tuple[bool, str]:
        success, error = self.write_mod_order(manager_collection)
        if not success:
            return False, error
        result = launch()
        return result.success, result.message
