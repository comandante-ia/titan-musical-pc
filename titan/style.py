GOLD = "#D9B038"
BG = "#0a0a0a"
PANEL = "#1e1e24"
DIALOG = "#2a2a31"
MUTED = "#9a9a9a"

QSS = f"""
* {{ font-family: 'Segoe UI', 'Montserrat', 'Roboto', sans-serif; }}
QMainWindow, QDialog {{ background: {BG}; }}
QDialog {{ background: {DIALOG}; }}
QWidget {{ color: #f2f2f2; font-size: 14px; }}
QLabel {{ background: transparent; }}
#header {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #2b2108, stop:1 {BG}); }}
#title {{ color: {GOLD}; font-size: 28px; font-weight: 800; letter-spacing: 1px; }}
#badge {{ background: {GOLD}; color: #1a1400; font-weight: 800; font-size: 12px; border-radius: 9px; padding: 2px 9px; }}
#sub {{ color: {MUTED}; font-size: 14px; font-weight: 600; }}
#status {{ color: {GOLD}; font-weight: 600; font-size: 14px; }}
#info {{ color: {MUTED}; font-weight: 600; }}
QLineEdit {{ background: #121214; border: 1px solid #2a2a2e; border-radius: 22px; padding: 10px 18px; font-size: 15px; selection-background-color: {GOLD}; selection-color: #000; }}
QLineEdit:focus {{ border: 1px solid {GOLD}; }}
QPushButton {{ background: #26262c; border: none; border-radius: 16px; padding: 8px 18px; font-weight: 700; }}
QPushButton:hover {{ background: #33333b; }}
QPushButton:disabled {{ color: #666; }}
QPushButton#gold {{ background: {GOLD}; color: #1a1400; }}
QPushButton#gold:hover {{ background: #ebc24a; }}
QPushButton#chip {{ border-radius: 16px; padding: 7px 18px; }}
QPushButton#chip:checked {{ background: #3a3015; color: {GOLD}; }}
QPushButton#outline {{ background: transparent; border: 1px solid {GOLD}; color: {GOLD}; }}
QPushButton#outline:hover {{ background: #2b2208; }}
QPushButton#icon {{ background: transparent; font-size: 20px; padding: 6px 10px; border-radius: 18px; color: {GOLD}; }}
QPushButton#icon:hover {{ background: #26262c; }}
QPushButton#icon:checked {{ background: #3a3015; }}
QPushButton#play {{ background: {GOLD}; color: #1a1400; font-size: 20px; border-radius: 22px; min-width: 44px; max-width: 44px; min-height: 44px; max-height: 44px; padding: 0; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #3a3a42; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: #3a3a42; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {GOLD}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {GOLD}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QProgressBar {{ background: #26262c; border: none; border-radius: 5px; height: 10px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {GOLD}; border-radius: 5px; }}
QComboBox {{ background: #121214; border: 1px solid #3a3a42; border-radius: 12px; padding: 8px 12px; }}
QComboBox QAbstractItemView {{ background: #1e1e24; selection-background-color: #3a3015; }}
QMenu {{ background: #1e1e24; border: 1px solid #3a3a42; padding: 6px; border-radius: 10px; }}
QMenu::item {{ padding: 9px 26px 9px 18px; border-radius: 8px; }}
QMenu::item:selected {{ background: #3a3015; color: {GOLD}; }}
QMenu::separator {{ height: 1px; background: #3a3a42; margin: 6px 8px; }}
QPlainTextEdit {{ background: #121214; border: 1px solid #3a3a42; border-radius: 10px; font-family: Consolas, monospace; font-size: 12px; }}
QMessageBox {{ background: {DIALOG}; }}
QToolTip {{ background: #1e1e24; color: #fff; border: 1px solid {GOLD}; padding: 4px; }}
#player {{ background: #16161a; border: 1px solid #5a4a14; border-radius: 18px; }}
#nav {{ background: #121214; }}
QToolButton#navbtn {{ background: transparent; border: none; color: {MUTED}; font-weight: 700; padding: 8px 26px; border-radius: 18px; font-size: 14px; }}
QToolButton#navbtn:checked {{ background: #3a3015; color: {GOLD}; }}
QToolButton#navbtn:hover {{ color: #fff; }}
"""
