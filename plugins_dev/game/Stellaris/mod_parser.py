import logging
import re
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile

from yh_mods_manager_sdk import Mod, ModIdentity, ModParserBase, ModSource, ModType

from .descriptor import Descriptor, MANAGED_HEADER
from .detector import user_directory


logger = logging.getLogger(__name__)
_STEAM_ID = re.compile(r"[0-9]+")
_STEAM_DESCRIPTOR = re.compile(r"ugc_([0-9]+)\.mod", re.IGNORECASE)
_PARADOX_DESCRIPTOR = re.compile(r"pdx_([0-9]+)\.mod", re.IGNORECASE)


@dataclass
class StellarisMod(Mod):
    payload: Path | None = None
    descriptor: Descriptor | None = None


def _entries(directory: Path) -> list[Path]:
    try:
        return sorted(directory.iterdir())
    except FileNotFoundError:
        return []
    except OSError as error:
        logger.warning("Unable to scan %s: %s", directory, error)
        return []


def read_descriptor(path: Path) -> Descriptor | None:
    try:
        if path.suffix.lower() == ".zip":
            return Descriptor.read_zip(path)
        return Descriptor.read(path)
    except (FileNotFoundError, KeyError):
        return None
    except (OSError, ValueError, BadZipFile, RuntimeError) as error:
        logger.warning("Unable to read Stellaris descriptor %s: %s", path, error)
        return None


class StellarisModParser(ModParserBase):
    def scan_all_mods(self) -> list[Mod]:
        mods: list[Mod] = []
        by_id: dict[str, Mod] = {}
        user_dir = user_directory(self.paths)
        registry = (user_dir / "mod").resolve()
        workshop = Path(self.workshop_dir_path).resolve() if self.workshop_dir_path else None
        workshop_items = set()
        if workshop is not None:
            for item in _entries(workshop):
                if item.is_dir() and _STEAM_ID.fullmatch(item.name):
                    source = ModSource("workshop", "steam", item.name)
                    mod = self._parse_mod(str(item), ModType.WORKSHOP, source)
                    if mod:
                        workshop_items.add(item.resolve())
                        self._add_mod(mods, by_id, mod)

        roots = [registry]
        if self.local_mod_dir_path:
            local = Path(self.local_mod_dir_path).resolve()
            if local != registry and local != workshop:
                roots.append(local)
        entries = [(root, _entries(root)) for root in roots]
        registered = set(workshop_items)
        for root, children in entries:
            for path in children:
                if path.suffix.lower() != ".mod" or not path.is_file():
                    continue
                mod = self._parse_registered(path, user_dir, root == registry)
                if mod is None:
                    continue
                payload = mod.payload.resolve()
                if payload not in registered and workshop_items.isdisjoint(payload.parents):
                    registered.add(payload)
                    self._add_mod(mods, by_id, mod)

        for _, children in entries:
            for path in children:
                if not (path.is_dir() or (path.suffix.lower() == ".zip" and path.is_file())):
                    continue
                payload = path.resolve()
                if payload in registered:
                    continue
                mod = self._parse_mod(str(path), registry=registry)
                if mod:
                    registered.add(payload)
                    self._add_mod(mods, by_id, mod)
        return mods

    def _parse_registered(self, path: Path, user_dir: Path, in_registry: bool) -> StellarisMod | None:
        outer = read_descriptor(path)
        if outer is None or outer.text.startswith(MANAGED_HEADER):
            return None
        payload = outer.payload(user_dir)
        if payload is None:
            uses_archive = bool(outer.get("archive"))
            sibling = path.with_suffix(".zip" if uses_archive else "")
            if (uses_archive and sibling.is_file()) or (not uses_archive and sibling.is_dir()):
                payload = sibling
        if payload is None:
            return None
        resolved = payload.resolve()
        # A bare registration may point to a folder outside the configured mod roots.
        # Give the host the registration file for its generic delete action in that case.
        display_path = payload if path.parent in resolved.parents else path
        name = path.name if in_registry else f"yhmm_external_{path.name}"
        source = self._registered_source(path.name, resolved)
        inner = self._payload_descriptor(payload)
        return self._make_mod(name, payload, inner or outer, source, display_path)

    @staticmethod
    def _registered_source(filename: str, payload: Path) -> ModSource:
        match = _STEAM_DESCRIPTOR.fullmatch(filename)
        if match:
            folder = payload if payload.is_dir() else payload.parent
            steam_layout = ("workshop", "content", "281990", match[1])
            if tuple(part.casefold() for part in folder.parts[-4:]) == steam_layout:
                return ModSource("workshop", "steam", match[1])
        match = _PARADOX_DESCRIPTOR.fullmatch(filename)
        return ModSource("workshop", "paradox", match[1]) if match else ModSource()

    def _parse_mod(self, mod_path: str, mod_type: ModType = ModType.LOCAL,
                   source: ModSource | None = None, *, registry: Path | None = None) -> StellarisMod | None:
        path = Path(mod_path)
        source = source or ModSource()
        if source.is_steam_workshop:
            name = f"ugc_{source.item_id}.mod"
            user_dir = user_directory(self.paths)
            outer = read_descriptor(user_dir / "mod" / name)
            target = outer.payload(user_dir) if outer else None
            if target is not None and target.is_file() and path.resolve() in target.resolve().parents:
                descriptor = self._payload_descriptor(target) or self._payload_descriptor(path) or outer
                return self._make_mod(name, target, descriptor, source, path)

            children = _entries(path)
            archives = [item for item in children if item.is_file() and item.suffix.lower() == ".zip"]
            folder_descriptor = self._payload_descriptor(path)
            if len(archives) == 1 and not any(item.is_dir() for item in children):
                archive = archives[0]
                descriptor = self._payload_descriptor(archive) or folder_descriptor
                if descriptor:
                    return self._make_mod(name, archive, descriptor, source, path)
            if folder_descriptor:
                return self._make_mod(name, path, folder_descriptor, source, path)
            if outer and target and target.resolve() == path.resolve():
                return self._make_mod(name, path, outer, source, path)
            return None

        descriptor = self._payload_descriptor(path)
        if descriptor is None:
            return None
        if registry is None:
            registry = (user_directory(self.paths) / "mod").resolve()
        prefix = "yhmm_local" if path.parent == registry else "yhmm_external_payload"
        return self._make_mod(f"{prefix}_{path.name}.mod", path, descriptor, source, path)

    def _payload_descriptor(self, payload: Path) -> Descriptor | None:
        if payload.is_dir():
            return read_descriptor(payload / self.MOD_METADATA_FILE)
        return read_descriptor(payload) if payload.suffix.lower() == ".zip" else None

    @staticmethod
    def _make_mod(filename: str, payload: Path, descriptor: Descriptor, source: ModSource,
                  display_path: Path) -> StellarisMod:
        original_id = f"mod/{filename}"
        name = descriptor.get("name").strip() or payload.stem
        preview = None
        picture = descriptor.get("picture") or "thumbnail.png"
        thumbnail = payload / picture
        if payload.is_dir() and thumbnail.is_file():
            image = thumbnail.resolve()
            if payload.resolve() in image.parents:
                preview = str(image)
        return StellarisMod(
            id="",
            original_id=original_id,
            identity=ModIdentity((original_id,), reference_ids=(name,)),
            name=name,
            version=descriptor.get("version"),
            supported_versions=descriptor.get_list("supported_version"),
            authors=descriptor.get_list("author"),
            official_tags=descriptor.get_list("tags"),
            description=descriptor.get("description") or None,
            depended_modules=descriptor.get_list("dependencies"),
            path=str(display_path),
            mod_type=ModType.WORKSHOP if source.type == "workshop" else ModType.LOCAL,
            source=source,
            preview_image=preview,
            payload=payload,
            descriptor=descriptor,
        )
