"""Visual theme. One palette per mode, one stylesheet assembled from it.

The look is deliberately calm: deep neutral surfaces, one accent, thin borders and generous
spacing. Status colours are used only for classification/severity, never for decoration.
"""
from __future__ import annotations

PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#0e1116", "surface": "#161b22", "surface2": "#1b212a", "surface3": "#222a35",
        "border": "#2a3341", "text": "#e8edf4", "muted": "#98a4b6", "faint": "#697586",
        "accent": "#5b8cff", "accent_soft": "#1c2a4d", "on_accent": "#ffffff",
        "green": "#3ddc97", "green_soft": "#123028", "amber": "#f7c948", "amber_soft": "#33280f",
        "red": "#ff7b72", "red_soft": "#3a1b1f", "purple": "#b39dff", "purple_soft": "#291f45",
    },
    "light": {
        "bg": "#f3f5f9", "surface": "#ffffff", "surface2": "#f6f8fb", "surface3": "#eceff5",
        "border": "#dbe1ea", "text": "#162033", "muted": "#5c697d", "faint": "#8a95a6",
        "accent": "#2f66e0", "accent_soft": "#e6edff", "on_accent": "#ffffff",
        "green": "#0f9f6e", "green_soft": "#e2f7ef", "amber": "#b7791f", "amber_soft": "#fdf3d8",
        "red": "#c0392b", "red_soft": "#fdeaea", "purple": "#6d4aff", "purple_soft": "#efeaff",
    },
}

CLASS_COLORS = {
    "SAFE TO CLEAN": "green",
    "REVIEW REQUIRED": "amber",
    "PROTECTED": "red",
}


def colors(theme: str) -> dict[str, str]:
    return PALETTES.get(theme, PALETTES["dark"])


def stylesheet(theme: str) -> str:
    c = colors(theme)
    return f"""
    * {{
        font-family: "Segoe UI Variable Text", "Segoe UI", "Inter", "Helvetica Neue", sans-serif;
        font-size: 13px;
        color: {c['text']};
    }}
    QMainWindow, QWidget#Root, QDialog {{ background: {c['bg']}; }}
    QLabel {{ background: transparent; }}
    QLabel#PageTitle {{ font-size: 25px; font-weight: 700; }}
    QLabel#PageSub {{ color: {c['muted']}; font-size: 13px; }}
    QLabel#CardTitle {{ color: {c['muted']}; font-size: 12px; font-weight: 600; }}
    QLabel#CardValue {{ font-size: 26px; font-weight: 700; }}
    QLabel#CardCaption {{ color: {c['muted']}; font-size: 12px; }}
    QLabel#Muted {{ color: {c['muted']}; }}
    QLabel#Faint {{ color: {c['faint']}; font-size: 12px; }}
    QLabel#Section {{ font-size: 15px; font-weight: 700; }}
    QFrame[card="true"] {{
        background: {c['surface']};
        border: 1px solid {c['border']};
        border-radius: 14px;
    }}
    QFrame[card="true"] QLabel {{ background: transparent; }}
    QFrame[sep="true"] {{ background: {c['border']}; max-height: 1px; border: none; }}
    QWidget#Sidebar {{ background: {c['surface']}; border-right: 1px solid {c['border']}; }}
    QLabel#Brand {{ font-size: 20px; font-weight: 800; letter-spacing: 1px; }}
    QLabel#BrandSub {{ color: {c['muted']}; font-size: 11px; }}
    QToolButton#NavButton {{
        text-align: left; padding: 9px 12px; border-radius: 9px; border: 1px solid transparent;
        background: transparent; color: {c['muted']}; font-weight: 600;
    }}
    QToolButton#NavButton:hover {{ background: {c['surface2']}; color: {c['text']}; }}
    QToolButton#NavButton:checked {{
        background: {c['accent_soft']}; color: {c['text']}; border-color: {c['accent_soft']};
    }}
    QLabel#Pill {{
        border-radius: 9px; padding: 4px 10px; font-size: 11px; font-weight: 700;
        background: {c['green_soft']}; color: {c['green']};
    }}
    QLabel#PillWarn {{ border-radius: 9px; padding: 4px 10px; font-size: 11px; font-weight: 700;
        background: {c['amber_soft']}; color: {c['amber']}; }}
    QLabel#PillDanger {{ border-radius: 9px; padding: 4px 10px; font-size: 11px; font-weight: 700;
        background: {c['red_soft']}; color: {c['red']}; }}
    QLabel#Banner {{
        background: {c['surface2']}; border: 1px solid {c['border']}; border-radius: 10px;
        padding: 10px 12px; color: {c['text']};
    }}
    QLabel#BannerWarn {{
        background: {c['amber_soft']}; border: 1px solid {c['amber']}; border-radius: 10px;
        padding: 10px 12px; color: {c['text']};
    }}
    QLabel#BannerDanger {{
        background: {c['red_soft']}; border: 1px solid {c['red']}; border-radius: 10px;
        padding: 10px 12px; color: {c['text']};
    }}
    QPushButton {{
        background: {c['surface2']}; border: 1px solid {c['border']}; border-radius: 9px;
        padding: 8px 14px; font-weight: 600;
    }}
    QPushButton:hover {{ background: {c['surface3']}; border-color: {c['faint']}; }}
    QPushButton:pressed {{ background: {c['surface']}; }}
    QPushButton:disabled {{ color: {c['faint']}; background: {c['surface2']}; border-color: {c['border']}; }}
    QPushButton[primary="true"] {{
        background: {c['accent']}; color: {c['on_accent']}; border: 1px solid {c['accent']};
    }}
    QPushButton[primary="true"]:hover {{ background: {c['accent']}; border-color: {c['text']}; }}
    QPushButton[primary="true"]:disabled {{ background: {c['surface3']}; color: {c['faint']};
        border-color: {c['border']}; }}
    QPushButton[danger="true"] {{ color: {c['red']}; }}
    QPushButton[flat="true"] {{ background: transparent; border-color: transparent; color: {c['muted']}; }}
    QPushButton[flat="true"]:hover {{ color: {c['text']}; background: {c['surface2']}; }}
    QLineEdit, QComboBox, QSpinBox {{
        background: {c['surface2']}; border: 1px solid {c['border']}; border-radius: 8px;
        padding: 7px 10px; selection-background-color: {c['accent']};
    }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox QAbstractItemView {{
        background: {c['surface2']}; border: 1px solid {c['border']};
        selection-background-color: {c['accent_soft']};
    }}
    QTableWidget {{
        background: {c['surface']}; alternate-background-color: {c['surface2']};
        border: 1px solid {c['border']}; border-radius: 12px; gridline-color: transparent;
        selection-background-color: {c['accent_soft']}; selection-color: {c['text']};
    }}
    QTableWidget::item {{ padding: 7px 6px; border-bottom: 1px solid {c['surface2']}; }}
    QTableWidget::item:selected {{ background: {c['accent_soft']}; }}
    QHeaderView::section {{
        background: {c['surface2']}; color: {c['muted']}; border: none;
        padding: 8px 6px; font-weight: 700; font-size: 11px;
    }}
    QTableCornerButton::section {{ background: {c['surface2']}; border: none; }}
    QProgressBar {{
        border: 1px solid {c['border']}; border-radius: 6px; text-align: center;
        background: {c['surface2']}; color: {c['muted']}; min-height: 10px;
    }}
    QProgressBar::chunk {{ background: {c['accent']}; border-radius: 5px; }}
    QProgressBar[thin="true"] {{ border: none; background: {c['surface3']}; max-height: 7px;
        min-height: 7px; }}
    QProgressBar[thin="true"]::chunk {{ background: {c['accent']}; border-radius: 3px; }}
    QTabWidget::pane {{ border: 1px solid {c['border']}; border-radius: 12px; background: {c['surface']}; }}
    QTabBar::tab {{
        background: transparent; color: {c['muted']}; padding: 8px 16px; margin-right: 4px;
        border: 1px solid transparent; border-top-left-radius: 8px; border-top-right-radius: 8px;
        font-weight: 600;
    }}
    QTabBar::tab:selected {{ background: {c['surface']}; color: {c['text']};
        border-color: {c['border']}; border-bottom-color: {c['surface']}; }}
    QTextEdit, QPlainTextEdit {{
        background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px;
        padding: 10px; selection-background-color: {c['accent']};
    }}
    QListWidget {{
        background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; padding: 6px;
    }}
    QListWidget::item {{ padding: 6px; border-radius: 6px; }}
    QListWidget::item:selected {{ background: {c['accent_soft']}; }}
    QCheckBox {{ spacing: 8px; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px;
        border: 1px solid {c['faint']}; background: {c['surface2']}; }}
    QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {c['surface3']}; border-radius: 5px; min-height: 28px; }}
    QScrollBar::handle:vertical:hover {{ background: {c['faint']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {c['surface3']}; border-radius: 5px; min-width: 28px; }}
    QSplitter::handle {{ background: transparent; }}
    QStatusBar {{ background: {c['surface']}; border-top: 1px solid {c['border']}; color: {c['muted']}; }}
    QToolTip {{ background: {c['surface3']}; color: {c['text']}; border: 1px solid {c['border']};
        padding: 6px; border-radius: 6px; }}
    QMenu {{ background: {c['surface2']}; border: 1px solid {c['border']}; }}
    """
