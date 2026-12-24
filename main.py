import sys
import os
from PyQt5.QtWidgets import QApplication, QMessageBox
from PyQt5.QtCore import QMetaType, QTimer
from PyQt5.QtGui import QTextCursor

from config import check_config
from updater import check_for_update, get_release_page_url
from core.paths import ensure_data_dir
from core.helpers import cleanup, init_local_storage
from core.app_icon import apply_native_icon, apply_qt_icon, set_process_app_id
import core.globals as g
from core.globals import reload_globals_from_config


if __name__ == "__main__":
    try:
        ensure_data_dir()
        set_process_app_id()

        app = QApplication(sys.argv)

        try:
            apply_qt_icon(app)
        except Exception as e:
            print(f"[WARNING] Файл иконки не найден: {e}")

        try:
            check_config()
        except Exception as config_error:
            QMessageBox.critical(
                None,
                "Ошибка конфигурации",
                f"Не удалось запустить HelperTool.\n\n{config_error}"
            )
            sys.exit(1)

        try:
            if not QMetaType.isRegistered(QMetaType.type('QTextCursor')):
                QMetaType.registerType(QTextCursor)
        except Exception:
            pass

        init_local_storage()

        g.gui_ready = True

        has_update, new_version, _ = check_for_update()
        if has_update:
            print(f"[SYSTEM] Доступна новая версия: {new_version}")
            print(f"[SYSTEM] Скачайте: {get_release_page_url()}")

        reload_globals_from_config()
        from ui.main_window import MainWindow
        window = MainWindow()
        g.main_window = window
        apply_qt_icon(app, window)
        window.show()
        apply_native_icon(window)
        QTimer.singleShot(0, lambda: apply_native_icon(window))
        QTimer.singleShot(400, lambda: apply_native_icon(window))
        window.start_session()

        exit_code = app.exec_()
        if g.main_window and hasattr(g.main_window, 'log_monitor'):
            g.main_window.log_monitor.stop()

        sys.exit(exit_code)

    except Exception as e:
        print(f"[ERROR] GUI crashed: {e}")
        import traceback
        traceback.print_exc()
        cleanup()
