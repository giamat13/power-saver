"""Thin shell: a window that shows the HTML UI, plus the tray icon."""
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow, QMenu, QSystemTrayIcon

COLORS = {"active": "#ffb454", "saver": "#6fd3a8", "sleep": "#8fb8ff",
          "hibernate": "#8fb8ff", "paused": "#b7a0e8"}


def dot(color):
    pm = QPixmap(32, 32); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color)); p.setPen(Qt.NoPen); p.drawEllipse(3, 3, 26, 26); p.end()
    return QIcon(pm)


class Window(QMainWindow):
    def __init__(self, engine, port):
        super().__init__()
        self.engine = engine
        self.setWindowTitle("PowerNap"); self.resize(1100, 760)
        view = QWebEngineView(); view.load(QUrl(f"http://127.0.0.1:{port}/")); self.setCentralWidget(view)
        self.tray = QSystemTrayIcon(dot(COLORS["active"]), self); self.tray.setToolTip("PowerNap")
        menu = QMenu()
        for txt, fn in [("פתח", self.showNormal), ("השהה לשעה", lambda: engine.pause(3600)),
                        ("יציאה", QApplication.quit)]:
            a = QAction(txt, menu); a.triggered.connect(fn); menu.addAction(a)
        self.tray.setContextMenu(menu); self.tray.show()
        self.tray.activated.connect(lambda r: self.showNormal() if r == QSystemTrayIcon.Trigger else None)
        t = QTimer(self); t.timeout.connect(self.update_icon); t.start(2000)

    def update_icon(self):
        s = self.engine.status
        if s:
            self.tray.setIcon(dot(COLORS[s["level"]]))

    def closeEvent(self, e):  # closing hides to tray; the engine keeps running
        e.ignore(); self.hide()
