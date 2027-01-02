#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Copyright (C) 2026 Carlos Sánchez
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Este programa es software libre: puedes redistribuirlo y/o modificarlo
# bajo los términos de la GNU General Public License, versión 3 o posterior,
# publicada por la Free Software Foundation.
#
# Se distribuye con la esperanza de que sea útil, pero SIN NINGUNA GARANTÍA;
# ni siquiera la garantía implícita de COMERCIABILIDAD o IDONEIDAD PARA UN
# PROPÓSITO PARTICULAR. Consulta LICENSE para el texto completo.
#
# Los componentes y modelos de terceros (omnivoice.cpp, OmniVoice, Higgs
# Audio v2 Tokenizer, etc.) conservan sus licencias y avisos originales:
# véase THIRD_PARTY_NOTICES.md.
"""Neonatox TTS — interfaz gráfica GTK4 + libadwaita para omnivoice.cpp.

Uso:
    neonatox-tts
    ./neonatox-tts.py

Requisitos: PyGObject con GTK >= 4.10 y libadwaita >= 1.4, los ejecutables
`omnivoice-tts` / `omnivoice-codec` instalados y los modelos GGUF en la
carpeta de datos del usuario (descargables desde la propia interfaz).

Licencia: GNU GPL v3 o posterior (ver LICENSE).
Copyright (C) 2026 Carlos Sánchez.
"""

from __future__ import annotations

import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import wave
from datetime import datetime
from pathlib import Path

# En sesiones sin IBus ni bus de accesibilidad (at-spi) operativos, GTK puede
# provocar un segfault al cargar libim-ibus al crear el GtkTextView. Estos
# valores evitan el fallo y el aviso; si el usuario define las variables,
# se respetan sus valores.
os.environ.setdefault("GTK_IM_MODULE", "simple")
os.environ.setdefault("GTK_A11Y", "none")

try:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango
except (ImportError, ValueError) as exc:  # pragma: no cover - depende del sistema
    sys.exit(
        "No se pudieron cargar GTK4 / libadwaita (PyGObject):\n"
        f"  {exc}\n\n"
        "En Debian/Ubuntu:  sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1\n"
        "En Fedora:         sudo dnf install python3-gobject gtk4 libadwaita\n"
        "En Arch:           sudo pacman -S python-gobject gtk4 libadwaita"
    )


APP_ID = "io.github.cargabsj175.NeonatoxTts"
APP_ICON = APP_ID
APP_NAME = "Neonatox TTS"
APP_VERSION = "1.0.0"

PROJECT_DIR = Path(__file__).resolve().parent
# Directorio de trabajo para rutas relativas y diálogos: el árbol fuente si
# estamos ejecutando desde el repositorio, o el home si está instalado.
WORK_BASE = PROJECT_DIR if (PROJECT_DIR / "omnivoice.cpp").is_dir() else Path.home()


def _resolve_tool(env_names: list[str], binary_name: str) -> Path:
    """Localiza un binario: entorno, junto al script instalado, PATH o build local."""
    for env_name in env_names:
        raw = os.environ.get(env_name)
        if raw:
            return Path(raw).expanduser()
    script_dir = Path(sys.argv[0]).resolve().parent if sys.argv and sys.argv[0] else PROJECT_DIR
    for candidate in (
        script_dir / binary_name,
        PROJECT_DIR / "build" / binary_name,
        PROJECT_DIR / "omnivoice.cpp" / "build" / binary_name,
    ):
        if candidate.is_file():
            return candidate
    found = shutil.which(binary_name)
    if found:
        return Path(found)
    return Path(binary_name)


TTS_BIN = _resolve_tool(["NEONATOX_TTS_BIN", "OMNIVOICE_TTS_BIN"], "omnivoice-tts")
CODEC_BIN = _resolve_tool(["NEONATOX_CODEC_BIN", "OMNIVOICE_CODEC_BIN"], "omnivoice-codec")

# Directorios de usuario (XDG). Los modelos no viven en el código fuente ni en
# el prefijo de instalación: se descargan en la carpeta de datos del usuario.
CONFIG_DIR = Path(GLib.get_user_config_dir()) / "neonatox-tts"
LEGACY_CONFIG_DIR = Path(GLib.get_user_config_dir()) / "omnivoice-gui"
CONFIG_FILE = CONFIG_DIR / "config.json"
VOICES_DIR = CONFIG_DIR / "voices"
VOICES_INDEX = CONFIG_DIR / "voices.json"

DATA_DIR = Path(GLib.get_user_data_dir()) / "neonatox-tts"
MODELS_DIR = DATA_DIR / "models"
MODEL_REPO = "Serveurperso/OmniVoice-GGUF"
MODEL_DOWNLOAD_URL = "https://huggingface.co/{repo}/resolve/main/{filename}?download=true"
MODEL_DOWNLOADS = (
    {"key": "model", "filename": "omnivoice-base-Q8_0.gguf", "size": 656395008, "label": "modelo LLM"},
    {"key": "codec", "filename": "omnivoice-tokenizer-Q8_0.gguf", "size": 288889600, "label": "códec / tokenizer"},
)
MODEL_TOTAL_SIZE = sum(entry["size"] for entry in MODEL_DOWNLOADS)
DEFAULT_MODEL = MODELS_DIR / "omnivoice-base-Q8_0.gguf"
DEFAULT_CODEC = MODELS_DIR / "omnivoice-tokenizer-Q8_0.gguf"


def _default_output_path() -> Path:
    music = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_MUSIC)
    if music:
        music_path = Path(music)
        if music_path.is_dir():
            return music_path / "neonatox-tts.wav"
    return Path.home() / "neonatox-tts.wav"


DEFAULT_OUTPUT = _default_output_path()

REF_DEFAULT_SUBTITLE = "Ningún archivo seleccionado (WAV, MP3, OPUS… o RVQ)"
REF_AUDIO_PATTERNS = [
    "*.wav", "*.rvq", "*.mp3", "*.opus", "*.ogg", "*.oga", "*.flac", "*.m4a",
    "*.aac", "*.wma", "*.webm", "*.aiff", "*.aif", "*.mka", "*.mp4", "*.wv", "*.ape",
]
REF_TRANSCODE_SUFFIXES = {p[1:] for p in REF_AUDIO_PATTERNS} - {".wav", ".rvq"}


def fmt_bytes(value: int) -> str:
    value = max(0, int(value))
    if value >= 1024 ** 3:
        return f"{value / (1024 ** 3):.1f} GB".replace(".", ",")
    if value >= 1024 ** 2:
        return f"{value / (1024 ** 2):.1f} MB".replace(".", ",")
    if value >= 1024:
        return f"{value / 1024:.0f} KB"
    return f"{value} B"


def migrate_legacy_config() -> None:
    """Migra una vez la configuración y voces de la etapa OmniVoice GUI."""
    if CONFIG_DIR.exists() or not LEGACY_CONFIG_DIR.is_dir():
        return
    try:
        shutil.copytree(LEGACY_CONFIG_DIR, CONFIG_DIR)
    except OSError:
        return
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get("ref_path"), str):
            old_prefix = str(LEGACY_CONFIG_DIR)
            if data["ref_path"].startswith(old_prefix):
                data["ref_path"] = str(CONFIG_DIR) + data["ref_path"][len(old_prefix):]
                tmp_file = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
                with open(tmp_file, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=2, ensure_ascii=False)
                    fh.write("\n")
                os.replace(tmp_file, CONFIG_FILE)
    except (OSError, ValueError, TypeError):
        pass


class ModelDownloadCancelled(Exception):
    """Señal interna: el usuario canceló la descarga de modelos."""


def slugify_voice_name(name: str) -> str:
    """Convierte un nombre de voz en un nombre de archivo seguro."""
    normalized = unicodedata.normalize("NFKD", name)
    ascii_text = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ascii_text).strip("-").lower()
    return slug or "voz"


def sanitize_output_base(text: str) -> str:
    """Limita el nombre base de salida a caracteres seguros para archivos."""
    cleaned = re.sub(r"[^\w.-]+", "-", text.strip(), flags=re.UNICODE)
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-_.")
    return cleaned or "neonatox-tts"


def next_available_path(path: Path) -> Path:
    """Devuelve path o, si ya existe, una variante con sufijo _2, _3, etc."""
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    counter = 2
    while True:
        candidate = path.with_name(f"{stem}_{counter}{suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def build_ffmpeg_convert_cmd(ffmpeg: str, src: Path, dest: Path, with_progress: bool = False) -> list[str]:
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    if with_progress:
        cmd += ["-nostats", "-stats_period", "0.25", "-progress", "pipe:1"]
    cmd += [
        "-i", str(src),
        "-vn", "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le",
        str(dest),
    ]
    return cmd


class RefConversionNeeded(Exception):
    """Señal interna: hay que convertir la referencia con ffmpeg de forma asíncrona."""

    def __init__(self, path: Path, dest: Path, ffmpeg: str):
        super().__init__(str(path))
        self.path = path
        self.dest = dest
        self.ffmpeg = ffmpeg

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
STEP_RE = re.compile(r"^\[MaskGIT-Step\]\s+(\d+)/(\d+)")
MAX_LOG_CHARS = 250_000

LANGUAGES = [
    "Spanish", "English", "French", "German", "Italian", "Portuguese",
    "Russian", "Chinese", "Japanese", "Korean", "Arabic", "Hindi",
    "Dutch", "Polish", "Turkish", "Swedish", "Norwegian", "Danish",
    "Finnish", "Czech", "Greek", "Hebrew", "Thai", "Vietnamese",
    "Indonesian", "Ukrainian", "Romanian", "Hungarian", "Catalan",
    "Basque", "Galician",
]

MODES = [
    ("Voz automática", "auto"),
    ("Diseño de voz", "design"),
    ("Clonación de voz", "clone"),
]
MODE_SLUGS = {
    "auto": "voz-automatica",
    "design": "diseno-voz",
    "clone": "clonacion-voz",
}

GENDERS = [
    ("Cualquiera", ""),
    ("Masculino", "male"),
    ("Femenino", "female"),
]

AGES = [
    ("Cualquiera", ""),
    ("Infantil", "child"),
    ("Adolescente", "teenager"),
    ("Adulto joven", "young adult"),
    ("Mediana edad", "middle-aged"),
    ("Anciano", "elderly"),
]

PITCHES = [
    ("Cualquiera", ""),
    ("Muy grave", "very low pitch"),
    ("Grave", "low pitch"),
    ("Moderado", "moderate pitch"),
    ("Agudo", "high pitch"),
    ("Muy agudo", "very high pitch"),
]

STYLES = [
    ("Ninguno", ""),
    ("Susurro", "whisper"),
]

ACCENTS = [
    ("Ninguno", ""),
    ("Estadounidense", "american accent"),
    ("Británico", "british accent"),
    ("Australiano", "australian accent"),
    ("Chino", "chinese accent"),
    ("Canadiense", "canadian accent"),
    ("Indio", "indian accent"),
    ("Coreano", "korean accent"),
    ("Portugués", "portuguese accent"),
    ("Ruso", "russian accent"),
    ("Japonés", "japanese accent"),
]

FORMATS = [
    ("WAV 16 bits (wav16)", "wav16"),
    ("WAV 24 bits (wav24)", "wav24"),
    ("WAV 32 bits (wav32)", "wav32"),
]

DEVICES = [
    ("Automático", ""),
    ("CPU", "CPU"),
    ("CUDA0", "CUDA0"),
    ("Vulkan0", "Vulkan0"),
    ("MTL0", "MTL0"),
    ("ROCm0", "ROCm0"),
    ("SYCL0", "SYCL0"),
]

CSS = b"""
.card-textview,
.card-textview text {
    background-color: transparent;
}
.card-textview {
    font-size: 1.05em;
}
.log-textview,
.log-textview text {
    background-color: transparent;
    font-family: monospace;
    font-size: 0.86em;
}
.card-scroll {
    border-radius: 12px;
}
.status-error {
    color: @error_color;
}
"""


def fmt_num(value: float, digits: int = 1) -> str:
    """Formatea un numero con coma decimal al estilo espanol."""
    return f"{value:.{digits}f}".replace(".", ",")


def wav_duration(path: Path) -> float | None:
    try:
        with wave.open(str(path), "rb") as wav:
            rate = wav.getframerate()
            if rate <= 0:
                return None
            return wav.getnframes() / float(rate)
    except Exception:
        return None


def resolve_project_path(raw: str) -> Path:
    path = Path(raw.strip()).expanduser()
    if not path.is_absolute():
        path = WORK_BASE / path
    return path


def combo_value(row: Adw.ComboRow, options) -> str:
    idx = row.get_selected()
    if idx == Gtk.INVALID_LIST_POSITION or idx >= len(options):
        return options[0][1]
    return options[idx][1]


def select_combo_by_value(row: Adw.ComboRow, options: list[tuple[str, str]], value: str):
    """Selecciona en el ComboRow el indice cuyo valor coincide (o 0 si no existe)."""
    for idx, (_label, option_value) in enumerate(options):
        if option_value == value:
            row.set_selected(idx)
            return
    row.set_selected(0)


class NeonatoxWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app)
        self.app = app

        # --- estado -----------------------------------------------------------------
        self._proc: subprocess.Popen | None = None
        self._running = False
        self._cancel_requested = False
        self._media = None
        self._last_output: Path | None = None
        self._start_time = 0.0
        self._pulse_id = 0
        self._pulse_mode = "pulse"
        self._popup_pulse_mode = "pulse"
        self._dialog = None  # mantiene viva la ultima Gtk.FileDialog
        self._ref_path: Path | None = None
        self._temp_ref_txt: Path | None = None
        self._temp_ref_wav: Path | None = None
        self._pending_ref_wav: Path | None = None
        self._pending_ref_wav_source: Path | None = None
        self._converting = False
        self._convert_proc: subprocess.Popen | None = None
        self._conversion_cancelled = False
        self._conversion_source: Path | None = None
        self._conversion_name = ""
        self._conversion_dest: Path | None = None
        self._progress_dialog = None
        self._progress_popup_presented = False
        self._popup_title = None
        self._popup_phase = None
        self._popup_detail = None
        self._popup_bar = None
        self._popup_cancel_btn = None
        self._chunk_index = 1
        self._chunk_total = 1
        self._keep_log_once = False
        self._syncing_instruct = False
        self._voices: list[dict] = []
        self._loading_voices = False
        self._voice_dialog = None
        self._saving_voice = False
        self._voice_cancel = False
        self._voice_proc: subprocess.Popen | None = None
        self._voice_save_ctx: dict | None = None
        self._syncing_voices = False
        self._downloading_models = False
        self._model_download_cancel = False
        self._model_download_ctx: dict | None = None
        self._model_dialog = None
        self._design_combos: list[tuple[Adw.ComboRow, list[tuple[str, str]]]] = []
        self._loading_config = False
        self._save_source_id = 0

        # --- ventana ----------------------------------------------------------------
        migrate_legacy_config()
        self.set_title(APP_NAME)
        self.set_default_size(1180, 880)
        self.connect("close-request", self._on_close_request)

        self._build_actions()
        self._build_ui()
        self._reload_voices_model()
        self._connect_config_signals()
        self._load_config()

    # ---------------------------------------------------------------------------------
    # Construccion de la interfaz
    # ---------------------------------------------------------------------------------
    def _build_actions(self):
        actions = {
            "generate": self.on_generate,
            "play": self.on_play,
            "about": self.on_about,
            "reset_config": self.on_reset_config,
        }
        for name, callback in actions.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
        self.app.set_accels_for_action("win.generate", ["<Control>Return"])
        self.app.set_accels_for_action("win.play", ["<Control>p"])

    def _build_ui(self):
        # --- barra de cabecera ------------------------------------------------------
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=APP_NAME, subtitle="Texto a voz local"))

        self.play_icon = Gtk.Image.new_from_icon_name("audio-volume-high-symbolic")
        self.play_btn = Gtk.Button()
        self.play_btn.set_child(self.play_icon)
        self.play_btn.add_css_class("flat")
        self.play_btn.set_tooltip_text("Reproducir la última salida (Ctrl+P)")
        self.play_btn.connect("clicked", self.on_play)
        header.pack_start(self.play_btn)

        self.cancel_btn = Gtk.Button()
        self.cancel_btn.set_child(Gtk.Image.new_from_icon_name("process-stop-symbolic"))
        self.cancel_btn.add_css_class("flat")
        self.cancel_btn.set_tooltip_text("Cancelar la generación en curso")
        self.cancel_btn.set_visible(False)
        self.cancel_btn.connect("clicked", self.on_cancel)

        gen_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        gen_box.append(Gtk.Image.new_from_icon_name("media-playback-start-symbolic"))
        gen_box.append(Gtk.Label(label="Generar"))
        self.generate_btn = Gtk.Button()
        self.generate_btn.set_child(gen_box)
        self.generate_btn.add_css_class("suggested-action")
        self.generate_btn.set_tooltip_text("Generar el audio (Ctrl+Intro)")
        self.generate_btn.connect("clicked", self.on_generate)

        menu = Gio.Menu()
        menu.append("Restaurar configuración por defecto", "win.reset_config")
        menu.append("Acerca de Neonatox TTS", "win.about")
        self.menu_btn = Gtk.MenuButton()
        self.menu_btn.set_child(Gtk.Image.new_from_icon_name("open-menu-symbolic"))
        self.menu_btn.set_menu_model(menu)
        self.menu_btn.set_primary(True)
        self.menu_btn.set_tooltip_text("Menú principal")

        right_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        right_box.append(self.cancel_btn)
        right_box.append(self.generate_btn)
        right_box.append(self.menu_btn)
        header.pack_end(right_box)

        # --- contenido --------------------------------------------------------------
        # Disposicion en dos columnas 60/40. La cuadricula usa 5 columnas
        # homogeneas: el bloque principal ocupa 3 (60 %) y el lateral 2 (40 %).
        # Izquierda: texto, voz y registro (flujo principal y contenido ancho).
        # Derecha: salida, computo y opciones avanzadas (ajustes secundarios).
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        page.set_margin_top(18)
        page.set_margin_bottom(24)
        page.set_margin_start(18)
        page.set_margin_end(18)

        left_column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=22)
        left_column.set_hexpand(True)
        left_column.set_valign(Gtk.Align.START)
        left_column.set_margin_end(9)

        right_column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        right_column.set_hexpand(True)
        right_column.set_valign(Gtk.Align.START)
        right_column.set_margin_start(9)

        left_column.append(self._build_text_section())
        left_column.append(self._build_voice_group())
        left_column.append(self._build_log_section())

        right_column.append(self._build_output_group())
        right_column.append(self._build_advanced_group())

        columns = Gtk.Grid()
        columns.set_column_homogeneous(True)
        columns.set_column_spacing(0)
        columns.set_row_spacing(0)
        columns.attach(left_column, 0, 0, 3, 1)
        columns.attach(right_column, 3, 0, 2, 1)

        page.append(columns)
        page.append(self._build_status_bar())

        clamp = Adw.Clamp()
        clamp.set_maximum_size(1240)
        clamp.set_tightening_threshold(820)
        clamp.set_child(page)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_hexpand(True)
        scrolled.set_vexpand(True)
        scrolled.set_child(clamp)
        self.main_scroll = scrolled

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(header)
        toolbar.set_content(scrolled)

        self.toast_overlay = Adw.ToastOverlay()
        self.toast_overlay.set_child(toolbar)
        self.set_content(self.toast_overlay)

    def _build_text_section(self) -> Gtk.Widget:
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label="Texto a sintetizar", xalign=0.0, hexpand=True)
        title.add_css_class("heading")
        self.count_label = Gtk.Label(label="0 caracteres", xalign=1.0)
        self.count_label.add_css_class("dim-label")
        self.count_label.add_css_class("caption")
        header.append(title)
        header.append(self.count_label)
        section.append(header)

        self.prompt_view = Gtk.TextView()
        self.prompt_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.prompt_view.set_top_margin(12)
        self.prompt_view.set_bottom_margin(12)
        self.prompt_view.set_left_margin(12)
        self.prompt_view.set_right_margin(12)
        self.prompt_view.set_pixels_below_lines(2)
        self.prompt_view.add_css_class("card-textview")
        self.prompt_buffer = self.prompt_view.get_buffer()
        self.prompt_buffer.connect("changed", self._on_prompt_changed)

        prompt_scroll = Gtk.ScrolledWindow()
        prompt_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        prompt_scroll.set_size_request(-1, 150)
        prompt_scroll.set_has_frame(False)
        prompt_scroll.add_css_class("card")
        prompt_scroll.add_css_class("card-scroll")
        prompt_scroll.set_child(self.prompt_view)

        placeholder = Gtk.Label(label="Escribe aquí el texto que quieres convertir en voz…", xalign=0.0, yalign=0.0)
        placeholder.set_halign(Gtk.Align.START)
        placeholder.set_valign(Gtk.Align.START)
        placeholder.set_margin_top(12)
        placeholder.set_margin_start(14)
        placeholder.add_css_class("dim-label")
        placeholder.set_can_target(False)
        self.prompt_placeholder = placeholder

        overlay = Gtk.Overlay()
        overlay.set_child(prompt_scroll)
        overlay.add_overlay(placeholder)
        section.append(overlay)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hint = Gtk.Label(label="Consejo: pulsa Ctrl+Intro para generar.", xalign=0.0, hexpand=True)
        hint.add_css_class("dim-label")
        hint.add_css_class("caption")
        clear_btn = Gtk.Button(label="Limpiar")
        clear_btn.add_css_class("flat")
        clear_btn.set_valign(Gtk.Align.CENTER)
        clear_btn.connect("clicked", self._on_clear_prompt)
        footer.append(hint)
        footer.append(clear_btn)
        section.append(footer)
        return section

    def _make_combo(self, title: str, options) -> Adw.ComboRow:
        row = Adw.ComboRow()
        row.set_title(title)
        row.set_model(Gtk.StringList.new([label for label, _value in options]))
        row.set_selected(0)
        return row

    def _make_suffix_button(self, icon_name: str, tooltip: str, callback) -> Gtk.Button:
        btn = Gtk.Button()
        btn.set_child(Gtk.Image.new_from_icon_name(icon_name))
        btn.add_css_class("flat")
        btn.set_valign(Gtk.Align.CENTER)
        btn.set_tooltip_text(tooltip)
        btn.connect("clicked", callback)
        return btn

    def _build_voice_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup()
        group.set_title("Voz")
        group.set_description("Elige cómo se genera la voz: automática, diseñada o clonada de una referencia.")

        # Modo
        self.mode_row = self._make_combo("Modo de voz", MODES)
        self.mode_row.set_tooltip_text(
            "Automática: voz consistente sin referencia. · Diseño: controla género, edad, tono… "
            "· Clonación: imita un audio de referencia con su transcripción."
        )
        self.mode_row.connect("notify::selected", lambda *_: self._update_mode_rows())
        group.add(self.mode_row)

        # Idioma (entrada libre + menu de idiomas frecuentes)
        self.lang_row = Adw.EntryRow()
        self.lang_row.set_title("Idioma")
        self.lang_row.set_text("Spanish")
        self.lang_row.set_tooltip_text("Nombre del idioma tal como lo entiende el modelo (p. ej. Spanish, English, French).")

        lang_popover = Gtk.Popover()
        lang_list = Gtk.ListBox()
        lang_list.set_selection_mode(Gtk.SelectionMode.NONE)
        lang_list.add_css_class("navigation-sidebar")
        for lang in LANGUAGES:
            label = Gtk.Label(label=lang, xalign=0.0)
            label.set_margin_top(6)
            label.set_margin_bottom(6)
            label.set_margin_start(10)
            label.set_margin_end(10)
            item = Gtk.ListBoxRow()
            item.set_child(label)
            item.lang_value = lang
            lang_list.append(item)
        lang_scrolled = Gtk.ScrolledWindow()
        lang_scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        lang_scrolled.set_propagate_natural_height(True)
        lang_scrolled.set_max_content_height(320)
        lang_scrolled.set_child(lang_list)
        lang_popover.set_child(lang_scrolled)

        def on_lang_activated(_listbox, row):
            self.lang_row.set_text(row.lang_value)
            lang_popover.popdown()

        lang_list.connect("row-activated", on_lang_activated)
        self.lang_menu_btn = Gtk.MenuButton()
        self.lang_menu_btn.set_child(Gtk.Image.new_from_icon_name("pan-down-symbolic"))
        self.lang_menu_btn.set_popover(lang_popover)
        self.lang_menu_btn.add_css_class("flat")
        self.lang_menu_btn.set_valign(Gtk.Align.CENTER)
        self.lang_menu_btn.set_tooltip_text("Elegir un idioma frecuente")
        self.lang_row.add_suffix(self.lang_menu_btn)
        group.add(self.lang_row)

        # --- Diseno de voz ----------------------------------------------------------
        self.design_rows: list[Gtk.Widget] = []
        for title, options in (
            ("Género", GENDERS),
            ("Edad", AGES),
            ("Tono", PITCHES),
            ("Estilo", STYLES),
            ("Acento (para inglés)", ACCENTS),
        ):
            row = self._make_combo(title, options)
            if title.startswith("Acento"):
                row.set_tooltip_text("Los acentos están pensados para texto en inglés.")
            row.connect("notify::selected", self._on_design_changed)
            self._design_combos.append((row, options))
            self.design_rows.append(row)
            group.add(row)

        self.instruct_row = Adw.EntryRow()
        self.instruct_row.set_title("Instrucción final")
        self.instruct_row.set_tooltip_text(
            "Se construye con los atributos elegidos, pero puedes editarla manualmente "
            "(p. ej. «male, young adult, moderate pitch»)."
        )
        self.instruct_row.set_show_apply_button(False)
        self.design_rows.append(self.instruct_row)
        group.add(self.instruct_row)

        # --- Clonacion de voz -------------------------------------------------------
        self.clone_rows: list[Gtk.Widget] = []
        self.ref_row = Adw.ActionRow()
        self.ref_row.set_title("Audio de referencia")
        self.ref_row.set_subtitle(REF_DEFAULT_SUBTITLE)
        self.ref_row.set_tooltip_text(
            "WAV, MP3, OPUS, OGG, FLAC, M4A… (se convierten a WAV con ffmpeg) o un .rvq pre-codificado."
        )
        ref_btn = Gtk.Button(label="Elegir…")
        ref_btn.set_valign(Gtk.Align.CENTER)
        ref_btn.connect("clicked", self._on_choose_ref)
        self.ref_row.add_suffix(ref_btn)
        self.clone_rows.append(self.ref_row)
        group.add(self.ref_row)

        self.ref_text_row = Adw.EntryRow()
        self.ref_text_row.set_title("Transcripción de referencia")
        self.ref_text_row.set_tooltip_text("El texto exacto que se dice en el audio de referencia.")
        self.ref_text_row.set_show_apply_button(False)
        self.ref_text_row.add_suffix(
            self._make_suffix_button("document-open-symbolic", "Cargar transcripción desde un .txt", self._on_choose_ref_text)
        )
        self.clone_rows.append(self.ref_text_row)
        group.add(self.ref_text_row)

        # Voces guardadas (biblioteca local de referencias .rvq + transcripcion)
        self.voices_row = Adw.ComboRow()
        self.voices_row.set_title("Mis voces")
        self.voices_row.set_subtitle("Voces guardadas con nombre para reutilizarlas con un clic")
        self.voices_row.set_tooltip_text(
            "Cada voz guardada es un archivo .rvq en la carpeta de configuración junto con su transcripción."
        )
        self.voices_row.set_model(Gtk.StringList.new(["Sin voces guardadas"]))
        self.voices_row.set_sensitive(False)
        self.voices_row.connect("notify::selected", self._on_voice_selected)
        self.clone_rows.append(self.voices_row)
        group.add(self.voices_row)

        self.save_voice_row = Adw.ActionRow()
        self.save_voice_row.set_title("Guardar voz actual")
        self.save_voice_row.set_subtitle(
            "Codifica la referencia actual como .rvq con un nombre personalizado"
        )
        save_voice_btn = Gtk.Button(label="Guardar…")
        save_voice_btn.set_valign(Gtk.Align.CENTER)
        save_voice_btn.set_tooltip_text("Guardar la referencia y su transcripción como una voz reutilizable")
        save_voice_btn.connect("clicked", self._on_save_voice)
        self.save_voice_btn = save_voice_btn
        self.save_voice_row.add_suffix(save_voice_btn)
        self.clone_rows.append(self.save_voice_row)
        group.add(self.save_voice_row)

        self.clone_hint = Gtk.Label(
            label=(
                "La transcripción debe coincidir con lo que se dice en el audio de referencia. "
                "Formatos: WAV, MP3, OPUS, OGG, FLAC, M4A… (con ffmpeg) o RVQ pre-codificado."
            ),
            xalign=0.0,
        )
        self.clone_hint.set_wrap(True)
        self.clone_hint.set_max_width_chars(70)
        self.clone_hint.set_margin_start(12)
        self.clone_hint.set_margin_top(4)
        self.clone_hint.add_css_class("dim-label")
        self.clone_hint.add_css_class("caption")
        self.clone_rows.append(self.clone_hint)
        group.add(self.clone_hint)

        return group

    def _build_output_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup()
        group.set_title("Salida y cómputo")

        self.format_row = self._make_combo("Formato de audio", FORMATS)
        group.add(self.format_row)

        self.auto_output_row = Adw.SwitchRow()
        self.auto_output_row.set_title("Nombres automáticos")
        self.auto_output_row.set_subtitle(
            "Añade modo de voz, fecha y hora; nunca sobrescribe audios existentes"
        )
        self.auto_output_row.set_active(True)
        group.add(self.auto_output_row)

        self.output_row = Adw.EntryRow()
        self.output_row.set_title("Carpeta o archivo base")
        self.output_row.set_text(str(DEFAULT_OUTPUT))
        self.output_row.set_show_apply_button(False)
        self.output_row.add_suffix(
            self._make_suffix_button("document-save-symbolic", "Elegir archivo o carpeta de salida…", self._on_choose_output)
        )
        group.add(self.output_row)
        self._sync_output_row_mode()

        self.device_row = self._make_combo("Dispositivo", DEVICES)
        self.device_row.set_tooltip_text("Dispositivo de cómputo. «Automático» deja que omnivoice-tts elija el mejor disponible.")
        group.add(self.device_row)

        self.threads_row = self._make_spin(
            "Hilos de CPU", 0, 0, 128, 1, 0,
            "Hilos del backend de CPU. 0 = automático (un hilo por núcleo físico). "
            "Solo afecta cuando el cómputo recae en la CPU.",
        )
        group.add(self.threads_row)

        self.autoplay_row = Adw.SwitchRow()
        self.autoplay_row.set_title("Reproducir al terminar")
        self.autoplay_row.set_subtitle("Reproduce automáticamente el WAV generado")
        self.autoplay_row.set_active(True)
        group.add(self.autoplay_row)

        return group

    def _make_spin(self, title: str, value: float, lower: float, upper: float,
                   step: float, digits: int, tooltip: str = "") -> Adw.SpinRow:
        adjustment = Gtk.Adjustment(
            value=value, lower=lower, upper=upper,
            step_increment=step, page_increment=max(step, (upper - lower) / 20), page_size=0,
        )
        row = Adw.SpinRow.new(adjustment, 1, digits)
        row.set_title(title)
        row.set_value(value)
        if tooltip:
            row.set_tooltip_text(tooltip)
        return row

    def _make_switch(self, title: str, subtitle: str, tooltip: str = "") -> Adw.SwitchRow:
        row = Adw.SwitchRow()
        row.set_title(title)
        row.set_subtitle(subtitle)
        if tooltip:
            row.set_tooltip_text(tooltip)
        return row

    def _build_advanced_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup()
        group.set_title("Avanzado")

        # --- Opciones de generacion -------------------------------------------------
        self.gen_expander = Adw.ExpanderRow()
        self.gen_expander.set_title("Opciones de generación")
        self.gen_expander.set_subtitle("Semilla, pasos, duración y fragmentación")

        self.seed_row = self._make_spin(
            "Semilla", -1, -1, 2147483647, 1, 0,
            "Semilla de muestreo. -1 = aleatoria (valor por defecto).",
        )
        self.gen_expander.add_row(self.seed_row)

        self.steps_row = self._make_spin(
            "Pasos de decodificación", 32, 1, 512, 1, 0,
            "Pasos de MaskGIT: menos pasos es más rápido (por defecto 32).",
        )
        self.gen_expander.add_row(self.steps_row)

        self.duration_row = self._make_spin(
            "Duración (segundos)", 0.0, 0.0, 600.0, 0.5, 1,
            "Duración forzada del audio. 0 = estimar a partir del texto.",
        )
        self.gen_expander.add_row(self.duration_row)

        self.chunk_duration_row = self._make_spin(
            "Duración de fragmento (s)", 15.0, 0.0, 600.0, 1.0, 1,
            "Duración objetivo de cada fragmento en textos largos. 0 desactiva la fragmentación.",
        )
        self.gen_expander.add_row(self.chunk_duration_row)

        self.chunk_threshold_row = self._make_spin(
            "Umbral de fragmento (s)", 30.0, 0.0, 1200.0, 5.0, 1,
            "Activa la fragmentación cuando la duración estimada supera este valor.",
        )
        self.gen_expander.add_row(self.chunk_threshold_row)

        self.no_denoise_row = self._make_switch("Omitir denoise", "No añade el prefijo de denoise al prompt")
        self.no_preprocess_row = self._make_switch(
            "Omitir preprocesado del prompt", "No recorta silencios ni añade puntuación final a la referencia"
        )
        self.no_fa_row = self._make_switch(
            "Desactivar flash attention", "Equivalente a --no-fa (útil si hay problemas de memoria)"
        )
        self.clamp_fp16_row = self._make_switch(
            "Limitar a FP16", "Equivalente a --clamp-fp16"
        )
        for row in (self.no_denoise_row, self.no_preprocess_row, self.no_fa_row, self.clamp_fp16_row):
            self.gen_expander.add_row(row)

        group.add(self.gen_expander)

        # --- Modelos ----------------------------------------------------------------
        self.models_expander = Adw.ExpanderRow()
        self.models_expander.set_title("Modelos")
        self.model_row = Adw.EntryRow()
        self.model_row.set_title("Modelo LLM (GGUF)")
        self.model_row.set_text(str(DEFAULT_MODEL))
        self.model_row.set_show_apply_button(False)
        self.model_row.add_suffix(
            self._make_suffix_button("folder-symbolic", "Elegir modelo GGUF…", lambda *_: self._on_choose_model("model"))
        )
        self.model_row.connect("changed", lambda *_: self._update_models_subtitle())
        self.models_expander.add_row(self.model_row)

        self.codec_row = Adw.EntryRow()
        self.codec_row.set_title("Códec / tokenizer (GGUF)")
        self.codec_row.set_text(str(DEFAULT_CODEC))
        self.codec_row.set_show_apply_button(False)
        self.codec_row.add_suffix(
            self._make_suffix_button("folder-symbolic", "Elegir códec GGUF…", lambda *_: self._on_choose_model("codec"))
        )
        self.codec_row.connect("changed", lambda *_: self._update_models_subtitle())
        self.models_expander.add_row(self.codec_row)

        self.download_models_row = Adw.ActionRow()
        self.download_models_row.set_title("Descargar modelos recomendados")
        self.download_models_row.set_subtitle(
            f"≈ {fmt_bytes(MODEL_TOTAL_SIZE)} · se guardan en tu carpeta de usuario"
        )
        self.download_models_row.set_tooltip_text(str(MODELS_DIR))
        self.download_models_btn = Gtk.Button(label="Descargar…")
        self.download_models_btn.set_valign(Gtk.Align.CENTER)
        self.download_models_btn.set_tooltip_text(
            f"Descargar los modelos GGUF desde Hugging Face en {MODELS_DIR}"
        )
        self.download_models_btn.connect("clicked", self._on_download_models)
        self.download_models_row.add_suffix(self.download_models_btn)
        self.models_expander.add_row(self.download_models_row)
        group.add(self.models_expander)

        self._update_models_subtitle()
        return group

    def _build_log_section(self) -> Gtk.Widget:
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label="Registro", xalign=0.0, hexpand=True)
        title.add_css_class("heading")

        copy_btn = Gtk.Button(label="Copiar")
        copy_btn.add_css_class("flat")
        copy_btn.set_valign(Gtk.Align.CENTER)
        copy_btn.connect("clicked", self._on_copy_log)

        clear_btn = Gtk.Button(label="Limpiar")
        clear_btn.add_css_class("flat")
        clear_btn.set_valign(Gtk.Align.CENTER)
        clear_btn.connect("clicked", lambda *_: self._clear_log())

        header.append(title)
        header.append(copy_btn)
        header.append(clear_btn)
        section.append(header)

        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_cursor_visible(False)
        self.log_view.set_monospace(True)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.log_view.set_top_margin(10)
        self.log_view.set_bottom_margin(10)
        self.log_view.set_left_margin(12)
        self.log_view.set_right_margin(12)
        self.log_view.add_css_class("log-textview")
        self.log_buffer = self.log_view.get_buffer()

        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        log_scroll.set_size_request(-1, 150)
        log_scroll.set_has_frame(False)
        log_scroll.add_css_class("card")
        log_scroll.add_css_class("card-scroll")
        log_scroll.set_child(self.log_view)
        section.append(log_scroll)

        return section

    def _build_status_bar(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.set_margin_top(2)

        self.status_label = Gtk.Label(label="Listo.", xalign=0.0, hexpand=True)
        self.status_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_label.add_css_class("dim-label")
        self.status_label.add_css_class("caption")

        self.progress = Gtk.ProgressBar()
        self.progress.set_valign(Gtk.Align.CENTER)
        self.progress.set_size_request(190, -1)
        self.progress.set_visible(False)

        box.append(self.status_label)
        box.append(self.progress)
        return box

    # ---------------------------------------------------------------------------------
    # Utilidades de interfaz
    # ---------------------------------------------------------------------------------
    def _toast(self, message: str, timeout: int = 4):
        toast = Adw.Toast.new(message)
        toast.set_timeout(timeout)
        self.toast_overlay.add_toast(toast)

    def set_status(self, text: str, error: bool = False):
        self.status_label.set_text(text)
        self.status_label.set_tooltip_text(text)
        if error:
            self.status_label.add_css_class("status-error")
            self.status_label.remove_css_class("dim-label")
        else:
            self.status_label.remove_css_class("status-error")
            self.status_label.add_css_class("dim-label")

    def show_error(self, message: str):
        self.set_status(message, error=True)
        self.append_log(f"[GUI] ERROR: {message}")
        self._toast(message, 5)

    def _on_prompt_changed(self, buffer: Gtk.TextBuffer):
        start, end = buffer.get_bounds()
        text = buffer.get_text(start, end, False)
        self.prompt_placeholder.set_visible(len(text) == 0)
        self.count_label.set_text(f"{len(text)} caracteres")

    def _on_clear_prompt(self, *_):
        self.prompt_buffer.set_text("")
        self.prompt_view.grab_focus()

    def _update_mode_rows(self, *_):
        mode = combo_value(self.mode_row, MODES)
        for row in self.design_rows:
            row.set_visible(mode == "design")
        for row in self.clone_rows:
            row.set_visible(mode == "clone")

    def _on_design_changed(self, *_):
        if self._syncing_instruct:
            return
        parts = []
        for row, options in self._design_combos:
            value = combo_value(row, options)
            if value:
                parts.append(value)
        text = ", ".join(parts)
        self._syncing_instruct = True
        try:
            self.instruct_row.set_text(text)
        finally:
            self._syncing_instruct = False

    def _update_models_subtitle(self):
        model_name = Path(self.model_row.get_text().strip() or "—").name
        codec_name = Path(self.codec_row.get_text().strip() or "—").name
        self.models_expander.set_subtitle(f"{model_name} · {codec_name}")

    # --- biblioteca de voces guardadas --------------------------------------------------
    def _read_voices_metadata(self) -> list[dict]:
        try:
            with open(VOICES_INDEX, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError, TypeError):
            return []
        items = data.get("voices") if isinstance(data, dict) else data
        if not isinstance(items, list):
            return []
        result: list[dict] = []
        seen_names: set[str] = set()
        seen_files: set[str] = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            file_name = item.get("file")
            ref_text = item.get("ref_text", "")
            if not isinstance(name, str) or not name.strip():
                continue
            if not isinstance(file_name, str) or not file_name.strip():
                continue
            if not isinstance(ref_text, str):
                ref_text = ""
            safe_file = Path(file_name).name
            if not safe_file.lower().endswith(".rvq"):
                continue
            if not (VOICES_DIR / safe_file).is_file():
                continue
            if name.casefold() in seen_names or safe_file.casefold() in seen_files:
                continue
            seen_names.add(name.casefold())
            seen_files.add(safe_file.casefold())
            result.append({"name": name.strip(), "file": safe_file, "ref_text": ref_text})
        return result

    def _write_voices_metadata(self, entries: list[dict]) -> bool:
        tmp_file = VOICES_INDEX.with_name(VOICES_INDEX.name + ".tmp")
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            with open(tmp_file, "w", encoding="utf-8") as fh:
                json.dump({"voices": entries}, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            os.replace(tmp_file, VOICES_INDEX)
            return True
        except OSError as exc:
            self.append_log(f"[GUI] No se pudo guardar el índice de voces: {exc}")
            try:
                tmp_file.unlink(missing_ok=True)
            except OSError:
                pass
            return False

    def _reload_voices_model(self, select_file: str | None = None):
        self._voices = self._read_voices_metadata()
        if self._voices:
            labels = ["— Seleccionar voz —"] + [entry["name"] for entry in self._voices]
        else:
            labels = ["Sin voces guardadas"]
        busy = self._running or self._converting or self._saving_voice or self._downloading_models
        self._loading_voices = True
        try:
            self.voices_row.set_model(Gtk.StringList.new(labels))
            self.voices_row.set_sensitive(bool(self._voices) and not busy)
            if select_file is not None:
                selected = 0
                for i, entry in enumerate(self._voices, start=1):
                    if entry["file"] == select_file:
                        selected = i
                        break
                self.voices_row.set_selected(selected)
            else:
                self.voices_row.set_selected(0)
        finally:
            self._loading_voices = False
        if select_file is None:
            self._sync_voice_selection()

    def _sync_voice_selection(self):
        if self._loading_voices or not hasattr(self, "voices_row"):
            return
        selected = 0
        if self._ref_path is not None and self._voices:
            try:
                current = self._ref_path.resolve()
            except OSError:
                current = self._ref_path
            for i, entry in enumerate(self._voices, start=1):
                candidate = VOICES_DIR / entry["file"]
                try:
                    candidate_resolved = candidate.resolve()
                except OSError:
                    candidate_resolved = candidate
                if candidate_resolved == current:
                    selected = i
                    break
        self._syncing_voices = True
        try:
            self.voices_row.set_selected(selected)
        finally:
            self._syncing_voices = False

    def _on_voice_selected(self, *_args):
        if self._loading_voices or self._syncing_voices or self._loading_config:
            return
        idx = self.voices_row.get_selected()
        if idx == Gtk.INVALID_LIST_POSITION or idx <= 0 or idx > len(self._voices):
            return
        entry = self._voices[idx - 1]
        path = VOICES_DIR / entry["file"]
        if not path.is_file():
            self._toast(f"La voz «{entry['name']}» ya no está disponible.", 5)
            self._reload_voices_model()
            return
        self._ref_path = path
        self.ref_row.set_subtitle(str(path))
        self.ref_row.set_tooltip_text(str(path))
        self.ref_text_row.set_text(entry["ref_text"])
        self.append_log(f"[GUI] Voz cargada: {entry['name']} ({path})")
        self._toast(f"Voz cargada: {entry['name']}")
        self._on_config_changed()

    def _on_save_voice(self, *_args):
        if self._running or self._converting or self._saving_voice or self._downloading_models:
            return
        if self._ref_path is None or not self._ref_path.is_file():
            self.show_error("Selecciona un audio de referencia antes de guardar la voz.")
            return
        if not self.ref_text_row.get_text().strip():
            self.show_error("Escribe la transcripción antes de guardar la voz.")
            return
        if not CODEC_BIN.is_file() or not os.access(CODEC_BIN, os.X_OK):
            self.show_error(
                f"No se encontró el ejecutable omnivoice-codec en {CODEC_BIN}. "
                "Compila e instala con Meson (`meson install -C build`) o define NEONATOX_CODEC_BIN."
            )
            return
        codec = resolve_project_path(self.codec_row.get_text())
        if not self.codec_row.get_text().strip() or not codec.is_file():
            self.show_error(
                f"No se encontró el códec/tokenizer: {codec}. "
                "Abre Avanzado > Modelos y pulsa «Descargar…»."
            )
            return
        suffix = self._ref_path.suffix.lower()
        if suffix in REF_TRANSCODE_SUFFIXES and not shutil.which("ffmpeg"):
            self.show_error(f"Para guardar una referencia {suffix} se necesita ffmpeg instalado.")
            return
        selected = self.voices_row.get_selected()
        if selected != Gtk.INVALID_LIST_POSITION and 1 <= selected <= len(self._voices):
            default_name = self._voices[selected - 1]["name"]
        else:
            default_name = self._ref_path.stem
        self._show_voice_name_dialog(default_name)

    def _show_voice_name_dialog(self, default_name: str):
        dialog = Adw.AlertDialog()
        dialog.set_heading("Guardar voz")
        dialog.set_body("Ponle un nombre para reutilizarla cuando quieras.")
        entry = Gtk.Entry()
        entry.set_text(default_name)
        entry.set_placeholder_text("p. ej. María")
        entry.set_activates_default(True)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Cancelar")
        dialog.add_response("save", "Guardar")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_voice_name_response, entry)
        self._voice_dialog = dialog
        dialog.present(self)
        entry.grab_focus()
        entry.select_region(0, -1)

    def _on_voice_name_response(self, dialog, response: str, entry: Gtk.Entry):
        self._voice_dialog = None
        if response != "save":
            return
        name = entry.get_text().strip()
        if not name:
            self.show_error("El nombre de la voz no puede estar vacío.")
            return
        if len(name) > 120:
            name = name[:120].strip()
        existing = None
        for entry_data in self._voices:
            if entry_data["name"].casefold() == name.casefold():
                existing = entry_data
                break
        if existing is not None:
            confirm = Adw.AlertDialog()
            confirm.set_heading("¿Reemplazar voz?")
            confirm.set_body(
                f"Ya existe una voz llamada «{existing['name']}». ¿Quieres sobrescribirla?"
            )
            confirm.add_response("cancel", "Cancelar")
            confirm.add_response("replace", "Reemplazar")
            confirm.set_response_appearance("replace", Adw.ResponseAppearance.DESTRUCTIVE)
            confirm.set_default_response("cancel")
            confirm.set_close_response("cancel")
            confirm.connect("response", self._on_voice_replace_response, name, existing)
            self._voice_dialog = confirm
            confirm.present(self)
            return
        self._begin_save_voice(name, None)

    def _on_voice_replace_response(self, dialog, response: str, name: str, existing: dict):
        self._voice_dialog = None
        if response == "replace":
            self._begin_save_voice(name, existing)

    def _begin_save_voice(self, name: str, existing: dict | None):
        if self._ref_path is None or not self._ref_path.is_file():
            self.show_error("Selecciona un audio de referencia válido antes de guardar la voz.")
            return
        ref_text = self.ref_text_row.get_text()
        if not ref_text.strip():
            self.show_error("Escribe la transcripción antes de guardar la voz.")
            return
        try:
            VOICES_DIR.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.show_error(f"No se pudo crear la carpeta de voces: {exc}")
            return
        if existing is not None:
            target = VOICES_DIR / existing["file"]
        else:
            slug = slugify_voice_name(name)
            used = {entry["file"].casefold() for entry in self._voices}
            file_name = f"{slug}.rvq"
            counter = 2
            while file_name.casefold() in used or (VOICES_DIR / file_name).exists():
                file_name = f"{slug}-{counter}.rvq"
                counter += 1
            target = VOICES_DIR / file_name
        ctx = {
            "name": name,
            "source": self._ref_path,
            "target": target,
            "codec": resolve_project_path(self.codec_row.get_text()),
            "ref_text": ref_text,
            "existing": existing,
        }
        self._voice_save_ctx = ctx
        self._saving_voice = True
        self._voice_cancel = False
        self._voice_proc = None
        self._show_progress_popup(
            "Guardando voz", "Preparando voz…", f"{name} · {self._ref_path.name} → {target.name}"
        )
        self._start_pulse()
        self.set_status(f"Guardando voz «{name}»…")
        self._update_controls()
        threading.Thread(target=self._voice_save_worker, args=(ctx,), daemon=True).start()

    def _voice_phase(self, phase: str, detail: str = ""):
        if not self._saving_voice or self._voice_cancel:
            return False
        self._set_phase(phase, detail=detail, title="Guardando voz", indeterminate=True)
        return False

    def _run_voice_cmd(self, cmd: list[str]) -> tuple[int, str]:
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
            )
        except OSError as exc:
            return -1, str(exc)
        self._voice_proc = proc
        if self._voice_cancel:
            try:
                proc.terminate()
            except OSError:
                pass
        try:
            out, _ = proc.communicate()
        except OSError:
            out = ""
        self._voice_proc = None
        return proc.returncode, (out or "")

    def _voice_save_worker(self, ctx: dict):
        source: Path = ctx["source"]
        target: Path = ctx["target"]
        codec: Path = ctx["codec"]
        name: str = ctx["name"]
        temp_dir = Path(GLib.get_user_runtime_dir() or tempfile.gettempdir())
        temp_wav = temp_dir / f"neonatox-tts-voice-{os.getpid()}.wav"
        temp_rvq = temp_wav.with_suffix(".rvq")
        tmp_out = target.with_name(target.name + ".tmp")
        temp_paths = [temp_wav, temp_rvq, tmp_out]

        def cleanup():
            for path in temp_paths:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

        ok = False
        error = ""
        try:
            temp_dir.mkdir(parents=True, exist_ok=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            cleanup()
            suffix = source.suffix.lower()
            if self._voice_cancel:
                raise RuntimeError("__cancel__")
            if suffix == ".rvq":
                GLib.idle_add(self._voice_phase, "Guardando voz…", f"{name} · copiando RVQ")
                shutil.copyfile(source, tmp_out)
            else:
                if suffix == ".wav":
                    GLib.idle_add(self._voice_phase, "Preparando audio…", f"{name} · preparando WAV temporal")
                    shutil.copyfile(source, temp_wav)
                else:
                    ffmpeg = shutil.which("ffmpeg")
                    if not ffmpeg:
                        raise RuntimeError("Se necesita ffmpeg para preparar esta referencia.")
                    GLib.idle_add(
                        self._voice_phase,
                        "Convirtiendo audio…",
                        f"{name} · {source.name} → WAV 24 kHz mono",
                    )
                    rc, out = self._run_voice_cmd(build_ffmpeg_convert_cmd(ffmpeg, source, temp_wav))
                    if self._voice_cancel:
                        raise RuntimeError("__cancel__")
                    if rc != 0 or not temp_wav.is_file():
                        lines = [ln for ln in out.splitlines() if ln.strip()]
                        raise RuntimeError(lines[-1] if lines else "ffmpeg falló al convertir el audio.")
                if self._voice_cancel:
                    raise RuntimeError("__cancel__")
                GLib.idle_add(self._voice_phase, "Codificando voz…", f"{name} · omnivoice-codec → RVQ")
                codec_cmd = [str(CODEC_BIN), "--model", str(codec), "-i", str(temp_wav)]
                threads = int(round(self.threads_row.get_value()))
                if threads > 0:
                    codec_cmd += ["--threads", str(threads)]
                rc, out = self._run_voice_cmd(codec_cmd)
                if self._voice_cancel:
                    raise RuntimeError("__cancel__")
                if rc != 0 or not temp_rvq.is_file():
                    lines = [ln for ln in out.splitlines() if ln.strip()]
                    raise RuntimeError(lines[-1] if lines else "omnivoice-codec no generó el archivo .rvq.")
                shutil.move(str(temp_rvq), str(tmp_out))
            if self._voice_cancel:
                raise RuntimeError("__cancel__")
            os.replace(tmp_out, target)
            ok = True
        except RuntimeError as exc:
            error = str(exc)
        except Exception as exc:
            error = str(exc)
        finally:
            cleanup()
        cancelled = error == "__cancel__" or self._voice_cancel
        GLib.idle_add(self._on_save_voice_finished, ok, error, cancelled, ctx)

    def _on_save_voice_finished(self, ok: bool, error: str, cancelled: bool, ctx: dict):
        if self._voice_cancel:
            cancelled = True
        self._voice_cancel = False
        self._saving_voice = False
        self._voice_proc = None
        self._voice_save_ctx = None
        self._stop_pulse()
        self._close_progress_popup()
        self.cancel_btn.set_sensitive(True)
        if self._popup_cancel_btn is not None:
            self._popup_cancel_btn.set_sensitive(True)
        if cancelled:
            self.append_log("[GUI] Guardado de voz cancelado por el usuario.")
            self.set_status("Guardado de voz cancelado.")
            self._update_controls()
            return False
        if not ok:
            self._update_controls()
            self.show_error(f"No se pudo guardar la voz: {error}")
            return False
        name = ctx["name"]
        target: Path = ctx["target"]
        existing = ctx["existing"]
        entry = {"name": name, "file": target.name, "ref_text": ctx["ref_text"]}
        if existing is not None:
            voices = []
            replaced = False
            for voice in self._voices:
                if voice["file"] == existing["file"]:
                    voices.append(entry)
                    replaced = True
                else:
                    voices.append(voice)
            if not replaced:
                voices.append(entry)
        else:
            voices = list(self._voices) + [entry]
        self._voices = voices
        if not self._write_voices_metadata(self._voices):
            self._update_controls()
            self.show_error("La voz se codificó, pero no se pudo actualizar el índice de voces.")
            return False
        self._ref_path = target
        self.ref_row.set_subtitle(str(target))
        self.ref_row.set_tooltip_text(str(target))
        self.ref_text_row.set_text(ctx["ref_text"])
        self._reload_voices_model(select_file=target.name)
        self._on_config_changed()
        self.append_log(f"[GUI] Voz guardada: {name} → {target}")
        self.set_status(f"Voz guardada: {name}")
        self._toast(f"Voz guardada: {name}")
        self._update_controls()
        return False

    # --- descarga de modelos ------------------------------------------------------------
    def _model_file_ready(self, entry: dict) -> bool:
        target = MODELS_DIR / entry["filename"]
        try:
            return target.is_file() and target.stat().st_size == entry["size"]
        except OSError:
            return False

    def _on_download_models(self, *_args):
        if self._running or self._converting or self._saving_voice or self._downloading_models:
            return
        missing = [entry for entry in MODEL_DOWNLOADS if not self._model_file_ready(entry)]
        all_present = not missing
        if all_present:
            body = (
                "Los modelos recomendados ya están descargados en tu carpeta de usuario:\n"
                f"{MODELS_DIR}\n\n¿Quieres descargarlos de nuevo?"
            )
            action_label = "Volver a descargar"
        else:
            total = sum(entry["size"] for entry in missing)
            lines = "\n".join(
                f"• {entry['filename']} ({fmt_bytes(entry['size'])})" for entry in missing
            )
            body = (
                f"Se descargarán {fmt_bytes(total)} en tu carpeta de usuario:\n"
                f"{MODELS_DIR}\n\n{lines}"
            )
            action_label = "Descargar"
        dialog = Adw.AlertDialog()
        dialog.set_heading("Descargar modelos")
        dialog.set_body(body)
        dialog.add_response("cancel", "Cancelar")
        dialog.add_response("download", action_label)
        dialog.set_response_appearance("download", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("download")
        dialog.set_close_response("cancel")
        dialog._neonatox_force_redownload = all_present
        dialog.connect("response", self._on_download_models_response)
        self._model_dialog = dialog
        dialog.present(self)

    def _on_download_models_response(self, dialog, response: str):
        self._model_dialog = None
        if response == "download":
            self._begin_model_download(bool(getattr(dialog, "_neonatox_force_redownload", False)))

    def _begin_model_download(self, force_redownload: bool = False):
        if self._running or self._converting or self._saving_voice or self._downloading_models:
            return
        try:
            MODELS_DIR.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.show_error(f"No se pudo crear la carpeta de modelos {MODELS_DIR}: {exc}")
            return
        self._downloading_models = True
        self._model_download_cancel = False
        ctx = {
            "entries": [dict(entry) for entry in MODEL_DOWNLOADS],
            "force": force_redownload,
            "response": None,
            "current_part": None,
        }
        self._model_download_ctx = ctx
        self._show_progress_popup(
            "Descargando modelos",
            "Conectando con Hugging Face…",
            f"Destino: {MODELS_DIR}",
        )
        self._set_progress_fraction(
            0.0,
            "Conectando con Hugging Face…",
            f"0 B de {fmt_bytes(MODEL_TOTAL_SIZE)}",
        )
        self.set_status("Descargando modelos…")
        self._update_controls()
        threading.Thread(target=self._model_download_worker, args=(ctx,), daemon=True).start()

    def _model_download_worker(self, ctx: dict):
        entries = ctx["entries"]
        force = bool(ctx["force"])
        total = sum(int(entry["size"]) for entry in entries) or 1
        completed = 0
        ok = False
        error = ""
        current_entry: dict | None = None
        try:
            MODELS_DIR.mkdir(parents=True, exist_ok=True)
            for entry in entries:
                current_entry = entry
                if self._model_download_cancel:
                    raise ModelDownloadCancelled()
                target = MODELS_DIR / entry["filename"]
                part = target.with_name(target.name + ".part")
                ctx["current_part"] = part
                try:
                    complete = (
                        not force
                        and target.is_file()
                        and target.stat().st_size == entry["size"]
                    )
                except OSError:
                    complete = False
                if complete:
                    completed += int(entry["size"])
                    GLib.idle_add(self._model_download_progress, completed, total, entry, True)
                    continue
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    pass
                url = MODEL_DOWNLOAD_URL.format(repo=MODEL_REPO, filename=entry["filename"])
                request = urllib.request.Request(
                    url, headers={"User-Agent": f"NeonatoxTTS/{APP_VERSION}"}
                )
                GLib.idle_add(self._model_download_progress, completed, total, entry, False)
                with urllib.request.urlopen(request, timeout=60) as response:
                    ctx["response"] = response
                    with open(part, "wb") as out:
                        downloaded = 0
                        last_report = 0.0
                        while True:
                            if self._model_download_cancel:
                                raise ModelDownloadCancelled()
                            chunk = response.read(256 * 1024)
                            if not chunk:
                                break
                            out.write(chunk)
                            downloaded += len(chunk)
                            now = time.monotonic()
                            if now - last_report >= 0.12:
                                last_report = now
                                GLib.idle_add(
                                    self._model_download_progress,
                                    completed + downloaded,
                                    total,
                                    entry,
                                    False,
                                )
                        out.flush()
                ctx["response"] = None
                if self._model_download_cancel:
                    raise ModelDownloadCancelled()
                actual = part.stat().st_size
                if actual != int(entry["size"]):
                    raise RuntimeError(
                        f"{entry['filename']}: descarga incompleta "
                        f"({fmt_bytes(actual)} de {fmt_bytes(entry['size'])})."
                    )
                os.replace(part, target)
                ctx["current_part"] = None
                completed += int(entry["size"])
                GLib.idle_add(self._model_download_progress, completed, total, entry, True)
            ok = True
        except ModelDownloadCancelled:
            ok = False
        except urllib.error.HTTPError as exc:
            ok = False
            if not self._model_download_cancel:
                filename = current_entry["filename"] if current_entry else "modelo"
                error = f"error HTTP {exc.code} al descargar {filename}."
        except urllib.error.URLError as exc:
            ok = False
            if not self._model_download_cancel:
                error = f"no se pudo conectar: {exc.reason}"
        except Exception as exc:
            ok = False
            if not self._model_download_cancel:
                error = str(exc)
        finally:
            part = ctx.get("current_part")
            if part is not None:
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    pass
        cancelled = self._model_download_cancel or (not ok and not error)
        GLib.idle_add(self._on_model_download_finished, ok, error, cancelled)

    def _model_download_progress(self, done_bytes: int, total: int, entry: dict, done: bool):
        if not self._downloading_models or self._model_download_cancel:
            return False
        fraction = min(1.0, max(0.0, done_bytes / max(1, total)))
        if done:
            phase = f"{entry['filename']} completado"
        else:
            phase = f"Descargando {entry['label']}…"
        detail = f"{fmt_bytes(done_bytes)} de {fmt_bytes(total)} · {entry['filename']}"
        self._set_progress_fraction(fraction, popup_phase=phase, popup_detail=detail)
        return False

    def _on_model_download_finished(self, ok: bool, error: str, cancelled: bool):
        if self._model_download_cancel:
            cancelled = True
        self._model_download_cancel = False
        self._downloading_models = False
        self._model_download_ctx = None
        self._stop_pulse()
        self._close_progress_popup()
        self.cancel_btn.set_sensitive(True)
        if self._popup_cancel_btn is not None:
            self._popup_cancel_btn.set_sensitive(True)
        if cancelled:
            self.append_log("[GUI] Descarga de modelos cancelada por el usuario.")
            self.set_status("Descarga de modelos cancelada.")
            self._update_controls()
            return False
        if not ok:
            self._update_controls()
            self.show_error(f"No se pudieron descargar los modelos: {error}")
            return False
        self.model_row.set_text(str(DEFAULT_MODEL))
        self.codec_row.set_text(str(DEFAULT_CODEC))
        self._update_models_subtitle()
        self._on_config_changed()
        self.append_log(f"[GUI] Modelos descargados en {MODELS_DIR}")
        self.set_status("Modelos descargados. Ya puedes generar audio.")
        self._toast("Modelos descargados")
        self._update_controls()
        return False

    # --- persistencia de configuracion --------------------------------------------------
    def _connect_config_signals(self):
        self.prompt_buffer.connect("changed", self._on_config_changed)
        self.mode_row.connect("notify::selected", self._on_config_changed)
        self.lang_row.connect("changed", self._on_config_changed)
        for row, _options in self._design_combos:
            row.connect("notify::selected", self._on_config_changed)
        self.instruct_row.connect("changed", self._on_config_changed)
        self.ref_text_row.connect("changed", self._on_config_changed)
        self.format_row.connect("notify::selected", self._on_config_changed)
        self.auto_output_row.connect("notify::active", self._on_auto_output_changed)
        self.output_row.connect("changed", self._on_config_changed)
        self.device_row.connect("notify::selected", self._on_config_changed)
        self.autoplay_row.connect("notify::active", self._on_config_changed)
        for row in (
            self.seed_row, self.steps_row, self.duration_row,
            self.chunk_duration_row, self.chunk_threshold_row,
            self.threads_row,
        ):
            row.connect("notify::value", self._on_config_changed)
        for row in (
            self.no_denoise_row, self.no_preprocess_row,
            self.no_fa_row, self.clamp_fp16_row,
        ):
            row.connect("notify::active", self._on_config_changed)
        self.model_row.connect("changed", self._on_config_changed)
        self.codec_row.connect("changed", self._on_config_changed)

    def _default_config(self) -> dict:
        return {
            "prompt": "",
            "mode": "auto",
            "language": "Spanish",
            "design": [options[0][1] for _row, options in self._design_combos],
            "instruct": "",
            "ref_path": "",
            "ref_text": "",
            "format": "wav16",
            "auto_output": True,
            "output": str(DEFAULT_OUTPUT),
            "device": "",
            "cpu_threads": 0,
            "autoplay": True,
            "seed": -1,
            "steps": 32,
            "duration": 0.0,
            "chunk_duration": 15.0,
            "chunk_threshold": 30.0,
            "no_denoise": False,
            "no_preprocess": False,
            "no_fa": False,
            "clamp_fp16": False,
            "model": str(DEFAULT_MODEL),
            "codec": str(DEFAULT_CODEC),
            "window_size": [1180, 880],
        }

    def _sanitize_config(self, data) -> dict:
        """Mezcla los datos leidos con los valores por defecto y valida tipos."""
        defaults = self._default_config()
        if not isinstance(data, dict):
            return defaults
        cfg = dict(defaults)
        for key in (
            "prompt", "mode", "language", "instruct", "ref_path", "ref_text",
            "format", "output", "device", "model", "codec",
        ):
            if isinstance(data.get(key), str):
                cfg[key] = data[key]
        for key in ("autoplay", "auto_output", "no_denoise", "no_preprocess", "no_fa", "clamp_fp16"):
            if isinstance(data.get(key), bool):
                cfg[key] = data[key]
        for key in ("seed", "steps", "cpu_threads"):
            value = data.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                cfg[key] = int(round(value))
        for key in ("duration", "chunk_duration", "chunk_threshold"):
            value = data.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                cfg[key] = float(value)
        design = data.get("design")
        if isinstance(design, list):
            cleaned = []
            for i in range(len(self._design_combos)):
                value = design[i] if i < len(design) else ""
                cleaned.append(value if isinstance(value, str) else defaults["design"][i])
            cfg["design"] = cleaned
        size = data.get("window_size")
        if (
            isinstance(size, list) and len(size) == 2
            and all(
                isinstance(v, (int, float)) and not isinstance(v, bool)
                and math.isfinite(v) and v > 0
                for v in size
            )
        ):
            cfg["window_size"] = [int(round(size[0])), int(round(size[1]))]
        return cfg

    def _collect_config(self) -> dict:
        return {
            "prompt": self.prompt_buffer.get_text(
                self.prompt_buffer.get_start_iter(), self.prompt_buffer.get_end_iter(), False
            ),
            "mode": combo_value(self.mode_row, MODES),
            "language": self.lang_row.get_text(),
            "design": [combo_value(row, options) for row, options in self._design_combos],
            "instruct": self.instruct_row.get_text(),
            "ref_path": str(self._ref_path) if self._ref_path else "",
            "ref_text": self.ref_text_row.get_text(),
            "format": combo_value(self.format_row, FORMATS),
            "auto_output": bool(self.auto_output_row.get_active()),
            "output": self.output_row.get_text(),
            "device": combo_value(self.device_row, DEVICES),
            "cpu_threads": int(round(self.threads_row.get_value())),
            "autoplay": bool(self.autoplay_row.get_active()),
            "seed": int(round(self.seed_row.get_value())),
            "steps": int(round(self.steps_row.get_value())),
            "duration": float(self.duration_row.get_value()),
            "chunk_duration": float(self.chunk_duration_row.get_value()),
            "chunk_threshold": float(self.chunk_threshold_row.get_value()),
            "no_denoise": bool(self.no_denoise_row.get_active()),
            "no_preprocess": bool(self.no_preprocess_row.get_active()),
            "no_fa": bool(self.no_fa_row.get_active()),
            "clamp_fp16": bool(self.clamp_fp16_row.get_active()),
            "model": self.model_row.get_text(),
            "codec": self.codec_row.get_text(),
            "window_size": [self.get_width(), self.get_height()],
        }

    def _save_config(self):
        config = self._collect_config()
        tmp_file = CONFIG_FILE.parent / (CONFIG_FILE.name + ".tmp")
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            with open(tmp_file, "w", encoding="utf-8") as fh:
                json.dump(config, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            os.replace(tmp_file, CONFIG_FILE)
        except OSError as exc:
            self.append_log(f"[GUI] No se pudo guardar la configuración: {exc}")
            try:
                tmp_file.unlink(missing_ok=True)
            except OSError:
                pass

    def _apply_config(self, cfg: dict):
        self._loading_config = True
        try:
            self.prompt_buffer.set_text(cfg["prompt"])
            select_combo_by_value(self.mode_row, MODES, cfg["mode"])
            self.lang_row.set_text(cfg["language"])

            old_syncing = self._syncing_instruct
            self._syncing_instruct = True
            try:
                for (row, options), value in zip(self._design_combos, cfg["design"]):
                    select_combo_by_value(row, options, value)
            finally:
                self._syncing_instruct = old_syncing
            # La instruccion se aplica despues de los combos para conservar
            # posibles ediciones manuales guardadas.
            self.instruct_row.set_text(cfg["instruct"])

            ref_path = cfg["ref_path"]
            if ref_path and Path(ref_path).is_file():
                self._ref_path = Path(ref_path)
                self.ref_row.set_subtitle(ref_path)
                self.ref_row.set_tooltip_text(ref_path)
            else:
                self._ref_path = None
                self.ref_row.set_subtitle(REF_DEFAULT_SUBTITLE)
                self.ref_row.set_tooltip_text("")
            # No se usa _set_reference() para no sobrescribir la transcripcion guardada.
            self.ref_text_row.set_text(cfg["ref_text"])
            self._sync_voice_selection()

            select_combo_by_value(self.format_row, FORMATS, cfg["format"])
            self.auto_output_row.set_active(bool(cfg["auto_output"]))
            self._sync_output_row_mode()
            self.output_row.set_text(cfg["output"])
            select_combo_by_value(self.device_row, DEVICES, cfg["device"])
            self.threads_row.set_value(cfg["cpu_threads"])
            self.autoplay_row.set_active(cfg["autoplay"])

            self.seed_row.set_value(cfg["seed"])
            self.steps_row.set_value(cfg["steps"])
            self.duration_row.set_value(cfg["duration"])
            self.chunk_duration_row.set_value(cfg["chunk_duration"])
            self.chunk_threshold_row.set_value(cfg["chunk_threshold"])

            self.no_denoise_row.set_active(cfg["no_denoise"])
            self.no_preprocess_row.set_active(cfg["no_preprocess"])
            self.no_fa_row.set_active(cfg["no_fa"])
            self.clamp_fp16_row.set_active(cfg["clamp_fp16"])

            self.model_row.set_text(cfg["model"])
            self.codec_row.set_text(cfg["codec"])
            self._update_models_subtitle()

            width, height = cfg["window_size"]
            self.set_default_size(int(width), int(height))
        finally:
            self._loading_config = False
        self._update_mode_rows()
        self._update_controls()

    def _load_config(self):
        data = {}
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError, TypeError):
            # Archivo inexistente, ilegible o JSON corrupto: usar valores por defecto.
            data = {}
        self._apply_config(self._sanitize_config(data))

    def _on_config_changed(self, *_args):
        if self._loading_config:
            return
        if self._save_source_id:
            GLib.source_remove(self._save_source_id)
        self._save_source_id = GLib.timeout_add(600, self._flush_deferred_save)

    def _flush_deferred_save(self):
        self._save_source_id = 0
        if not self._loading_config:
            self._save_config()
        return False

    def _cancel_pending_save(self):
        if self._save_source_id:
            GLib.source_remove(self._save_source_id)
            self._save_source_id = 0

    def on_reset_config(self, *_args):
        self._cancel_pending_save()
        try:
            CONFIG_FILE.unlink(missing_ok=True)
        except OSError as exc:
            self.append_log(f"[GUI] No se pudo borrar la configuración: {exc}")
        self._apply_config(self._default_config())
        self._toast("Configuración restaurada")

    # --- registro ---------------------------------------------------------------------
    def _clear_log(self):
        self.log_buffer.set_text("")

    def append_log(self, text: str):
        buf = self.log_buffer
        buf.insert(buf.get_end_iter(), text + "\n")
        count = buf.get_char_count()
        if count > MAX_LOG_CHARS:
            buf.delete(buf.get_start_iter(), buf.get_iter_at_offset(count - MAX_LOG_CHARS + 60_000))
        GLib.idle_add(self._scroll_log_to_end)

    def _scroll_log_to_end(self):
        self.log_view.scroll_to_iter(self.log_buffer.get_end_iter(), 0.0, False, 0.0, 0.0)
        return False

    def _on_copy_log(self, *_):
        start, end = self.log_buffer.get_bounds()
        text = self.log_buffer.get_text(start, end, False)
        if text:
            Gdk.Display.get_default().get_clipboard().set(text)
            self._toast("Registro copiado al portapapeles")

    # --- dialogos de archivo ------------------------------------------------------------
    def _file_filters(self, patterns, name: str):
        store = Gio.ListStore.new(Gtk.FileFilter)
        special = Gtk.FileFilter()
        special.set_name(name)
        for pattern in patterns:
            special.add_pattern(pattern)
        all_files = Gtk.FileFilter()
        all_files.set_name("Todos los archivos")
        all_files.add_pattern("*")
        store.append(special)
        store.append(all_files)
        return store, special

    def _open_dialog(self, title: str, patterns, pattern_name: str, initial_dir: Path | None, on_chosen):
        dialog = Gtk.FileDialog()
        dialog.set_title(title)
        dialog.set_modal(True)
        if initial_dir is not None and initial_dir.is_dir():
            dialog.set_initial_folder(Gio.File.new_for_path(str(initial_dir)))
        store, default = self._file_filters(patterns, pattern_name)
        dialog.set_filters(store)
        dialog.set_default_filter(default)
        self._dialog = dialog

        def finished(dlg, result):
            try:
                file = dlg.open_finish(result)
            except GLib.Error:
                return
            if file is not None and file.get_path():
                on_chosen(Path(file.get_path()))

        dialog.open(self, None, finished)

    # --- seleccion de archivos ----------------------------------------------------------
    def _on_choose_ref(self, *_):
        initial = self._ref_path.parent if self._ref_path else WORK_BASE
        patterns = REF_AUDIO_PATTERNS + [p.upper() for p in REF_AUDIO_PATTERNS]
        self._open_dialog(
            "Elegir audio de referencia", patterns,
            "Audio de referencia (WAV, MP3, OPUS, FLAC… o RVQ)", initial, self._set_reference,
        )

    def _set_reference(self, path: Path):
        self._ref_path = path
        self.ref_row.set_subtitle(str(path))
        self.ref_row.set_tooltip_text(str(path))
        self._sync_voice_selection()

        # Si existe un .txt hermano (ref.wav -> ref.txt), carga la transcripcion.
        sibling = path.with_suffix(".txt")
        if path.suffix.lower() != ".rvq" and sibling.is_file():
            try:
                content = sibling.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                content = ""
            if content:
                self.ref_text_row.set_text(content)
                self.append_log(f"[GUI] Transcripción cargada desde {sibling}")
                self._toast(f"Transcripción cargada desde {sibling.name}")
        # La ruta de referencia no siempre cambia el texto: guardar tambien aqui.
        self._on_config_changed()

    def _on_choose_ref_text(self, *_):
        initial = self._ref_path.parent if self._ref_path else WORK_BASE

        def chosen(path: Path):
            try:
                content = path.read_text(encoding="utf-8", errors="replace").strip()
            except OSError as exc:
                self.show_error(f"No se pudo leer {path.name}: {exc}")
                return
            self.ref_text_row.set_text(content)

        self._open_dialog(
            "Elegir transcripción de referencia", ["*.txt", "*.TXT"],
            "Texto plano (TXT)", initial, chosen,
        )

    def _sync_output_row_mode(self):
        auto = bool(self.auto_output_row.get_active())
        self.output_row.set_title("Carpeta o archivo base" if auto else "Archivo de salida")
        self.output_row.set_tooltip_text(
            "Con nombres automáticos se añade el modo de voz, la fecha y la hora al nombre base; "
            "si el archivo existe se añade un número para no sobrescribirlo."
            if auto else
            "Archivo exacto de salida; si ya existe se añade un número para no sobrescribirlo."
        )

    def _on_auto_output_changed(self, *_args):
        self._sync_output_row_mode()
        self._on_config_changed()

    def _resolve_output_path(self) -> Path:
        output_raw = self.output_row.get_text().strip()
        if not output_raw:
            raise ValueError("Indica la carpeta o el archivo de salida.")
        path = resolve_project_path(output_raw)
        if self.auto_output_row.get_active():
            if path.is_dir() or output_raw.endswith(("/", "\\")):
                out_dir = path
                prefix = "neonatox-tts"
            else:
                out_dir = path.parent
                prefix = sanitize_output_base(path.stem)
                if prefix.casefold() in {"neonatox-tts", "omnivoice-tts"}:
                    prefix = "neonatox-tts"
            if out_dir.exists() and not out_dir.is_dir():
                raise ValueError(f"La carpeta de salida no es un directorio: {out_dir}")
            if not out_dir.is_dir():
                raise ValueError(f"La carpeta de salida no existe: {out_dir}")
            mode = combo_value(self.mode_row, MODES)
            mode_slug = MODE_SLUGS.get(mode, "voz")
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            candidate = out_dir / f"{prefix}_{mode_slug}_{stamp}.wav"
            return next_available_path(candidate)

        if path.exists() and path.is_dir():
            raise ValueError(f"La salida es un directorio: {path}")
        if not path.parent.is_dir():
            raise ValueError(f"La carpeta de salida no existe: {path.parent}")
        if path.suffix == "":
            path = path.with_suffix(".wav")
        return next_available_path(path)

    def _on_choose_output(self, *_):
        raw = self.output_row.get_text().strip() or str(DEFAULT_OUTPUT)
        current = resolve_project_path(raw)
        auto = bool(self.auto_output_row.get_active())
        dialog = Gtk.FileDialog()
        dialog.set_title("Elegir carpeta o nombre base" if auto else "Guardar audio como")
        dialog.set_modal(True)
        if current.is_dir():
            folder = current
            initial_name = f"neonatox-tts_{MODE_SLUGS.get(combo_value(self.mode_row, MODES), 'voz')}.wav"
        else:
            folder = current.parent if current.parent.is_dir() else WORK_BASE
            initial_name = current.name or "neonatox-tts.wav"
        dialog.set_initial_name(initial_name)
        dialog.set_initial_folder(Gio.File.new_for_path(str(folder)))
        store, default = self._file_filters(["*.wav", "*.WAV"], "Audio WAV")
        dialog.set_filters(store)
        dialog.set_default_filter(default)
        self._dialog = dialog

        def finished(dlg, result):
            try:
                file = dlg.save_finish(result)
            except GLib.Error:
                return
            if file is None or not file.get_path():
                return
            path = Path(file.get_path())
            if path.suffix == "":
                path = path.with_suffix(".wav")
            self.output_row.set_text(str(path))

        dialog.save(self, None, finished)

    def _on_choose_model(self, which: str):
        row = self.model_row if which == "model" else self.codec_row
        current = resolve_project_path(row.get_text() or "")
        initial = current.parent if current.parent.is_dir() else (
            MODELS_DIR if MODELS_DIR.is_dir() else WORK_BASE
        )
        title = "Elegir modelo LLM (GGUF)" if which == "model" else "Elegir códec / tokenizer (GGUF)"

        def chosen(path: Path):
            row.set_text(str(path))

        self._open_dialog(title, ["*.gguf", "*.GGUF"], "Modelos GGUF (*.gguf)", initial, chosen)

    # ---------------------------------------------------------------------------------
    # Construccion del comando
    # ---------------------------------------------------------------------------------
    def build_command(self, defer_conversion: bool = False) -> tuple[list[str], str, Path]:
        start, end = self.prompt_buffer.get_bounds()
        text = self.prompt_buffer.get_text(start, end, False).strip()
        if not text:
            raise ValueError("Escribe el texto que quieres sintetizar.")

        if not TTS_BIN.is_file():
            raise ValueError(
                f"No se encontró el ejecutable omnivoice-tts en {TTS_BIN}. "
                "Compila e instala con Meson (`meson install -C build`) o define NEONATOX_TTS_BIN."
            )
        if not os.access(TTS_BIN, os.X_OK):
            raise ValueError(f"El archivo {TTS_BIN} no es ejecutable.")

        model = resolve_project_path(self.model_row.get_text())
        if not self.model_row.get_text().strip() or not model.is_file():
            raise ValueError(
                f"No se encontró el modelo LLM: {model}. "
                "Abre Avanzado > Modelos y pulsa «Descargar…» o elige otro archivo."
            )
        codec = resolve_project_path(self.codec_row.get_text())
        if not self.codec_row.get_text().strip() or not codec.is_file():
            raise ValueError(
                f"No se encontró el códec/tokenizer: {codec}. "
                "Abre Avanzado > Modelos y pulsa «Descargar…» o elige otro archivo."
            )

        output = self._resolve_output_path()

        cmd: list[str] = [
            str(TTS_BIN),
            "--model", str(model),
            "--codec", str(codec),
            "--format", combo_value(self.format_row, FORMATS),
        ]

        lang = self.lang_row.get_text().strip()
        if lang:
            cmd += ["--lang", lang]

        device = combo_value(self.device_row, DEVICES)
        if device:
            cmd += ["--device", device]

        threads = int(round(self.threads_row.get_value()))
        if threads > 0:
            cmd += ["--threads", str(threads)]

        mode = combo_value(self.mode_row, MODES)
        if mode == "design":
            instruct = self.instruct_row.get_text().strip()
            if not instruct:
                raise ValueError("Elige al menos un atributo de voz o escribe una instrucción.")
            cmd += ["--instruct", instruct]
        elif mode == "clone":
            if self._ref_path is None or not self._ref_path.is_file():
                raise ValueError("Selecciona un audio de referencia válido (WAV, MP3, OPUS, FLAC… o RVQ).")
            ref_text = self.ref_text_row.get_text().strip()
            if not ref_text:
                raise ValueError("Escribe o carga la transcripción del audio de referencia.")
            suffix = self._ref_path.suffix.lower()
            if suffix == ".rvq":
                cmd += ["--ref-rvq", str(self._ref_path)]
            elif suffix == ".wav":
                cmd += ["--ref-wav", str(self._ref_path)]
            elif suffix in REF_TRANSCODE_SUFFIXES:
                # La CLI solo lee WAV/RVQ: transcodificar al vuelo con ffmpeg.
                ffmpeg = shutil.which("ffmpeg")
                if not ffmpeg:
                    raise ValueError(
                        f"Para usar referencias {suffix} se necesita ffmpeg instalado y disponible en PATH."
                    )
                temp_dir = Path(GLib.get_user_runtime_dir() or tempfile.gettempdir())
                temp_dir.mkdir(parents=True, exist_ok=True)
                ref_wav = temp_dir / f"neonatox-tts-ref-{os.getpid()}.wav"
                pending = self._pending_ref_wav
                if (
                    pending is not None and pending == ref_wav and pending.is_file()
                    and self._pending_ref_wav_source == self._ref_path
                ):
                    self._pending_ref_wav = None
                    self._pending_ref_wav_source = None
                    self._temp_ref_wav = ref_wav
                    cmd += ["--ref-wav", str(ref_wav)]
                elif defer_conversion:
                    raise RefConversionNeeded(self._ref_path, ref_wav, ffmpeg)
                else:
                    try:
                        result = subprocess.run(
                            build_ffmpeg_convert_cmd(ffmpeg, self._ref_path, ref_wav),
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE,
                            text=True,
                        )
                    except OSError as exc:
                        raise ValueError(f"No se pudo ejecutar ffmpeg: {exc}") from exc
                    if result.returncode != 0 or not ref_wav.is_file():
                        try:
                            ref_wav.unlink(missing_ok=True)
                        except OSError:
                            pass
                        detail = (result.stderr or "").strip().splitlines()
                        message = "No se pudo convertir el audio de referencia con ffmpeg"
                        if detail:
                            message += f": {detail[-1]}"
                        raise ValueError(message)
                    self._temp_ref_wav = ref_wav
                    cmd += ["--ref-wav", str(ref_wav)]
            else:
                raise ValueError(
                    "La referencia debe ser un archivo de audio (WAV, MP3, OPUS, FLAC…) o un .rvq."
                )
            # La CLI espera --ref-text como ruta a un archivo de texto.
            temp_dir = Path(GLib.get_user_runtime_dir() or tempfile.gettempdir())
            temp_dir.mkdir(parents=True, exist_ok=True)
            ref_txt = temp_dir / f"neonatox-tts-ref-{os.getpid()}.txt"
            ref_txt.write_text(ref_text + "\n", encoding="utf-8")
            self._temp_ref_txt = ref_txt
            cmd += ["--ref-text", str(ref_txt)]

        seed = int(round(self.seed_row.get_value()))
        if seed != -1:
            cmd += ["--seed", str(seed)]

        steps = int(round(self.steps_row.get_value()))
        if steps != 32:
            cmd += ["--steps", str(steps)]

        duration = float(self.duration_row.get_value())
        if duration > 0:
            cmd += ["--duration", f"{duration:g}"]

        chunk_duration = float(self.chunk_duration_row.get_value())
        if abs(chunk_duration - 15.0) > 1e-6:
            cmd += ["--chunk-duration", f"{chunk_duration:g}"]

        chunk_threshold = float(self.chunk_threshold_row.get_value())
        if abs(chunk_threshold - 30.0) > 1e-6:
            cmd += ["--chunk-threshold", f"{chunk_threshold:g}"]

        if self.no_denoise_row.get_active():
            cmd.append("--no-denoise")
        if self.no_preprocess_row.get_active():
            cmd.append("--no-preprocess-prompt")
        if self.no_fa_row.get_active():
            cmd.append("--no-fa")
        if self.clamp_fp16_row.get_active():
            cmd.append("--clamp-fp16")

        cmd += ["-o", str(output)]
        return cmd, text, output

    # ---------------------------------------------------------------------------------
    # Generacion
    # ---------------------------------------------------------------------------------
    def on_generate(self, *_):
        if self._running or self._converting or self._downloading_models:
            return
        try:
            cmd, text, output = self.build_command(defer_conversion=True)
        except RefConversionNeeded as need:
            self._start_conversion(need)
            return
        except (ValueError, OSError) as exc:
            self._keep_log_once = False
            self._stop_pulse()
            self._close_progress_popup()
            self._cleanup_temp_files()
            self._update_controls()
            self.show_error(str(exc))
            return

        self._launch_generation(cmd, text, output)

    def _launch_generation(self, cmd: list[str], text: str, output: Path):
        self.stop_playback()
        if self._keep_log_once:
            self._keep_log_once = False
        else:
            self._clear_log()
        self._cancel_requested = False
        self._chunk_index = 1
        self._chunk_total = 1
        self.append_log("$ " + shlex.join(cmd))
        self.append_log(f"# Texto: {len(text)} caracteres · Salida: {output}")

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(output.parent if output.parent.is_dir() else Path.home()),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
            )
        except OSError as exc:
            self._stop_pulse()
            self._close_progress_popup()
            self._cleanup_temp_files()
            self._update_controls()
            self.show_error(f"No se pudo iniciar omnivoice-tts: {exc}")
            return

        # La validacion paso y el subproceso arranco: persistir los ajustes ya.
        self._cancel_pending_save()
        self._save_config()

        self._proc = proc
        self._running = True
        self._start_time = time.monotonic()
        self._show_progress_popup(
            "Generando audio", "Generando audio…", "Iniciando omnivoice-tts…"
        )
        self._start_pulse()
        self.set_status("Generando audio…")
        self._update_controls()

        threading.Thread(target=self._feed_stdin, args=(proc, text), daemon=True).start()
        threading.Thread(target=self._read_output, args=(proc, output), daemon=True).start()

    # --- conversion asincrona de la referencia (ffmpeg) ---------------------------------
    def _start_conversion(self, need: RefConversionNeeded):
        self.stop_playback()
        self._converting = True
        self._conversion_cancelled = False
        self._convert_proc = None
        self._pending_ref_wav = None
        self._pending_ref_wav_source = None
        self._conversion_source = need.path
        self._conversion_name = need.path.name
        self._conversion_dest = need.dest
        try:
            need.dest.unlink(missing_ok=True)
        except OSError:
            pass
        self._clear_log()
        cmd = build_ffmpeg_convert_cmd(need.ffmpeg, need.path, need.dest, with_progress=True)
        self.append_log("$ " + shlex.join(cmd))
        self._show_progress_popup(
            "Preparando clonación",
            "Convirtiendo audio de referencia…",
            f"{need.path.name} → WAV 24 kHz mono",
        )
        self._start_pulse()
        self.set_status("Convirtiendo audio de referencia…")
        self._update_controls()
        threading.Thread(
            target=self._run_conversion_thread, args=(need, need.dest), daemon=True
        ).start()

    def _run_conversion_thread(self, need: RefConversionNeeded, dest: Path):
        duration = 0.0
        ffprobe = shutil.which("ffprobe")
        if ffprobe:
            try:
                probe = subprocess.run(
                    [
                        ffprobe, "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(need.path),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=5,
                )
                if probe.returncode == 0 and (probe.stdout or "").strip():
                    duration = max(0.0, float(probe.stdout.strip().splitlines()[0]))
            except (OSError, ValueError, IndexError, subprocess.SubprocessError):
                duration = 0.0
        if self._conversion_cancelled:
            GLib.idle_add(self._on_conversion_finished, -1, "", dest)
            return
        cmd = build_ffmpeg_convert_cmd(need.ffmpeg, need.path, dest, with_progress=True)
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
            )
        except OSError as exc:
            GLib.idle_add(self._on_conversion_finished, -1, str(exc), dest)
            return
        self._convert_proc = proc
        if self._conversion_cancelled:
            try:
                proc.terminate()
            except OSError:
                pass
        err_lines: list[str] = []
        last_pct = -1
        progress_keys = (
            "frame=", "fps=", "bitrate=", "total_size=", "out_time=",
            "out_time_us=", "out_time_ms=", "dup_frames=", "drop_frames=",
            "speed=", "progress=",
        )
        try:
            while True:
                raw = proc.stdout.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                if line.startswith(("out_time_us=", "out_time_ms=")):
                    try:
                        us = int(line.split("=", 1)[1].strip())
                    except ValueError:
                        continue
                    if duration > 0 and us > 0:
                        frac = min(1.0, (us / 1_000_000.0) / duration)
                        pct = int(frac * 100)
                        if pct != last_pct:
                            last_pct = pct
                            GLib.idle_add(self._on_conversion_progress, frac)
                elif line.startswith(progress_keys):
                    continue
                else:
                    err_lines.append(line)
        except OSError:
            pass
        try:
            rc = proc.wait()
        except OSError:
            rc = -1
        self._convert_proc = None
        GLib.idle_add(self._on_conversion_finished, rc, "\n".join(err_lines), dest)

    def _on_conversion_progress(self, fraction: float):
        if not self._converting or self._conversion_cancelled:
            return False
        pct = int(round(min(1.0, max(0.0, fraction)) * 100))
        detail = f"{self._conversion_name} → WAV 24 kHz mono · {pct} %"
        self._set_progress_fraction(
            fraction,
            popup_phase="Convirtiendo audio de referencia…",
            popup_detail=detail,
        )
        return False

    def _on_conversion_finished(self, rc: int, stderr_text: str, dest: Path):
        self._converting = False
        self._convert_proc = None
        self.cancel_btn.set_sensitive(True)
        if self._popup_cancel_btn is not None:
            self._popup_cancel_btn.set_sensitive(True)
        if self._conversion_cancelled:
            self._conversion_cancelled = False
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass
            self.append_log("[GUI] Conversión cancelada por el usuario.")
            self._stop_pulse()
            self._close_progress_popup()
            self.set_status("Conversión cancelada.")
            self._update_controls()
            return False
        if rc != 0 or not dest.is_file():
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass
            self._stop_pulse()
            self._close_progress_popup()
            self._update_controls()
            lines = [ln for ln in (stderr_text or "").splitlines() if ln.strip()]
            message = "No se pudo convertir el audio de referencia con ffmpeg"
            if lines:
                message += f": {lines[-1]}"
            self.show_error(message)
            return False
        self._pending_ref_wav = dest
        self._pending_ref_wav_source = self._conversion_source
        self._keep_log_once = True
        self.on_generate()
        return False

    @staticmethod
    def _prepare_line(raw: bytes) -> str | None:
        line = raw.decode("utf-8", errors="replace")
        line = ANSI_RE.sub("", line).strip()
        if not line:
            return None
        # Las barras de progreso tipo tqdm generan cientos de lineas: solo
        # conservamos la linea final (100 %).
        if "Loading weights:" in line and "100%" not in line:
            return None
        if "it/s]" in line and "100%" not in line:
            return None
        return line

    def _feed_stdin(self, proc: subprocess.Popen, text: str):
        try:
            proc.stdin.write(text.encode("utf-8"))
            if not text.endswith("\n"):
                proc.stdin.write(b"\n")
            proc.stdin.close()
        except (BrokenPipeError, ValueError, OSError):
            pass

    def _read_output(self, proc: subprocess.Popen, output: Path):
        fd = proc.stdout.fileno()
        buffer = b""
        while True:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buffer += chunk
            while True:
                idx_n = buffer.find(b"\n")
                idx_r = buffer.find(b"\r")
                candidates = [idx for idx in (idx_n, idx_r) if idx != -1]
                if not candidates:
                    break
                cut = min(candidates)
                raw = buffer[:cut]
                if buffer[cut:cut + 2] == b"\r\n":
                    buffer = buffer[cut + 2:]
                else:
                    buffer = buffer[cut + 1:]
                self._dispatch_line(raw)
        if buffer:
            self._dispatch_line(buffer)
        rc = proc.wait()
        GLib.idle_add(self._on_finished, rc, output)

    def _dispatch_line(self, raw: bytes):
        line = self._prepare_line(raw)
        if not line:
            return
        match = STEP_RE.match(line)
        if match:
            GLib.idle_add(self._on_step_progress, int(match.group(1)), int(match.group(2)))
        GLib.idle_add(self._update_progress_from_line, line)
        GLib.idle_add(self.append_log, line)

    def on_cancel(self, *_):
        if self._downloading_models:
            self._model_download_cancel = True
            ctx = self._model_download_ctx
            if ctx is not None:
                response = ctx.get("response")
                if response is not None:
                    try:
                        response.close()
                    except Exception:
                        pass
            self.cancel_btn.set_sensitive(False)
            if self._popup_cancel_btn is not None:
                self._popup_cancel_btn.set_sensitive(False)
            self.set_status("Cancelando descarga de modelos…")
            self._popup_set_phase("Cancelando…", "Deteniendo la descarga…")
            return
        if self._saving_voice:
            self._voice_cancel = True
            proc = self._voice_proc
            if proc is not None:
                try:
                    proc.terminate()
                except OSError:
                    pass
            self.cancel_btn.set_sensitive(False)
            if self._popup_cancel_btn is not None:
                self._popup_cancel_btn.set_sensitive(False)
            self.set_status("Cancelando guardado de voz…")
            self._popup_set_phase("Cancelando…", "Deteniendo la codificación…")
            return
        if self._converting:
            self._conversion_cancelled = True
            proc = self._convert_proc
            if proc is not None:
                try:
                    proc.terminate()
                except OSError:
                    pass
            self.cancel_btn.set_sensitive(False)
            if self._popup_cancel_btn is not None:
                self._popup_cancel_btn.set_sensitive(False)
            self.set_status("Cancelando conversión…")
            self._popup_set_phase("Cancelando…", "Deteniendo ffmpeg…")
            return
        if not self._running or self._proc is None:
            return
        self._cancel_requested = True
        self.cancel_btn.set_sensitive(False)
        if self._popup_cancel_btn is not None:
            self._popup_cancel_btn.set_sensitive(False)
        self.set_status("Cancelando…")
        self._popup_set_phase("Cancelando…", "Deteniendo la síntesis…")
        try:
            self._proc.terminate()
        except OSError:
            pass

    def _cleanup_temp_files(self):
        paths = set()
        for attr in ("_temp_ref_txt", "_temp_ref_wav", "_pending_ref_wav"):
            path = getattr(self, attr)
            if path is not None:
                paths.add(path)
                setattr(self, attr, None)
        self._pending_ref_wav_source = None
        for path in paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def _on_finished(self, rc: int, output: Path):
        self._running = False
        self._proc = None
        self._cleanup_temp_files()
        elapsed = time.monotonic() - self._start_time
        self._stop_pulse()
        self._close_progress_popup()
        self.cancel_btn.set_sensitive(True)

        if rc == 0 and output.is_file():
            duration = wav_duration(output)
            size_kb = output.stat().st_size / 1024.0
            details = f"{fmt_num(size_kb, 0)} KB"
            if duration is not None:
                details = f"{fmt_num(duration)} s de audio · {details}"
            self.append_log(f"[GUI] Listo en {fmt_num(elapsed)} s → {output} ({details})")
            self._last_output = output
            self.set_status(f"Listo: {output.name} · {details} · {fmt_num(elapsed)} s de proceso")
            self._update_controls()
            self._toast(f"Audio generado: {output.name}")
            if self.autoplay_row.get_active() and output.is_file():
                self.play_output(output)
            return

        self._update_controls()
        if self._cancel_requested and rc != 0:
            self.append_log("[GUI] Generación cancelada por el usuario.")
            self.set_status("Generación cancelada.")
            return

        self.append_log(f"[GUI] omnivoice-tts terminó con código {rc}.")
        self.set_status(f"La síntesis ha fallado (código {rc}). Revisa el registro.", error=True)
        self._toast("La síntesis ha fallado. Revisa el registro.", 5)

    # --- barra de progreso y popup --------------------------------------------------------
    def _ensure_progress_popup(self):
        if self._progress_dialog is not None:
            return
        dialog = Adw.Dialog()
        dialog.set_title(APP_NAME)
        dialog.set_content_width(440)
        dialog.set_can_close(False)
        if hasattr(dialog, "set_follows_content_size"):
            dialog.set_follows_content_size(True)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(24)
        box.set_margin_bottom(24)
        box.set_margin_start(24)
        box.set_margin_end(24)

        title = Gtk.Label(xalign=0.0)
        title.add_css_class("title-4")
        phase = Gtk.Label(xalign=0.0)
        phase.set_wrap(True)
        phase.set_hexpand(True)
        detail = Gtk.Label(xalign=0.0)
        detail.set_wrap(True)
        detail.add_css_class("dim-label")
        detail.add_css_class("caption")
        bar = Gtk.ProgressBar()
        bar.set_valign(Gtk.Align.CENTER)
        cancel_btn = Gtk.Button(label="Cancelar")
        cancel_btn.set_halign(Gtk.Align.END)
        cancel_btn.connect("clicked", self.on_cancel)

        box.append(title)
        box.append(phase)
        box.append(bar)
        box.append(detail)
        box.append(cancel_btn)
        dialog.set_child(box)

        self._progress_dialog = dialog
        self._popup_title = title
        self._popup_phase = phase
        self._popup_detail = detail
        self._popup_bar = bar
        self._popup_cancel_btn = cancel_btn

    def _show_progress_popup(self, title: str, phase: str, detail: str = ""):
        self._ensure_progress_popup()
        self._popup_title.set_text(title)
        self._popup_phase.set_text(phase)
        self._popup_detail.set_text(detail)
        self._popup_cancel_btn.set_sensitive(True)
        if not self._progress_popup_presented:
            self._progress_popup_presented = True
            self._progress_dialog.present(self)

    def _close_progress_popup(self):
        dialog = self._progress_dialog
        if dialog is None:
            return
        self._progress_dialog = None
        self._progress_popup_presented = False
        self._popup_title = None
        self._popup_phase = None
        self._popup_detail = None
        self._popup_bar = None
        self._popup_cancel_btn = None
        try:
            # Adw.Dialog.close() respeta can-close=False y no cerraría el popup.
            dialog.set_can_close(True)
            dialog.close()
        except Exception:
            try:
                dialog.force_close()
            except Exception:
                pass

    def _popup_set_phase(self, phase: str, detail: str | None = None):
        if self._progress_dialog is None:
            return
        self._popup_phase.set_text(phase)
        if detail is not None:
            self._popup_detail.set_text(detail)

    def _set_phase(self, phase: str, detail: str = "", title: str | None = None, indeterminate: bool = False):
        self.set_status(phase)
        if self._progress_dialog is None:
            return
        if title is not None:
            self._popup_title.set_text(title)
        self._popup_phase.set_text(phase)
        self._popup_detail.set_text(detail)
        if indeterminate:
            self._pulse_mode = "pulse"
            self._popup_pulse_mode = "pulse"
            self.progress.set_show_text(False)
            self.progress.set_fraction(0.0)
            self._popup_bar.set_show_text(False)
            self._popup_bar.set_fraction(0.0)

    def _set_progress_fraction(self, fraction: float, popup_phase: str | None = None, popup_detail: str | None = None):
        fraction = min(1.0, max(0.0, fraction))
        pct = int(round(fraction * 100))
        self._pulse_mode = "fraction"
        self.progress.set_visible(True)
        self.progress.set_show_text(True)
        self.progress.set_text(f"{pct} %")
        self.progress.set_fraction(fraction)
        if self._popup_bar is not None:
            self._popup_pulse_mode = "fraction"
            self._popup_bar.set_show_text(True)
            self._popup_bar.set_text(f"{pct} %")
            self._popup_bar.set_fraction(fraction)
        if popup_phase is not None:
            self._popup_set_phase(popup_phase, popup_detail)

    def _start_pulse(self):
        self._stop_pulse()
        self._pulse_mode = "pulse"
        self._popup_pulse_mode = "pulse"
        self.progress.set_show_text(False)
        self.progress.set_fraction(0.0)
        self.progress.set_visible(True)
        self.progress.pulse()
        if self._popup_bar is not None:
            self._popup_bar.set_show_text(False)
            self._popup_bar.set_fraction(0.0)
            self._popup_bar.set_visible(True)
            self._popup_bar.pulse()
        self._pulse_id = GLib.timeout_add(120, self._pulse)

    def _pulse(self):
        if self._pulse_mode == "pulse":
            self.progress.pulse()
        if self._popup_bar is not None and self._popup_pulse_mode == "pulse":
            self._popup_bar.pulse()
        return True

    def _stop_pulse(self):
        if self._pulse_id:
            GLib.source_remove(self._pulse_id)
            self._pulse_id = 0
        self.progress.set_visible(False)
        self.progress.set_show_text(False)
        self.progress.set_fraction(0.0)
        if self._popup_bar is not None:
            self._popup_bar.set_show_text(False)
            self._popup_bar.set_fraction(0.0)

    def _on_step_progress(self, step: int, total: int):
        if not self._running or total <= 0:
            return False
        frac = min(1.0, max(0.0, step / float(total)))
        overall = ((self._chunk_index - 1) + frac) / max(1, self._chunk_total)
        overall = min(1.0, max(0.0, overall))
        mode = combo_value(self.mode_row, MODES)
        chunk_note = (
            f" · fragmento {self._chunk_index}/{self._chunk_total}"
            if self._chunk_total > 1 else ""
        )
        if step >= total:
            phase = "Decodificando audio…"
            detail = "Decodificando tokens en audio" + chunk_note
        else:
            phase = {"clone": "Clonando voz…", "design": "Diseñando voz…"}.get(
                mode, "Generando audio…"
            )
            detail = f"Paso {step}/{total}{chunk_note}"
            phase = phase + chunk_note
        self.set_status(phase)
        self._set_progress_fraction(overall, popup_phase=phase, popup_detail=detail)
        return False

    def _update_progress_from_line(self, line: str):
        if not self._running or self._progress_dialog is None:
            return False
        mode = combo_value(self.mode_row, MODES)
        if "[TTS-Long] Chunk " in line or "[TTS-Stream] Chunk " in line:
            match = re.search(r"Chunk (\d+)/(\d+)", line)
            if match:
                self._chunk_index = max(1, int(match.group(1)))
                self._chunk_total = max(1, int(match.group(2)))
            phase = {"clone": "Clonando voz…", "design": "Diseñando voz…"}.get(
                mode, "Generando audio…"
            )
            detail = f"Fragmento {self._chunk_index}/{self._chunk_total} · preparando síntesis"
            self._set_phase(phase, detail=detail, indeterminate=True)
        elif "[TTS] Reference:" in line:
            if "encoded to" in line:
                self._set_phase(
                    "Referencia codificada", detail="Preparando la clonación…", indeterminate=True
                )
            else:
                self._set_phase(
                    "Codificando referencia…",
                    detail="Codificando el audio de referencia",
                    indeterminate=True,
                )
        elif "[CLI] Reference" in line:
            self._set_phase(
                "Preparando clonación…", detail="Cargando la referencia", indeterminate=True
            )
        elif "[Prompt] Built" in line:
            self._set_phase(
                "Preparando prompt…", detail="Construyendo la entrada del modelo", indeterminate=True
            )
        elif any(
            tag in line for tag in (
                "[BPE] Loaded", "[LM-Load] Loaded", "[DAC] Loaded", "[DAC-Enc] Loaded",
                "[WeightCtx] Loaded", "[Sem-Enc] Loaded", "[HuBERT",
            )
        ):
            self._set_phase("Cargando modelos…", detail=line[:110], indeterminate=True)
        elif "[CLI] Seed:" in line:
            self._set_phase(
                "Cargando modelos…", detail="Resolviendo semilla y preparando modelos", indeterminate=True
            )
        elif "[WAV] Wrote" in line or "TTS: wrote" in line or "[WAV-Stream]" in line:
            self._set_phase(
                "Guardando audio…", detail="Escribiendo el archivo WAV", indeterminate=True
            )
        return False

    # --- reproduccion ---------------------------------------------------------------------
    def _is_playing(self) -> bool:
        return self._media is not None

    def play_output(self, path: Path):
        self.stop_playback()
        try:
            media = Gtk.MediaFile.new_for_filename(str(path))
            media.set_loop(False)
            media.connect("notify::playing", self._on_media_playing)
            media.connect("notify::ended", self._on_media_ended)
        except Exception as exc:
            self._toast(f"No se pudo reproducir el audio: {exc}", 5)
            return
        self._media = media
        media.play()
        self._update_controls()

    def stop_playback(self):
        media = self._media
        self._media = None
        if media is not None:
            try:
                media.set_playing(False)
            except Exception:
                pass
        self._update_controls()

    def _on_media_playing(self, media, _pspec):
        if media is not self._media:
            return
        if not media.get_playing():
            # Fin natural, error o parada del backend.
            self._media = None
        self._update_controls()

    def _on_media_ended(self, media, _pspec):
        if media is self._media:
            self._media = None
        self._update_controls()

    def on_play(self, *_):
        if self._is_playing():
            self.stop_playback()
            return
        if self._last_output is not None and self._last_output.is_file():
            self.play_output(self._last_output)
        else:
            self._toast("Todavía no hay ningún audio generado.")

    # ---------------------------------------------------------------------------------
    # Estado de controles y cierre
    # ---------------------------------------------------------------------------------
    def _update_controls(self):
        running = self._running
        busy = running or self._converting or self._saving_voice or self._downloading_models
        can_play = (not busy) and (self._last_output is not None) and self._last_output.is_file()

        self.generate_btn.set_sensitive(not busy)
        self.cancel_btn.set_visible(busy)
        if not busy:
            self.cancel_btn.set_sensitive(True)
        if hasattr(self, "save_voice_btn"):
            self.save_voice_btn.set_sensitive(not busy)
        if hasattr(self, "download_models_btn"):
            self.download_models_btn.set_sensitive(not busy)
        if hasattr(self, "voices_row"):
            self.voices_row.set_sensitive(bool(self._voices) and not busy)

        self.play_btn.set_sensitive(can_play or self._is_playing())
        if self._is_playing():
            self.play_icon.set_from_icon_name("media-playback-stop-symbolic")
            self.play_btn.set_tooltip_text("Detener la reproducción (Ctrl+P)")
        else:
            self.play_icon.set_from_icon_name("audio-volume-high-symbolic")
            self.play_btn.set_tooltip_text("Reproducir la última salida (Ctrl+P)")

    def _on_close_request(self, *_):
        self._cancel_pending_save()
        self._save_config()
        self.stop_playback()
        proc = self._proc
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass
        if self._converting:
            self._conversion_cancelled = True
            convert_proc = self._convert_proc
            if convert_proc is not None:
                try:
                    convert_proc.terminate()
                except OSError:
                    pass
        if self._downloading_models:
            self._model_download_cancel = True
            ctx = self._model_download_ctx
            if ctx is not None:
                response = ctx.get("response")
                if response is not None:
                    try:
                        response.close()
                    except Exception:
                        pass
                part = ctx.get("current_part")
                if part is not None:
                    try:
                        Path(part).unlink(missing_ok=True)
                    except OSError:
                        pass
        if self._saving_voice:
            self._voice_cancel = True
            voice_proc = self._voice_proc
            if voice_proc is not None:
                try:
                    voice_proc.terminate()
                except OSError:
                    pass
            ctx = self._voice_save_ctx
            if ctx and ctx.get("target"):
                target = Path(ctx["target"])
                for extra in (
                    target.with_name(target.name + ".tmp"),
                    Path(GLib.get_user_runtime_dir() or tempfile.gettempdir()) / f"neonatox-tts-voice-{os.getpid()}.wav",
                    Path(GLib.get_user_runtime_dir() or tempfile.gettempdir()) / f"neonatox-tts-voice-{os.getpid()}.rvq",
                ):
                    try:
                        extra.unlink(missing_ok=True)
                    except OSError:
                        pass
        self._stop_pulse()
        self._close_progress_popup()
        self._cleanup_temp_files()
        return False

    # ---------------------------------------------------------------------------------
    # Acerca de
    # ---------------------------------------------------------------------------------
    def on_about(self, *_):
        about = Adw.AboutDialog()
        about.set_application_name(APP_NAME)
        about.set_application_icon(APP_ICON)
        about.set_developer_name("Carlos Sánchez")
        about.set_developers(["Carlos Sánchez"])
        about.set_copyright("© 2026 Carlos Sánchez")
        about.set_version(APP_VERSION)
        about.set_comments(
            "Interfaz gráfica para el motor local de texto a voz omnivoice.cpp: "
            "voz automática, diseño de voz y clonación de voz con GGML.\n\n"
            "Interfaz bajo GNU GPL v3 o posterior. omnivoice.cpp (MIT), "
            "OmniVoice (Apache 2.0) y Higgs Audio v2 Tokenizer (Apache 2.0) "
            "conservan sus licencias originales; véase THIRD_PARTY_NOTICES.md."
        )
        about.set_website("https://github.com/ServeurpersoCom/omnivoice.cpp")
        about.add_link(
            "omnivoice.cpp (MIT)",
            "https://github.com/ServeurpersoCom/omnivoice.cpp",
        )
        about.add_link(
            "Modelo OmniVoice (Apache 2.0)",
            "https://github.com/k2-fsa/OmniVoice",
        )
        about.add_link(
            "Higgs Audio v2 Tokenizer (Apache 2.0)",
            "https://huggingface.co/bosonai/higgs-audio-v2-tokenizer",
        )
        about.add_acknowledgement_section(
            "Componentes y modelos de terceros",
            [
                "omnivoice.cpp — MIT (ServeurpersoCom)",
                "OmniVoice — Apache 2.0 (Xiaomi / k2-fsa)",
                "Higgs Audio v2 Tokenizer — Apache 2.0 (Boson AI)",
            ],
        )
        about.set_license_type(Gtk.License.GPL_3_0)
        self._about_dialog = about
        about.present(self)


class NeonatoxApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.window: NeonatoxWindow | None = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        provider = Gtk.CssProvider()
        try:
            provider.load_from_string(CSS.decode("utf-8"))
        except AttributeError:  # GTK < 4.12
            provider.load_from_data(CSS)
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def do_activate(self):
        if self.window is None:
            self.window = NeonatoxWindow(self)
        self.window.present()
        self.window.prompt_view.grab_focus()


def main() -> int:
    Adw.init()
    app = NeonatoxApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
