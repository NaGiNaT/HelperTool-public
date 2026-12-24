import os
import sys

from PyQt5.QtGui import QIcon

from core.paths import resource_path

APP_ID = "NaGiNaT.HelperTool"
WM_SETICON = 0x0080
ICON_SMALL = 0
ICON_BIG = 1
GCLP_HICON = -14
GCLP_HICONSM = -34
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
VT_LPWSTR = 31


def icon_path() -> str:
    return resource_path(os.path.join("path", "icon.ico"))


def set_process_app_id():
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def apply_qt_icon(app=None, window=None):
    path = icon_path()
    if not os.path.exists(path):
        return
    icon = QIcon(path)
    if app is not None:
        app.setWindowIcon(icon)
    if window is not None:
        window.setWindowIcon(icon)
        if not window.windowTitle():
            window.setWindowTitle("HelperTool")


def apply_native_icon(window):
    if sys.platform != "win32" or window is None:
        return
    path = icon_path()
    if not os.path.exists(path):
        return
    try:
        import ctypes

        hwnd = int(window.winId())
        user32 = ctypes.windll.user32
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p
        ]
        user32.SendMessageW.restype = ctypes.c_void_p

        h_small = user32.LoadImageW(None, path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        h_big = user32.LoadImageW(None, path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
        window._native_icons = (h_small, h_big)

        set_class_icon = getattr(user32, "SetClassLongPtrW", None) or user32.SetClassLongW
        set_class_icon.restype = ctypes.c_void_p

        if h_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
            set_class_icon(hwnd, GCLP_HICONSM, h_small)
        if h_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
            set_class_icon(hwnd, GCLP_HICON, h_big)

        _apply_taskbar_properties(hwnd, window)
    except Exception:
        pass


def _relaunch_icon_resource() -> str:
    if getattr(sys, "frozen", False):
        return f"{sys.executable},0"
    return f"{icon_path()},0"


def _relaunch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    script = os.path.abspath(sys.argv[0])
    return f'"{sys.executable}" "{script}"'


def _apply_taskbar_properties(hwnd, window):
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", wintypes.BYTE * 8),
        ]

    class PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

    class PROPVARIANT(ctypes.Structure):
        _fields_ = [
            ("vt", wintypes.USHORT),
            ("wReserved1", wintypes.USHORT),
            ("wReserved2", wintypes.USHORT),
            ("wReserved3", wintypes.USHORT),
            ("pwszVal", ctypes.c_wchar_p),
            ("padding", ctypes.c_void_p),
        ]

    def guid(text):
        value = GUID()
        ctypes.oledll.ole32.CLSIDFromString(text, ctypes.byref(value))
        return value

    def propkey(pid):
        key = PROPERTYKEY()
        key.fmtid = guid("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}")
        key.pid = pid
        return key

    def set_string(store, pid, text):
        value = PROPVARIANT()
        value.vt = VT_LPWSTR
        value.pwszVal = text
        store.SetValue(ctypes.byref(propkey(pid)), ctypes.byref(value))

    ctypes.windll.ole32.CoInitialize(None)
    iid = guid("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
    store = ctypes.c_void_p()
    hr = ctypes.windll.shell32.SHGetPropertyStoreForWindow(
        wintypes.HWND(hwnd),
        ctypes.byref(iid),
        ctypes.byref(store),
    )
    if hr != 0 or not store:
        return

    vtbl = ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0]
    vtbl = ctypes.cast(vtbl, ctypes.POINTER(ctypes.c_void_p))

    class IPropertyStoreVtbl(ctypes.Structure):
        _fields_ = [
            ("QueryInterface", ctypes.c_void_p),
            ("AddRef", ctypes.c_void_p),
            ("Release", ctypes.c_void_p),
            ("GetCount", ctypes.c_void_p),
            ("GetAt", ctypes.c_void_p),
            ("GetValue", ctypes.c_void_p),
            ("SetValue", ctypes.c_void_p),
            ("Commit", ctypes.c_void_p),
        ]

    methods = ctypes.cast(vtbl, ctypes.POINTER(IPropertyStoreVtbl)).contents

    SetValue = ctypes.WINFUNCTYPE(
        ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT)
    )(methods.SetValue)
    Commit = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p)(methods.Commit)
    Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(methods.Release)

    class Store:
        def SetValue(self, key, value):
            hr_set = SetValue(store, key, value)
            if hr_set != 0:
                raise OSError(hr_set)

    wrapper = Store()
    # Keep string buffers alive until Commit.
    window._taskbar_props = (
        APP_ID,
        _relaunch_command(),
        _relaunch_icon_resource(),
        "HelperTool",
    )
    set_string(wrapper, 5, window._taskbar_props[0])
    set_string(wrapper, 2, window._taskbar_props[1])
    set_string(wrapper, 3, window._taskbar_props[2])
    set_string(wrapper, 4, window._taskbar_props[3])
    Commit(store)
    Release(store)
