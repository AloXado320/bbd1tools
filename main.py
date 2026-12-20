from __future__ import annotations

import sys
from Qt import QtCore, QtGui, QtWidgets
from src.ui.ui_main import MainWindow

def main() -> None:
    app = QtWidgets.QApplication(sys.argv)
    #apply_dark_theme(app)
    win = MainWindow()
    win.show()
    sys.exit(app.exec_() if hasattr(app, "exec_") else app.exec())


if __name__ == "__main__":
    main()
