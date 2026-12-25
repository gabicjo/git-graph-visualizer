"""Design system dark do aplicativo (tokens + QSS).

Extraído das imagens de referência em ``inspo/`` e ajustado: fundo
quase-preto, cards de cantos quadrados com borda sutil, fonte
JetBrains Nerd Mono em toda a interface e roxo ``#7D39EB`` como cor
de destaque da interface.
"""

from __future__ import annotations

from .config import AppConfig
from .models import ChangeKind

# ----------------------------------------------------------------------
# Tokens
# ----------------------------------------------------------------------
BG = "#0F0F11"
CARD = "#19191D"
CARD_HOVER = "#212126"
SELECTED = "#232329"
BORDER = "#26262C"
TEXT = "#EDEDEF"
TEXT_MUTED = "#9B9BA4"
TEXT_FAINT = "#6E6E78"
# Texto sobre o fundo translúcido do acento (cor pura é escura demais).
ACCENT_TEXT = "#C2A3F5"


def _mix(color: str, other: str, ratio: float) -> str:
    """Mistura ``color`` com ``other`` na proporção ``ratio`` (0..1)."""
    r1, g1, b1 = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    r2, g2, b2 = (int(other[i : i + 2], 16) for i in (1, 3, 5))
    r = round(r1 + (r2 - r1) * ratio)
    g = round(g1 + (g2 - g1) * ratio)
    b = round(b1 + (b2 - b1) * ratio)
    return f"#{r:02X}{g:02X}{b:02X}"


def accent_hover_color(accent: str) -> str:
    """Cor de hover do acento, derivada dele."""
    return _mix(accent, "#FFFFFF", 0.15)


def accent_text_color(accent: str) -> str:
    """Cor legível de texto sobre o acento translúcido."""
    return _mix(accent, "#FFFFFF", 0.52)


def readable_text_color(background: str) -> str:
    """Texto legível (preto/branco) sobre um fundo ``#RRGGBB`` qualquer."""
    red, green, blue = (int(background[i : i + 2], 16) for i in (1, 3, 5))
    luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
    return "#141414" if luminance > 140 else "#FFFFFF"

MONO_FONT = "JetBrainsMono Nerd Font Mono"
FONT_FAMILY = (
    '"JetBrainsMono Nerd Font Mono", "JetBrainsMono Nerd Font",'
    ' "JetBrainsMono NF", monospace'
)

# Cor de texto por tipo de mudança (badges do card de arquivos).
KIND_TEXT_COLORS: dict[ChangeKind, str] = {
    ChangeKind.ADDED: "#5BD39A",
    ChangeKind.MODIFIED: "#6EA8FF",
    ChangeKind.DELETED: "#F07171",
    ChangeKind.RENAMED: "#E8A44A",
    ChangeKind.COPIED: "#A987E8",
    ChangeKind.UNTRACKED: "#9B9BA4",
    ChangeKind.UNKNOWN: "#E5C04B",
}


def _rgba(hex_color: str, alpha: float) -> str:
    """Converte ``#RRGGBB`` para ``rgba(r, g, b, alpha)`` do QSS."""
    red = int(hex_color[1:3], 16)
    green = int(hex_color[3:5], 16)
    blue = int(hex_color[5:7], 16)
    return f"rgba({red}, {green}, {blue}, {alpha:.2f})"


def _badge_rules() -> str:
    """Regras QSS dos badges de status, uma por ChangeKind."""
    lines = []
    for kind, color in KIND_TEXT_COLORS.items():
        # Adicionados/removidos têm presença maior (combinam com o fundo da linha).
        alpha = 0.28 if kind in (ChangeKind.ADDED, ChangeKind.DELETED) else 0.16
        lines.append(
            f'QLabel#StatusBadge[statusKind="{kind.value}"] {{'
            f" background-color: {_rgba(color, alpha)};"
            f" color: {color}; }}"
        )
    return "\n".join(lines)


def _row_rules() -> str:
    """Fundo das linhas de adicionados (verde) e removidos (vermelho)."""
    return (
        f'QWidget#ChangeRow[changeKind="A"] {{ background-color: {_rgba(KIND_TEXT_COLORS[ChangeKind.ADDED], 0.20)}; }}\n'
        f'QWidget#ChangeRow[changeKind="D"] {{ background-color: {_rgba(KIND_TEXT_COLORS[ChangeKind.DELETED], 0.20)}; }}'
    )


def stylesheet(config: AppConfig | None = None) -> str:
    """Retorna a folha de estilo completa do aplicativo."""
    cfg = config or AppConfig()
    accent = cfg.app_primary
    accent_hover = accent_hover_color(accent)
    accent_text = accent_text_color(accent)
    return f"""
* {{
    font-family: {FONT_FAMILY};
    font-size: 13px;
    color: {TEXT};
}}

QMainWindow, QWidget#Central {{
    background-color: {BG};
}}

QDialog#SettingsDialog {{
    background-color: {BG};
    color: {TEXT};
}}

QScrollArea#ContentScroll, QScrollArea#ContentScroll > QWidget > QWidget {{
    background: transparent;
    border: none;
}}

QDialog#SettingsDialog QLabel {{
    background-color: transparent;
    color: {TEXT};
}}

QDialog#SettingsDialog QLabel#BranchPopupTitle {{
    color: {TEXT_MUTED};
}}

QDialog#SettingsDialog QPushButton {{
    background-color: {SELECTED};
    border: 1px solid {BORDER};
    color: {TEXT};
}}

QDialog#SettingsDialog QPushButton:hover {{
    background-color: {CARD_HOVER};
}}

QDialog#SettingsDialog QPushButton:pressed {{
    background-color: {BORDER};
}}

QDialog#SettingsDialog QPushButton#PrimaryButton {{
    background-color: {accent};
    border: 1px solid {accent};
    color: #FFFFFF;
}}

QDialog#SettingsDialog QPushButton#PrimaryButton:hover {{
    background-color: {accent_hover};
}}

QFrame#Card {{
    background-color: {CARD};
    border: 1px solid {BORDER};
    border-radius: 0px;
}}

QLabel#RepoName {{
    font-size: 20px;
    font-weight: 600;
}}

QPushButton#BranchPill {{
    background-color: {SELECTED};
    color: {TEXT};
    border: none;
    border-radius: 0px;
    padding: 3px 10px;
    font-weight: 600;
    font-size: 12px;
}}

QPushButton#BranchPill:hover {{
    background-color: {CARD_HOVER};
}}

QWidget#BranchPopup {{
    background-color: {CARD};
    border: 1px solid {BORDER};
}}

QPushButton#BranchRowName {{
    background: transparent;
    border: none;
    padding: 4px 8px;
    text-align: left;
    font-weight: 600;
}}

QPushButton#BranchRowName:hover {{ background-color: {SELECTED}; }}

QPushButton#BranchRowName:disabled {{
    color: {accent_text};
    background-color: transparent;
}}

QLabel#BranchPopupTitle {{
    color: {TEXT_MUTED};
    font-size: 11px;
    font-weight: 700;
}}

QLabel#BranchPopupHint {{
    color: {TEXT_FAINT};
    font-size: 11px;
}}

QLabel#SectionTitle {{
    font-size: 14px;
    font-weight: 600;
}}

QLabel#CountChip {{
    background-color: {SELECTED};
    color: {TEXT_MUTED};
    border-radius: 0px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 600;
}}

QLabel#Muted {{ color: {TEXT_MUTED}; }}
QLabel#Faint {{ color: {TEXT_FAINT}; }}

QLabel#EmptyTitle {{
    font-size: 16px;
    font-weight: 600;
}}

QPushButton {{
    background-color: {SELECTED};
    border: 1px solid {BORDER};
    border-radius: 0px;
    padding: 7px 14px;
    font-weight: 600;
}}

QPushButton:hover {{ background-color: {CARD_HOVER}; }}
QPushButton:pressed {{ background-color: {BORDER}; }}
QPushButton:disabled {{
    color: {TEXT_FAINT};
    background-color: transparent;
}}

QPushButton:focus {{ border: 1px solid {accent}; }}

QPushButton#PrimaryButton:focus {{
    border: 1px solid {accent_text};
    outline: 1px solid {accent_text};
}}

QPushButton#BranchPill:focus {{ border: 1px solid {accent}; }}

QProgressBar#LoadingBar {{
    background-color: transparent;
    border: none;
    outline: none;
}}

QProgressBar#LoadingBar::chunk {{ background-color: {accent}; }}

QPushButton#BranchRowName:focus {{
    background-color: {SELECTED};
    border: 1px solid {accent};
}}

QDialog#SettingsDialog QPushButton:focus {{ border: 1px solid {accent}; }}

QDialog#SettingsDialog QPushButton#PrimaryButton:focus {{
    border: 1px solid {accent_text};
    outline: 1px solid {accent_text};
}}

QPushButton#PrimaryButton {{
    background-color: {accent};
    border: 1px solid {accent};
    color: #FFFFFF;
}}

QPushButton#PrimaryButton:hover {{ background-color: {accent_hover}; }}

QListWidget#StatusList, QListWidget#CommitFilesList, QTableWidget#CommitsTable {{
    background-color: transparent;
    border: none;
    outline: none;
}}

QListWidget#StatusList:focus, QListWidget#CommitFilesList:focus,
QTableWidget#CommitsTable:focus {{
    border: 1px solid {accent};
    outline: none;
}}

QWidget#ChangeRow[current="true"] {{
    outline: 1px solid {accent};
    outline-offset: -1px;
}}

QListWidget#StatusList::item, QListWidget#CommitFilesList::item {{
    border-radius: 0px;
    padding: 2px 6px;
}}

QListWidget#StatusList::item:selected,
QListWidget#CommitFilesList::item:selected {{
    background-color: {SELECTED};
}}

QFrame#CommitDetail {{
    border-top: 1px solid {BORDER};
    background-color: transparent;
}}

QLabel#DetailSubject {{
    font-weight: 700;
    font-size: 13px;
}}

QLabel#DetailMeta {{
    color: {TEXT_FAINT};
    font-size: 11px;
}}

QLabel#CommitGroupHeader {{
    color: {TEXT_MUTED};
    font-weight: 700;
    font-size: 11px;
}}

QLabel#TotalAdded {{
    color: {KIND_TEXT_COLORS[ChangeKind.ADDED]};
    font-weight: 700;
}}

QLabel#TotalRemoved {{
    color: {KIND_TEXT_COLORS[ChangeKind.DELETED]};
    font-weight: 700;
}}

QFrame#DiffPanel {{
    background-color: {BG};
    border: 1px solid {BORDER};
}}

QPlainTextEdit#DiffView {{
    background-color: transparent;
    border: none;
    padding: 4px;
    selection-background-color: {accent};
    selection-color: #FFFFFF;
}}

QFrame#CommitComposer {{
    border-top: 1px solid {BORDER};
    background-color: transparent;
}}

QLineEdit {{
    background-color: {SELECTED};
    border: 1px solid {BORDER};
    border-radius: 0px;
    padding: 7px 10px;
    selection-background-color: {accent};
    selection-color: #FFFFFF;
}}

QLineEdit:focus {{ border: 1px solid {accent}; }}

QComboBox, QDateEdit {{
    background-color: {SELECTED};
    border: 1px solid {BORDER};
    border-radius: 0px;
    padding: 5px 8px;
}}

QComboBox:focus, QDateEdit:focus {{ border: 1px solid {accent}; }}

QComboBox:disabled, QDateEdit:disabled {{
    color: {TEXT_FAINT};
    background-color: transparent;
}}

QComboBox::drop-down, QDateEdit::drop-down {{
    border: none;
    width: 18px;
}}

QComboBox QAbstractItemView {{
    background-color: {CARD};
    border: 1px solid {BORDER};
    selection-background-color: {SELECTED};
    selection-color: {TEXT};
    outline: none;
}}

QCheckBox {{ color: {TEXT_MUTED}; }}

QFrame#CommitFilterPanel {{ background-color: transparent; border: none; }}

QLabel#StatusBadge {{
    border-radius: 0px;
    padding: 2px 0px;
    font-weight: 700;
    font-size: 11px;
}}

QLabel#SyncBadge {{
    border-radius: 0px;
    padding: 3px 8px;
    font-weight: 700;
    font-size: 11px;
    background-color: {SELECTED};
    color: {TEXT_MUTED};
}}

QLabel#SyncBadge[syncState="synced"] {{
    background-color: {_rgba(KIND_TEXT_COLORS[ChangeKind.ADDED], 0.16)};
    color: {KIND_TEXT_COLORS[ChangeKind.ADDED]};
}}

QLabel#SyncBadge[syncState="ahead"] {{
    background-color: {_rgba(KIND_TEXT_COLORS[ChangeKind.MODIFIED], 0.16)};
    color: {KIND_TEXT_COLORS[ChangeKind.MODIFIED]};
}}

QLabel#SyncBadge[syncState="behind"] {{
    background-color: {_rgba(KIND_TEXT_COLORS[ChangeKind.RENAMED], 0.16)};
    color: {KIND_TEXT_COLORS[ChangeKind.RENAMED]};
}}

QLabel#SyncBadge[syncState="diverged"] {{
    background-color: {_rgba(KIND_TEXT_COLORS[ChangeKind.COPIED], 0.16)};
    color: {KIND_TEXT_COLORS[ChangeKind.COPIED]};
}}

{_badge_rules()}

{_row_rules()}

QTableWidget#CommitsTable::item {{
    border: none;
    padding: 4px 8px;
}}

QTableWidget#CommitsTable::item:selected {{ background-color: {SELECTED}; }}

QHeaderView {{
    background-color: transparent;
    border: none;
}}

QHeaderView::section {{
    background-color: transparent;
    border: none;
    border-bottom: 1px solid {BORDER};
    color: {TEXT_FAINT};
    font-size: 11px;
    font-weight: 600;
    padding: 6px 8px;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {BORDER};
    border-radius: 0px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{ background: {TEXT_FAINT}; }}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
"""
