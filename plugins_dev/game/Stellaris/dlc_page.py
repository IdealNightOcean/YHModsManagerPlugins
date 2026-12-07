from typing import Callable

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from yh_mods_manager_sdk import (
    ButtonType, ItemDetails, Mod, ModSource, ModType, PluginPageContext, PropertyName, ToggleListEntry,
)

from .dlc import DlcEntry
from .load_config import disabled_dlc_references, dlc_key, update_disabled_dlcs


_DETAIL_SECTIONS = frozenset({"file_info", "official_tags", "tags", "color", "note", "description"})


class StellarisDlcPage(QWidget):
    details_changed = pyqtSignal(object)

    def __init__(self, categories: dict[str, list[DlcEntry]], label: Callable[..., str],
                 context: PluginPageContext):
        super().__init__()
        self._categories = categories
        self._label = label
        self._context = context
        self._catalog = {entry.reference: (category, entry) for category, entries in categories.items() for entry in entries}
        self._focused_ref = next(iter(self._catalog), None)
        self._switchable = {reference for reference, (_, entry) in self._catalog.items() if not entry.included_in_base_game}
        self._options = {}
        self._enabled: set[str] = set()

        layout = QVBoxLayout(self)
        scope = QLabel(label("dlc_page_scope"))
        scope.setWordWrap(True)
        layout.addWidget(scope)

        self._columns = context.create_toggle_lists(label("dlc_disabled"), label("dlc_enabled"))
        self._columns.selection_changed.connect(self._show_details)
        self._columns.toggle_requested.connect(self._change_state)
        layout.addWidget(self._columns, 1)

        footer = QHBoxLayout()
        self._status = QLabel()
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        footer.addWidget(self._status, 1)
        self._reset_button = QPushButton(label("dlc_reset"))
        self._reset_button.setProperty(PropertyName.BUTTON_TYPE.value, ButtonType.STANDARD.value)
        self._reset_button.clicked.connect(self._reset)
        footer.addWidget(self._reset_button)
        self._save_button = QPushButton(label("dlc_save"))
        self._save_button.setProperty(PropertyName.BUTTON_TYPE.value, ButtonType.PRIMARY.value)
        self._save_button.clicked.connect(self._save)
        footer.addWidget(self._save_button)
        layout.addLayout(footer)
        context.profile_options_changed.connect(self._reload)
        self._reload()

    def showEvent(self, event):
        super().showEvent(event)
        self._reload()

    def _reload(self):
        try:
            options, dirty = self._context.get_profile_options()
            disabled = {dlc_key(reference) for reference in disabled_dlc_references(options)}
        except (OSError, ValueError) as error:
            self._status.setText(self._label("dlc_load_failed", error))
            self._columns.setEnabled(False)
            self._save_button.setEnabled(False)
            self._reset_button.setEnabled(False)
            return
        self._options = options
        self._enabled = {reference for reference in self._switchable if dlc_key(reference) not in disabled}
        self._columns.setEnabled(True)
        self._render()
        self._save_button.setEnabled(dirty)
        self._reset_button.setEnabled(dirty)
        self._status.setText(self._label("dlc_unsaved") if dirty else "")

    def _change_state(self, references: list[str], enabled: bool):
        toggles = self._switchable.intersection(references)
        if not toggles:
            return
        changes = dict.fromkeys(sorted(toggles), enabled)
        options = {**self._options, "disabled_dlcs": update_disabled_dlcs(
            disabled_dlc_references(self._options), changes
        )}
        try:
            self._context.set_profile_options(options)
        except (OSError, ValueError) as error:
            self._status.setText(self._label("dlc_load_failed", error))

    def _show_details(self, reference: str):
        self._focused_ref = reference
        category, entry = self._catalog[reference]
        if entry.included_in_base_game:
            status = self._label("dlc_base_game")
        else:
            status = self._label("dlc_enabled" if reference in self._enabled else "dlc_disabled")
        store = (f"https://store.steampowered.com/app/{entry.steam_app_id}/"
                 if entry.steam_app_id and not entry.included_in_base_game
                 else "https://www.paradoxinteractive.com/games/stellaris/add-ons")
        description = entry.description
        if not description and entry.localization_key:
            key = f"description_{entry.localization_key}"
            translation = self._label(key)
            if translation not in (key, f"plugin.Stellaris.{key}"):
                description = translation
        self.details_changed.emit(ItemDetails(
            item=Mod(
                id=entry.reference, original_id=entry.paradox_id or entry.reference, name=entry.name,
                path=entry.path, mod_type=ModType.DLC, source=ModSource("builtin", "Paradox"),
                version=entry.version, supported_versions=list(entry.supported_versions),
                authors=list(entry.authors), official_tags=list(entry.official_tags),
                description=description, preview_image=entry.preview_image,
            ),
            category=self._label(category), status=status, link=(self._label("dlc_details_link"), store),
            sections=_DETAIL_SECTIONS,
        ))

    def _render(self):
        disabled = []
        enabled = []
        for category, entries in self._categories.items():
            label = self._label(category)
            off_group = []
            on_group = []
            for entry in entries:
                row = ToggleListEntry(entry.reference, entry.name, ModType.DLC,
                                      can_toggle=not entry.included_in_base_game,
                                      annotation=self._label("dlc_base_game") if entry.included_in_base_game else "")
                group = on_group if entry.included_in_base_game or entry.reference in self._enabled else off_group
                group.append(row)
            disabled.append((label, off_group))
            enabled.append((label, on_group))
        self._columns.set_entries(disabled, enabled, self._focused_ref)

    def _reset(self):
        self._context.set_profile_options(None)

    def _save(self):
        if self._context.save_profile():
            self._status.setText(self._label("dlc_saved"))
