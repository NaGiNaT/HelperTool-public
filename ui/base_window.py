import sys
from PyQt5.QtWidgets import QWidget, QSizePolicy, QApplication
from PyQt5.QtCore import Qt, QPoint, QRect, QEvent
from PyQt5.QtGui import QMouseEvent, QCursor


HTCLIENT = 1
HTCAPTION = 2
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17

_HIT_MAP = {
    'left': HTLEFT,
    'right': HTRIGHT,
    'top': HTTOP,
    'bottom': HTBOTTOM,
    'left_top': HTTOPLEFT,
    'right_top': HTTOPRIGHT,
    'left_bottom': HTBOTTOMLEFT,
    'right_bottom': HTBOTTOMRIGHT,
}

_CURSOR_MAP = {
    'left_top': Qt.SizeFDiagCursor,
    'right_bottom': Qt.SizeFDiagCursor,
    'right_top': Qt.SizeBDiagCursor,
    'left_bottom': Qt.SizeBDiagCursor,
    'left': Qt.SizeHorCursor,
    'right': Qt.SizeHorCursor,
    'top': Qt.SizeVerCursor,
    'bottom': Qt.SizeVerCursor,
}


class BaseWindow(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setWindowFlags(
            Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinimizeButtonHint | Qt.WindowMaximizeButtonHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_Hover, True)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(720, 560)

        self.dragging = False
        self.drag_position = QPoint()

        self.margin = 8
        self.resize_direction = None
        self.resize_start_pos = None
        self.resize_start_geometry = None
        self._edge_override_active = False

        self.is_maximized = False
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def _can_resize(self):
        return not self.isMaximized() and not self.is_maximized and not self.isFullScreen()

    def _clear_edge_cursor(self):
        if self._edge_override_active:
            QApplication.restoreOverrideCursor()
            self._edge_override_active = False

    def _set_edge_cursor(self, direction):
        cursor = _CURSOR_MAP.get(direction)
        if cursor is None:
            self._clear_edge_cursor()
            return
        if self._edge_override_active:
            QApplication.changeOverrideCursor(QCursor(cursor))
        else:
            QApplication.setOverrideCursor(QCursor(cursor))
            self._edge_override_active = True

    def _update_hover_cursor(self, local_pos):
        if not self._can_resize() or self.resize_direction or self.dragging:
            return
        direction = self._get_resize_direction(local_pos)
        if direction:
            self._set_edge_cursor(direction)
        else:
            self._clear_edge_cursor()

    def event(self, event):
        if event.type() == QEvent.HoverMove and not self.resize_direction and not self.dragging:
            self._update_hover_cursor(event.pos())
        elif event.type() in (QEvent.HoverLeave, QEvent.Leave):
            if not self.resize_direction:
                self._clear_edge_cursor()
        return super().event(event)

    def eventFilter(self, obj, event):
        if not isinstance(obj, QWidget) or obj.window() is not self:
            return super().eventFilter(obj, event)
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            local = self.mapFromGlobal(event.globalPos())
            if self._begin_resize(local, event.globalPos()):
                return True
        elif event.type() == QEvent.MouseMove and self.resize_direction:
            self._apply_resize(event.globalPos())
            return True
        elif event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and self.resize_direction:
            self._end_resize()
            return True
        elif event.type() == QEvent.MouseMove and not self.resize_direction and not self.dragging:
            self._update_hover_cursor(self.mapFromGlobal(event.globalPos()))
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)

        if self._begin_resize(event.pos(), event.globalPos()):
            event.accept()
            return

        if event.pos().y() <= 35 and self._get_resize_direction(event.pos()) is None:
            self._clear_edge_cursor()
            self.dragging = True
            self.drag_position = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if self.resize_direction and self.resize_start_pos is not None:
            self._apply_resize(event.globalPos())
            event.accept()
            return

        if event.buttons() == Qt.LeftButton and self.dragging:
            if self.isMaximized() or self.is_maximized:
                self._restore_from_maximized_drag(event.globalPos())
            self.move(event.globalPos() - self.drag_position)
            event.accept()
            return

        self._update_hover_cursor(event.pos())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton:
            if self.resize_direction:
                self._end_resize()
            dragged = self.dragging
            self.dragging = False
            self.resize_direction = None
            self.resize_start_pos = None
            self.resize_start_geometry = None
            self._clear_edge_cursor()
            if dragged:
                self._maximize_if_dragged_to_top(event.globalPos())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton and event.pos().y() <= 35:
            btn = getattr(self, 'maximize_btn', None)
            self.toggle_maximize(btn)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event):
        if not self.resize_direction:
            self._clear_edge_cursor()
        super().leaveEvent(event)

    def _apply_resize(self, global_pos):
        if self.resize_start_geometry is None or self.resize_start_pos is None:
            return

        delta = global_pos - self.resize_start_pos
        geo = QRect(self.resize_start_geometry)
        min_w = max(self.minimumWidth(), 400)
        min_h = max(self.minimumHeight(), 300)

        if 'left' in self.resize_direction:
            max_left = geo.right() - min_w + 1
            geo.setLeft(min(geo.left() + delta.x(), max_left))
        if 'right' in self.resize_direction:
            min_right = geo.left() + min_w - 1
            geo.setRight(max(geo.right() + delta.x(), min_right))
        if 'top' in self.resize_direction:
            max_top = geo.bottom() - min_h + 1
            geo.setTop(min(geo.top() + delta.y(), max_top))
        if 'bottom' in self.resize_direction:
            min_bottom = geo.top() + min_h - 1
            geo.setBottom(max(geo.bottom() + delta.y(), min_bottom))

        if geo != self.geometry():
            self.setGeometry(geo)

    def _get_resize_direction(self, pos):
        if not self._can_resize():
            return None
        m = self.margin
        w, h = self.width(), self.height()
        if w <= m * 2 or h <= m * 2:
            return None

        x, y = pos.x(), pos.y()
        left = 0 <= x <= m
        right = (w - m) <= x < w
        top = 0 <= y <= m
        bottom = (h - m) <= y < h

        if left and top:
            return 'left_top'
        if left and bottom:
            return 'left_bottom'
        if right and top:
            return 'right_top'
        if right and bottom:
            return 'right_bottom'
        if left:
            return 'left'
        if right:
            return 'right'
        if top:
            return 'top'
        if bottom:
            return 'bottom'
        return None

    def nativeEvent(self, eventType, message):
        if sys.platform != 'win32':
            return super().nativeEvent(eventType, message)

        et = bytes(eventType) if not isinstance(eventType, (bytes, bytearray)) else bytes(eventType)
        if et not in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
            return super().nativeEvent(eventType, message)

        try:
            import ctypes
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
        except Exception:
            return super().nativeEvent(eventType, message)

        if msg.message == 0x0024:  # WM_GETMINMAXINFO
            if self._apply_minmax_info(msg.lParam):
                return True, 0
            return super().nativeEvent(eventType, message)

        if msg.message != 0x0084:  # WM_NCHITTEST
            return super().nativeEvent(eventType, message)

        x = ctypes.c_short(msg.lParam & 0xFFFF).value
        y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
        local = self.mapFromGlobal(QPoint(x, y))
        if self._can_resize() and self._get_resize_direction(local):
            return True, HTCLIENT
        if self._is_caption_hit(local) and self._get_resize_direction(local) is None:
            return True, HTCAPTION
        return True, HTCLIENT

    def showEvent(self, event):
        super().showEvent(event)
        self._enable_taskbar_window_styles()

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            self.is_maximized = bool(self.windowState() & Qt.WindowMaximized)
            btn = getattr(self, 'maximize_btn', None)
            if btn is not None:
                btn.setText("❐" if self.is_maximized else "□")
        super().changeEvent(event)

    def toggle_maximize(self, maximize_btn=None):
        self._clear_edge_cursor()
        if self.is_maximized or self.isMaximized():
            self.showNormal()
            self.is_maximized = False
            if maximize_btn:
                maximize_btn.setText("□")
        else:
            self.showMaximized()
            self.is_maximized = True
            if maximize_btn:
                maximize_btn.setText("❐")

    def _begin_resize(self, local_pos, global_pos):
        if not self._can_resize():
            return False
        direction = self._get_resize_direction(local_pos)
        if not direction:
            return False
        self.dragging = False
        self.resize_direction = direction
        self.resize_start_pos = global_pos
        self.resize_start_geometry = QRect(self.geometry())
        self._set_edge_cursor(direction)
        self.grabMouse()
        return True

    def _end_resize(self):
        if self.resize_direction:
            self.releaseMouse()
        self.resize_direction = None
        self.resize_start_pos = None
        self.resize_start_geometry = None
        self._clear_edge_cursor()

    def _is_caption_hit(self, local_pos):
        if local_pos.y() > 35:
            return False
        widget = self.childAt(local_pos)
        while widget is not None and widget is not self:
            if isinstance(widget, QWidget) and (
                widget.inherits('QPushButton') or bool(widget.toolTip())
            ):
                return False
            widget = widget.parentWidget()
        return True

    def _maximize_if_dragged_to_top(self, global_pos):
        if self.is_maximized or self.isMaximized():
            return
        screen = QApplication.screenAt(global_pos) or QApplication.primaryScreen()
        if screen is None:
            return
        if global_pos.y() <= screen.geometry().top() + 2:
            self.toggle_maximize(getattr(self, 'maximize_btn', None))

    def _restore_from_maximized_drag(self, global_pos):
        normal = self.normalGeometry()
        self.showNormal()
        self.is_maximized = False
        btn = getattr(self, 'maximize_btn', None)
        if btn is not None:
            btn.setText("□")
        width = max(normal.width(), self.minimumWidth())
        offset_x = min(max(global_pos.x() - self.x(), 40), width - 40)
        self.drag_position = QPoint(offset_x, min(20, self.drag_position.y()))

    def _enable_taskbar_window_styles(self):
        if sys.platform != 'win32':
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            gwl_style = -16
            ws_minimizebox = 0x00020000
            ws_maximizebox = 0x00010000
            ws_sysmenu = 0x00080000
            user32 = ctypes.windll.user32
            style = user32.GetWindowLongW(hwnd, gwl_style)
            user32.SetWindowLongW(
                hwnd,
                gwl_style,
                style | ws_minimizebox | ws_maximizebox | ws_sysmenu,
            )
        except Exception:
            pass

    def _apply_minmax_info(self, lparam):
        try:
            import ctypes
            from ctypes import wintypes

            class MINMAXINFO(ctypes.Structure):
                _fields_ = [
                    ('ptReserved', wintypes.POINT),
                    ('ptMaxSize', wintypes.POINT),
                    ('ptMaxPosition', wintypes.POINT),
                    ('ptMinTrackSize', wintypes.POINT),
                    ('ptMaxTrackSize', wintypes.POINT),
                ]

            class MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ('cbSize', wintypes.DWORD),
                    ('rcMonitor', wintypes.RECT),
                    ('rcWork', wintypes.RECT),
                    ('dwFlags', wintypes.DWORD),
                ]

            hwnd = int(self.winId())
            monitor = ctypes.windll.user32.MonitorFromWindow(hwnd, 2)
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if not ctypes.windll.user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                return False
            mmi = MINMAXINFO.from_address(int(lparam))
            work = info.rcWork
            monitor_rect = info.rcMonitor
            mmi.ptMaxPosition.x = work.left - monitor_rect.left
            mmi.ptMaxPosition.y = work.top - monitor_rect.top
            mmi.ptMaxSize.x = work.right - work.left
            mmi.ptMaxSize.y = work.bottom - work.top
            mmi.ptMaxTrackSize.x = mmi.ptMaxSize.x
            mmi.ptMaxTrackSize.y = mmi.ptMaxSize.y
            mmi.ptMinTrackSize.x = max(self.minimumWidth(), 400)
            mmi.ptMinTrackSize.y = max(self.minimumHeight(), 300)
            return True
        except Exception:
            return False

    def closeEvent(self, event):
        self._clear_edge_cursor()
        super().closeEvent(event)
