import re
from collections import defaultdict
from dataclasses import dataclass
from os import walk
from pathlib import Path

from .mod_parser import read_descriptor


# Some official descriptors use a short title without the product type from the store.
_TITLES = {
    "expansion": (
        "utopia", "apocalypse", "megacorp", "federations", "nemesis", "overlord", "galactic paragons",
        "astral planes", "the machine age", "machine age", "cosmic storms", "biogenesis",
        "shadows of the shroud", "nomads", "willpower",
    ),
    "species_pack": (
        "plantoids", "humanoids", "lithoids", "necroids", "aquatics", "toxoids", "infernals",
        "plantoid", "humanoid", "lithoid", "necroid", "aquatic", "toxoid", "infernal",
    ),
    "story_pack": ("leviathans", "synthetic dawn", "distant stars", "ancient relics", "first contact",
                   "the grand archive", "grand archive"),
    "scenario_pack": (),
    "portrait_pack": ("anniversary portraits", "stargazer", "rick the cube", "vipra the vapor", "behemothkin"),
}
_TYPE_LABELS = {"expansion": "expansion", "species_pack": "species pack", "story_pack": "story pack",
                "scenario_pack": "scenario pack", "portrait_pack": "portrait"}
DLC_CATEGORIES = (*_TITLES, "other_dlc")
_BASE_GAME_DLC = {"utopia", "synthetic_dawn", "humanoids", "arachnoid"}
_GAME_LANGUAGES = {"zh_CN": "simp_chinese", "zh_TW": "simp_chinese", "de_DE": "german", "fr_FR": "french",
                   "ja_JP": "japanese", "ko_KR": "korean", "ru_RU": "russian"}
_DESCRIPTION_KEYS = {"DLC_FIRSTCONTACT": "DLC_FIRST_CONTACT", "DLC_PLANTOIDS": "DLC_PLANTOID",
                     "DLC_HUMANOIDS_SPECIES": "DLC_HUMANOID"}
_LOCALIZATION_MARKER = re.compile(rb"_(?:RECOMMENDATION_DESC|TITLE):")
_LOCALIZATION_LINE = re.compile(r'^\s*([A-Z0-9_]+):\d*\s*"((?:\\.|[^"\\])*)"')
_LOCALIZATION_REFERENCE = re.compile(r"\$([A-Z0-9_]+)\$")


@dataclass(frozen=True)
class DlcEntry:
    name: str
    reference: str
    included_in_base_game: bool
    description: str = ""
    preview_image: str = ""
    steam_app_id: str = ""
    localization_key: str = ""
    paradox_id: str = ""
    path: str = ""
    version: str = ""
    supported_versions: tuple[str, ...] = ()
    authors: tuple[str, ...] = ()
    official_tags: tuple[str, ...] = ()


def _normalized_title(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
    return re.sub(r"^(?:stellaris|dlc[0-9]*) ", "", value)


def _category(*identifiers: str) -> str:
    for value in identifiers:
        title = _normalized_title(value)
        for category, names in _TITLES.items():
            label = _TYPE_LABELS[category]
            if title in names or re.search(rf"\b{label}s?\b", title):
                return category
    return "other_dlc"


def _localization_files(root: Path, languages: set[str]) -> dict[str, list[Path]]:
    suffixes = {f"_l_{language}.yml": language for language in languages}
    paths = {language: [] for language in languages}
    for directory, _, filenames in walk(root):
        for filename in filenames:
            name = filename.casefold()
            for suffix, language in suffixes.items():
                if name.endswith(suffix):
                    paths[language].append(Path(directory, filename))
                    break
    return paths


def _read_localization(paths: list[Path]) -> dict[str, str]:
    values = {}
    for path in sorted(paths):
        try:
            content = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        except OSError:
            continue
        for marker in _LOCALIZATION_MARKER.finditer(content):
            start = content.rfind(b"\n", 0, marker.start()) + 1
            end = content.find(b"\n", marker.end())
            line = content[start:end if end >= 0 else len(content)].decode("utf-8-sig", errors="replace")
            match = _LOCALIZATION_LINE.match(line)
            if match:
                values[match[1]] = match[2]
    return values


def _localized_description(key: str, values: dict[str, str]) -> str:
    lookup = _DESCRIPTION_KEYS.get(key, key.removesuffix("_SPECIES"))
    description = values.get(f"{key}_RECOMMENDATION_DESC") or values.get(f"{lookup}_RECOMMENDATION_DESC", "")
    description = _LOCALIZATION_REFERENCE.sub(lambda ref: values.get(ref[1], ref[1].removesuffix("_TITLE").replace("_", " ").title()), description)
    return re.sub(r"§.", "", description).replace(r"\n", "\n").replace(r'\"', '"').strip()


def scan_dlc(game_dir: Path, game_version: str = "", language: str | None = "en_US") -> dict[str, list[DlcEntry]]:
    """Catalog official DLC. A sync-only scan (language=None) skips display assets."""
    version = re.match(r"\d+(?:\.\d+){1,2}", game_version)
    includes_base_dlc = version is not None and tuple(map(int, version[0].split("."))) >= (4, 3, 6)
    groups: dict[str, list[DlcEntry]] = defaultdict(list)
    english = preferred = {}
    preferred_language = _GAME_LANGUAGES.get(language, "english")
    if language is not None:
        paths = _localization_files(game_dir / "localisation", {"english", preferred_language})
        english = _read_localization(paths["english"])
        preferred = _read_localization(paths[preferred_language]) if preferred_language != "english" else english
    for path in sorted((game_dir / "dlc").rglob("*.dlc")):
        descriptor = read_descriptor(path)
        if descriptor is None:
            continue
        archive = descriptor.get("archive").replace("\\", "/")
        if archive and not ((game_dir / archive).is_file() or (path.parent / archive).is_file()):
            continue
        slug = path.parent.name if path.parent != game_dir / "dlc" else path.stem
        title = descriptor.get("name").strip()
        category = descriptor.get("category")
        if category not in DLC_CATEGORIES:
            category = _category(title, descriptor.get("localizable_name"), slug, path.stem)
        paradox_id = descriptor.get("pops_id")
        product_id = paradox_id or re.sub(r"^dlc\d+_", "", slug)
        localization_key = descriptor.get("localizable_name")
        description = preview = ""
        if language is not None:
            thumbnail = (path.parent / (descriptor.get("thumbnail") or "thumbnail.png")).resolve()
            if path.parent.resolve() in thumbnail.parents and thumbnail.is_file():
                preview = str(thumbnail)
            description = (_localized_description(localization_key, preferred)
                           or _localized_description(localization_key, english)
                           or descriptor.get("description"))
        app_id = descriptor.get("steam_id")
        groups[category].append(DlcEntry(
            name=title or _normalized_title(slug).title() or path.stem,
            reference=path.relative_to(game_dir).as_posix(),
            included_in_base_game=includes_base_dlc and product_id in _BASE_GAME_DLC,
            description=description,
            preview_image=preview,
            steam_app_id=app_id if re.fullmatch(r"[1-9][0-9]*", app_id) else "",
            localization_key=localization_key,
            paradox_id=paradox_id,
            path=str(path.absolute()) if language is not None else "",
            version=descriptor.get("version") if language is not None else "",
            supported_versions=tuple(descriptor.get_list("supported_version")) if language is not None else (),
            authors=tuple(descriptor.get_list("author")) if language is not None else (),
            official_tags=tuple(descriptor.get_list("tags")) if language is not None else (),
        ))
    return {category: sorted(groups[category], key=lambda entry: entry.name.casefold())
            for category in DLC_CATEGORIES if category in groups}
