import ctypes
import os
import sys
from ctypes import wintypes

from PIL import Image, ImageGrab

from src.config import OCR_CAPTURE_SIZE
from src.logger import get_logger


logger = get_logger(__name__)

TARGET_EXE_NAMES = ("ShirenTheWanderer6.exe", "ShirenTheWanderer.exe")
TARGET_SIZE = OCR_CAPTURE_SIZE
_cached_hwnd = None
# 直前の直接取得でゲームの窓そのものを撮れたか。撮れず画面から切り取った時は、重なった窓も写る
print_window_working = False


class DirectCaptureError(RuntimeError):
    pass


if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    user32.EnumWindows.argtypes = [EnumWindowsProc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetClientRect.restype = wintypes.BOOL
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.ClientToScreen.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.PrintWindow.restype = wintypes.BOOL
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]


def capture_shiren_window(target_size=TARGET_SIZE) -> Image.Image:
    """Steam版シレン6のウィンドウモードを直接キャプチャする。"""
    if sys.platform != "win32":
        raise DirectCaptureError("直接取得はWindows上でのみ利用できます")

    hwnd = _get_target_hwnd()
    if not hwnd:
        raise DirectCaptureError("Steam版シレン6の表示中ウィンドウが見つかりません")

    bbox = _client_bbox(hwnd)
    if not bbox:
        raise DirectCaptureError("ゲームウィンドウの取得範囲を特定できません")

    # ゲームの窓そのものを撮る。画面から切り取ると、上に重なった別の窓まで写る。
    global print_window_working
    image = _print_window(hwnd)
    print_window_working = image is not None
    if image is None:
        image = ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")
    if image.size != target_size:
        image = image.resize(target_size, Image.Resampling.LANCZOS)
    return image


PW_CLIENTONLY = 0x1
PW_RENDERFULLCONTENT = 0x2


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def _print_window(hwnd):
    """他の窓が重なっていても、ゲームの窓の中身を撮る。撮れなければ None。"""
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    width, height = rect.right - rect.left, rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None

    window_dc = user32.GetDC(hwnd)
    if not window_dc:
        return None
    memory_dc = gdi32.CreateCompatibleDC(window_dc)
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    try:
        if not memory_dc or not bitmap:
            return None
        previous = gdi32.SelectObject(memory_dc, bitmap)
        try:
            if not user32.PrintWindow(hwnd, memory_dc, PW_CLIENTONLY | PW_RENDERFULLCONTENT):
                return None
        finally:
            # GetDIBits と DeleteObject の前に、ビットマップを DC から外す
            gdi32.SelectObject(memory_dc, previous)
        header = _BitmapInfoHeader(ctypes.sizeof(_BitmapInfoHeader), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        buffer = ctypes.create_string_buffer(width * height * 4)
        if not gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer, ctypes.byref(header), 0):
            return None
        image = Image.frombuffer("RGB", (width, height), buffer, "raw", "BGRX", 0, 1)
        # 最小化中などは真っ黒になる。その時は今までの撮り方に任せる
        if not image.getbbox():
            return None
        return image.copy()
    except Exception:
        logger.debug("PrintWindow で撮れませんでした", exc_info=True)
        return None
    finally:
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if memory_dc:
            gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(hwnd, window_dc)


def get_shiren_window_bbox():
    """Steam版シレン6のクライアント領域をスクリーン座標で返す。"""
    if sys.platform != "win32":
        raise DirectCaptureError("直接取得はWindows上でのみ利用できます")

    hwnd = get_shiren_window_hwnd()
    bbox = _client_bbox(hwnd)
    if not bbox:
        raise DirectCaptureError("ゲームウィンドウの取得範囲を特定できません")
    return bbox


def get_shiren_window_hwnd():
    """Steam版シレン6の表示中ウィンドウハンドルを返す。"""
    if sys.platform != "win32":
        raise DirectCaptureError("直接取得はWindows上でのみ利用できます")

    hwnd = _get_target_hwnd()
    if not hwnd:
        raise DirectCaptureError("Steam版シレン6の表示中ウィンドウが見つかりません")

    return hwnd


def _get_target_hwnd():
    global _cached_hwnd

    if _is_valid_target_window(_cached_hwnd):
        return _cached_hwnd

    _cached_hwnd = _find_window_by_exe(TARGET_EXE_NAMES)
    return _cached_hwnd


def _is_valid_target_window(hwnd):
    if not hwnd:
        return False
    if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
        return False

    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process_path = _process_path(pid.value)
    if not process_path:
        return False

    return os.path.basename(process_path).lower() in {
        exe_name.lower() for exe_name in TARGET_EXE_NAMES
    }


def _find_window_by_exe(exe_names):
    matches = []
    expected = {exe_name.lower() for exe_name in exe_names}

    @EnumWindowsProc
    def enum_proc(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        process_path = _process_path(pid.value)
        if process_path and os.path.basename(process_path).lower() in expected:
            matches.append(hwnd)
            return False
        return True

    if not user32.EnumWindows(enum_proc, 0):
        error = ctypes.get_last_error()
        if error:
            logger.debug("EnumWindows error: %s", error)
    return matches[0] if matches else None


def _process_path(pid: int) -> str:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return ""
        return buffer.value
    finally:
        kernel32.CloseHandle(handle)


def _client_bbox(hwnd):
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None

    top_left = wintypes.POINT(0, 0)
    bottom_right = wintypes.POINT(width, height)
    if not user32.ClientToScreen(hwnd, ctypes.byref(top_left)):
        return None
    if not user32.ClientToScreen(hwnd, ctypes.byref(bottom_right)):
        return None

    return (top_left.x, top_left.y, bottom_right.x, bottom_right.y)
