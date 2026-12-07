import json
import math
import re
from collections import defaultdict
from pathlib import Path

from yh_mods_manager_sdk import Mod, ModIdentity, ModIssueStatus, ModProfile, ModSource

from .load_config import write_atomic


_PLATFORM_IDS = {"steam": ("steam", "steamId"), "paradox": ("pdx", "pdxId")}


def workshop_platform_id(source: ModSource) -> tuple[str, str, str] | None:
    provider = _PLATFORM_IDS.get(source.provider)
    if source.type == "workshop" and provider and re.fullmatch(r"[1-9][0-9]*", source.item_id or ""):
        launcher_source, field = provider
        return launcher_source, field, source.item_id
    return None


def export_playset(path: Path, name: str, profile: ModProfile) -> list[str]:
    mods = []
    omitted = []
    seen = set()
    for mod_id in profile.mod_order:
        reference = profile.mod_references[mod_id]
        source = ModSource.from_dict(reference["source"])
        if source.type == "builtin":
            continue
        title = reference.get("name") or mod_id
        platform = workshop_platform_id(source)
        if platform is None:
            omitted.append(title)
            continue
        _, field, item_id = platform
        key = field, item_id
        if key in seen:
            raise ValueError(f"Duplicate {field} {item_id}: {title}")
        seen.add(key)
        mods.append({"displayName": title, "enabled": True, "position": len(mods), field: item_id})
    payload = {"game": "stellaris", "name": name, "mods": mods}
    write_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return omitted


def import_playset(path: Path, game_id: str, installed_mods: list[Mod]) -> tuple[str, ModProfile]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("game") != "stellaris":
        raise ValueError("Expected a Stellaris Paradox Launcher playset")
    name, mods = data.get("name"), data.get("mods")
    if not isinstance(name, str) or not name.strip() or not isinstance(mods, list):
        raise ValueError("A playset requires a name and a mods array")

    installed_by_source = defaultdict(list)
    for mod in installed_mods:
        if mod.source.type == "workshop" and not mod.has_issue(ModIssueStatus.INCOMPLETE):
            installed_by_source[mod.source].append(mod)

    enabled_entries = []
    seen = set()
    for index, entry in enumerate(mods, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"Invalid playset entry {index}")
        title, enabled, position = entry.get("displayName"), entry.get("enabled"), entry.get("position")
        version = entry.get("version", "")
        if (not isinstance(title, str) or type(enabled) is not bool or type(position) not in (int, float)
                or isinstance(position, float) and not math.isfinite(position) or not isinstance(version, str)):
            raise ValueError(f"Invalid name, position, enabled state, or version in playset entry {index}")

        sources = []
        for provider, (_, field) in _PLATFORM_IDS.items():
            if field not in entry:
                continue
            item_id = entry[field]
            if not isinstance(item_id, str) or not re.fullmatch(r"[1-9][0-9]*", item_id):
                raise ValueError(f"Invalid {field} in playset entry {index}")
            source = ModSource("workshop", provider, item_id)
            if source in seen:
                raise ValueError(f"Duplicate {field} {item_id}: {title}")
            seen.add(source)
            sources.append(source)
        if not sources:
            raise ValueError(f"No Steam or Paradox Mods ID in playset entry {index}")
        if enabled:
            enabled_entries.append((position, sources[0], title, version))

    references = {}
    for _, source, title, version in sorted(enabled_entries, key=lambda entry: entry[0]):
        candidates = installed_by_source[source]
        matching_version = [mod for mod in candidates if version and mod.version == version]
        matches = matching_version or candidates
        if len(matches) > 1:
            raise ValueError(f"Multiple installed mods match {title} ({source.provider} {source.item_id})")
        if matches:
            mod = matches[0]
        else:
            prefix = "ugc" if source.is_steam_workshop else "pdx"
            reference = f"mod/{prefix}_{source.item_id}.mod"
            identity = ModIdentity((reference,))
            mod = Mod(id=identity.to_mod_id(source), name=title, original_id=reference,
                      source=source, identity=identity, version=version)
        references[mod.id] = mod.to_reference()

    return name.strip(), ModProfile(game_id=game_id, mod_order=list(references), mod_references=references)
