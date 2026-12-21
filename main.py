import sys
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from powernap import server, settings
from powernap.engine import Engine
from powernap.ui import Window

import ctypes
_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "PowerNap-single-instance")
if ctypes.windll.kernel32.GetLastError() == 183:  # already running: do not start a second engine
    sys.exit(0)
app = QApplication(sys.argv)
app.setQuitOnLastWindowClosed(False)
cfg = settings.load()


class Bridge(QObject):  # engine thread -> UI thread
    msg = Signal(str)


bridge = Bridge()
engine = Engine(cfg, lambda line: None, bridge.msg.emit)  # log lines are read from the log file by the UI
engine.start()
win = Window(engine, server.start(cfg, engine))
bridge.msg.connect(lambda t: win.tray.showMessage('PowerNap', t))
win.show()
sys.exit(app.exec())
