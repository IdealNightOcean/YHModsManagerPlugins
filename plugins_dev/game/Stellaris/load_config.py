import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def require_direct_path(path: Path) -> None:
    if path.is_symlink() or path.resolve() != Path(os.path.abspath(path)):
        raise OSError(f"Stellaris write target is redirected: {path}")


def _read_optional_file(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def write_atomic(path: Path, data: str) -> None:
    require_direct_path(path)
    with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data.encode("utf-8"))
            stream.close()
            temporary.replace(path)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)


def read_load_config(path: Path) -> tuple[bytes | None, dict]:
    previous = _read_optional_file(path)
    config = json.loads(previous) if previous is not None else {}
    if not isinstance(config, dict):
        raise ValueError("Expected a JSON object")
    config["disabled_dlcs"] = disabled_dlc_references(config)
    return previous, config


def disabled_dlc_references(options: dict) -> list[str]:
    disabled = options.get("disabled_dlcs", [])
    if not isinstance(disabled, list) or any(not isinstance(entry, str) for entry in disabled):
        raise ValueError("disabled_dlcs must be a list of file paths")
    return disabled


def write_load_config(path: Path, previous: bytes | None, config: dict) -> None:
    require_direct_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if _read_optional_file(path) != previous:
        raise ValueError("The game or launcher changed dlc_load.json while the settings were being saved")
    write_atomic(path, json.dumps(config, ensure_ascii=False, indent=2) + "\n")


def dlc_key(reference: str) -> str:
    return reference.replace("\\", "/").removeprefix("./").casefold()


def update_disabled_dlcs(disabled: list[str], changes: dict[str, bool]) -> list[str]:
    enabled_keys = {dlc_key(reference) for reference, enabled in changes.items() if enabled}
    updated = [reference for reference in disabled if dlc_key(reference) not in enabled_keys]
    disabled_keys = {dlc_key(reference) for reference in updated}
    for reference, enabled in changes.items():
        key = dlc_key(reference)
        if not enabled and key not in disabled_keys:
            updated.append(reference)
            disabled_keys.add(key)
    return updated
