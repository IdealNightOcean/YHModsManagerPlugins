import os
from pathlib import Path

from yh_mods_manager_sdk import GameDetectorBase, GamePaths, Platform


def _documents() -> Path:
    if Platform.current() == Platform.WINDOWS:
        import winreg

        try:
            key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as folders:
                value, _ = winreg.QueryValueEx(folders, "Personal")
            return Path(os.path.expandvars(value))
        except OSError:
            pass
    return Path.home() / "Documents"


def user_directory(paths: GamePaths) -> Path:
    if paths.game_config_dir_path:
        return Path(paths.game_config_dir_path)
    if paths.game_dir_path:
        game_dir = Path(paths.game_dir_path)
        try:
            override = (game_dir / "userdir.txt").read_text(encoding="utf-8-sig").strip()
            if override:
                return game_dir / override
        except (OSError, UnicodeError):
            pass
    if Platform.current() == Platform.LINUX:
        data_home = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
        return Path(data_home) / "Paradox Interactive" / "Stellaris"
    return _documents() / "Paradox Interactive" / "Stellaris"


class StellarisDetector(GameDetectorBase):
    def __init__(self, config):
        self._config = config
        self.STEAM_APP_ID = config.game_info.steam_app_id

    def detect_game_dir_paths(self) -> GamePaths:
        paths = super().detect_game_dir_paths()
        user_dir = user_directory(paths)
        return paths.with_paths(
            game_config_dir_path=str(user_dir) if user_dir.is_dir() else "",
            local_mod_dir_path=str(user_dir / "mod") if (user_dir / "mod").is_dir() else "",
            default_save_dir_path=str(user_dir / "save games") if (user_dir / "save games").is_dir() else "",
        )
