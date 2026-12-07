"""Read and update ACS GlobalData.gsave without losing unrelated player data."""

import base64
import copy
import hashlib
import json
import os
import tempfile
from pathlib import Path

from yh_mods_manager_sdk import ModType

from ._aes import AES128


# Assets.USecurity.AES in Assembly-CSharp-firstpass.dll:
# Rfc2898DeriveBytes(string, salt) defaults to SHA-1 / 1000 iterations;
# KeyLength=128, CipherMode.CBC, PaddingMode.Zeros, followed by Base64.
_KEY = hashlib.pbkdf2_hmac("sha1", b"asdqweerqtfaga132141",
                           b"XhSG9hLyZ7T~Ge3@", 1000, dklen=16)
_IV = b"~8YSi0Xv2@|{aDfb"


def decode_config(raw: bytes) -> dict:
    ciphertext = base64.b64decode(b"".join(raw.split()), validate=True)
    if not ciphertext or len(ciphertext) % 16:
        raise ValueError("GlobalData.gsave 的加密数据长度无效")
    plaintext = AES128(_KEY).cbc(ciphertext, _IV, decrypt=True).rstrip(b"\0")
    data = json.loads(plaintext.decode("utf-8-sig"))
    if not isinstance(data, dict) or not isinstance(data.get("WorkShopInfos"), dict):
        raise ValueError("GlobalData.gsave 缺少有效的 WorkShopInfos，无法识别此配置格式")
    if any(not isinstance(record, dict) for record in data["WorkShopInfos"].values()):
        raise ValueError("WorkShopInfos 包含无效的 Mod 记录")
    return data


def encode_config(data: dict) -> bytes:
    plaintext = json.dumps(data, ensure_ascii=False, separators=(",", ":"),
                           allow_nan=False).encode("utf-8")
    plaintext += b"\0" * (-len(plaintext) % 16)
    return base64.b64encode(AES128(_KEY).cbc(plaintext, _IV))


def mono_string_hash(value: str) -> str:
    """Unity's bundled Mono String.GetHashCode: signed int32 over UTF-16 units."""
    result = 0
    utf16 = value.encode("utf-16le")
    for offset in range(0, len(utf16), 2):
        result = (result * 31 + int.from_bytes(utf16[offset:offset + 2], "little")) & 0xFFFFFFFF
    return str(result if result < 0x80000000 else result - 0x100000000)


def mod_identity(mod):
    """Use Info.json's Name + ID + local flag, as ModsMgr.GetMod does.

    Workshop folder IDs and manager IDs are not interchangeable with Info.json ID.
    Re-read metadata here so a broken/stale scanned mod cannot write a wrong key.
    """
    if mod.source.type not in ("local", "workshop"):
        raise ValueError(f"不支持的 Mod 类型：{mod.id}")
    path = Path(mod.path)
    # The game's Info.json uses an uppercase I; Windows tolerates the parser's
    # lowercase spelling, but Proton/Linux filesystems may be case sensitive.
    metadata_path = path / "Info.json"
    if not metadata_path.is_file():
        metadata_path = path / "info.json"
    with metadata_path.open(encoding="utf-8-sig") as file:
        metadata = json.load(file)
    if not isinstance(metadata, dict):
        raise ValueError(f"Mod 元数据必须是 JSON 对象：{metadata_path}")
    name = metadata.get("Name")
    game_id = metadata.get("ID")
    if not isinstance(name, str) or not name:
        raise ValueError(f"Mod 缺少有效的 Name：{metadata_path}")
    if game_id is not None and not isinstance(game_id, (str, int)):
        raise ValueError(f"Mod 的 ID 格式无效：{metadata_path}")
    local = mod.source.type == "local"
    key = mono_string_hash(name + (str(game_id) if game_id is not None else "") +
                           ("1" if local else "0"))
    return key, str(path.resolve()), local


def update_mods(data: dict, enabled_mods, all_mods) -> dict:
    updated = copy.deepcopy(data)
    records = updated["WorkShopInfos"]
    enabled = {mod.id: rank for rank, mod in enumerate(enabled_mods)}
    if len(enabled) != len(enabled_mods):
        raise ValueError("启用列表包含重复的 Mod")
    if not set(enabled).issubset({mod.id for mod in all_mods}):
        raise ValueError("启用列表与扫描结果不一致，请重新扫描 Mod")
    seen = set()
    for mod in all_mods:
        key, path, local = mod_identity(mod)
        if key in seen:
            raise ValueError(f"多个 Mod 使用相同的游戏标识：{mod.id}，请移除重复副本")
        seen.add(key)
        record = records.setdefault(key, {})
        # Keep unscanned records (including built-in creation mods) intact.
        # "enble" is the actual, misspelled field in the game's serializer.
        record.update(enble=mod.id in enabled, path=path, local=local)
        if mod.id in enabled:
            record["sort"] = enabled[mod.id]
    return updated


def write_config(path: Path, enabled_mods, all_mods) -> bool:
    """Validate first, then back up the exact original bytes and replace atomically.

    Never fabricate an empty GlobalData: it also contains UserKey and global
    progress. Returns False for a no-op. Backup is the previous successful state.
    """
    backup_path = path.with_name(path.name + ".yhmm.bak")
    for target in (path, backup_path):
        if target.is_symlink() or target.resolve() != Path(os.path.abspath(target)):
            raise OSError(f"游戏配置路径指向其他位置：{target}")
    original = path.read_bytes()
    data = decode_config(original)
    updated = update_mods(data, enabled_mods, all_mods)
    if data == updated:
        return False
    encoded = encode_config(updated)
    if decode_config(encoded) != updated:
        raise ValueError("配置写回校验失败")
    temporary = None
    backup_temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".yh_acs_", delete=False) as file:
            temporary = Path(file.name)
            file.write(encoded)
            file.flush()
            os.fsync(file.fileno())
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".yh_acs_backup_", delete=False) as file:
            backup_temporary = Path(file.name)
            file.write(original)
            file.flush()
            os.fsync(file.fileno())
        if path.read_bytes() != original:
            raise ValueError("游戏配置在写入期间发生变化，请关闭游戏后重试")
        os.replace(backup_temporary, backup_path)
        os.replace(temporary, path)
        return True
    finally:
        for candidate in (temporary, backup_temporary):
            if candidate is not None:
                candidate.unlink(missing_ok=True)
