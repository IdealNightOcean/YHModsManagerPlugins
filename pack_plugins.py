"""Pack example plugins using the installed SDK."""

from pathlib import Path

from yh_mods_manager_sdk.plugin_cli import main

ROOT = Path(__file__).resolve().parent


if __name__ == "__main__":
    raise SystemExit(main(ROOT / "plugins_dev", ROOT / "plugins"))
