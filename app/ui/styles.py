"""Clean modern dark stylesheet for LT-AIPortrait-Bridge."""

APP_STYLESHEET = """
QWidget {
    background-color: #181a20;
    color: #e6e9ef;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}

QMainWindow, QDialog {
    background-color: #181a20;
}

QGroupBox {
    border: 1px solid #2d323e;
    border-radius: 6px;
    margin-top: 10px;
    padding: 10px 8px 8px 8px;
    font-weight: 600;
    color: #b8c2d6;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: #93b4f5;
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #20242d;
    border: 1px solid #353b4a;
    border-radius: 5px;
    padding: 5px 7px;
    color: #e6e9ef;
    selection-background-color: #3b6fd4;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {
    border: 1px solid #5e8ef7;
}

QListWidget, QTableWidget {
    background-color: #1d2028;
    border: 1px solid #2d323e;
    border-radius: 5px;
    outline: 0;
}

QListWidget::item {
    padding: 6px 8px;
    border-bottom: 1px solid #232732;
}

QListWidget::item:selected {
    background-color: #2c4a82;
    color: #ffffff;
}

QListWidget::item:hover:!selected {
    background-color: #252a36;
}

QPushButton {
    background-color: #2a2f3c;
    border: 1px solid #3d4557;
    border-radius: 5px;
    padding: 6px 12px;
    color: #e6e9ef;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #353c4d;
    border-color: #5e8ef7;
}

QPushButton:pressed {
    background-color: #243659;
}

QPushButton:disabled {
    background-color: #20232b;
    color: #6b7280;
    border-color: #2d323e;
}

QPushButton#primaryButton {
    background-color: #3a6cd1;
    border-color: #5284e8;
    color: #ffffff;
    font-weight: 600;
    padding: 8px 16px;
}

QPushButton#primaryButton:hover {
    background-color: #497be0;
}

QPushButton#dangerButton {
    background-color: #7c2d2d;
    border-color: #a13a3a;
    color: #ffe8e8;
}

QPushButton#dangerButton:hover {
    background-color: #963636;
}

QTabWidget::pane {
    border: 1px solid #2d323e;
    border-radius: 5px;
    background-color: #1b1e25;
}

QTabBar::tab {
    background-color: #20242d;
    border: 1px solid #2d323e;
    border-bottom: none;
    padding: 7px 14px;
    margin-right: 2px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    color: #aab4c8;
}

QTabBar::tab:selected {
    background-color: #2b3344;
    color: #ffffff;
    font-weight: 600;
}

QLabel#mutedLabel {
    color: #94a0b8;
    font-size: 12px;
}

QLabel#badgeLabel {
    background-color: #242b38;
    border: 1px solid #364156;
    border-radius: 4px;
    padding: 3px 8px;
    color: #9ec0ff;
    font-size: 12px;
}

QStatusBar {
    background-color: #14161b;
    color: #9aa5ba;
    border-top: 1px solid #272b36;
}

QSplitter::handle {
    background-color: #252934;
    width: 3px;
}
"""
