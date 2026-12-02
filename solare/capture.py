"""黑色沙漠視窗查找與截圖（移植自 BDO-Fishing-Bot/core/window_utils.py）

只讀取畫面，不送任何按鍵、不碰遊戲記憶體。
從螢幕拷貝遊戲所在區域（視窗或無邊框視窗模式；全螢幕獨占不行），只在遊戲於前景時截圖。
"""
import ctypes

import os

import numpy as np
import win32con
import win32gui
import win32process
import win32ui

PROCESS_NAME = "blackdesert64.exe"
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
ALLOW_FG = set()   # 在前景時照常偵測的本程式視窗（overlay 懸浮面板、畫布；開啟 overlay 時登記）

# 4K + 縮放時不設 DPI aware 會截到縮放後的錯誤尺寸；模組載入時設一次即可
ctypes.windll.user32.SetProcessDPIAware()


def _exe_name(hwnd):
    """視窗所屬程式的執行檔名（小寫）；權限不足（例如遊戲以系統管理員執行）回傳空字串。"""
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(len(buf))
        if not k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return ""
        return os.path.basename(buf.value).lower()
    finally:
        k32.CloseHandle(h)


def find_bdo_window():
    """找出黑色沙漠遊戲視窗 hwnd；找不到回傳 None。
    用執行檔名判斷，不用標題（瀏覽器分頁標題也可能含「黑色沙漠」）。"""
    found = []

    def _collect(hwnd, _):
        if (win32gui.IsWindowVisible(hwnd)
                and win32gui.GetWindowText(hwnd)
                and _exe_name(hwnd) == PROCESS_NAME):
            found.append(hwnd)

    win32gui.EnumWindows(_collect, 0)
    return found[0] if found else None


def is_window_alive(hwnd):
    return bool(hwnd) and win32gui.IsWindow(hwnd)


def is_usable(hwnd):
    """遊戲在前景且未最小化才截圖：螢幕拷貝只截得到可見畫面，
    不在前景時也正好不做事（省資源）。
    例外：前景是 overlay 的懸浮面板或畫布（使用者在改隊友職業、名字，含下拉選單）也繼續偵測——
    它們設了不出現在截圖裡，拷貝到的仍是遊戲畫面。主視窗在前景時暫停（它可能蓋住遊戲、被當成遊戲畫面讀）。"""
    if not is_window_alive(hwnd) or win32gui.IsIconic(hwnd):
        return False
    fg = win32gui.GetForegroundWindow()
    if fg == hwnd:
        return True
    if not fg or win32process.GetWindowThreadProcessId(fg)[1] != os.getpid():
        return False
    root = ctypes.windll.user32.GetAncestor(fg, 3)      # GA_ROOTOWNER：下拉選單算它所屬的懸浮面板
    return fg in ALLOW_FG or root in ALLOW_FG


def client_size(hwnd):
    _, _, w, h = win32gui.GetClientRect(hwnd)
    return w, h


def client_rect_screen(hwnd):
    """遊戲畫面在螢幕上的位置 (x, y, w, h)，實體像素。overlay 用來貼齊隊伍欄。"""
    x, y = win32gui.ClientToScreen(hwnd, (0, 0))
    return (x, y, *client_size(hwnd))


def screenshot(hwnd, region=None):
    """從螢幕拷貝遊戲 client area（或其中一塊），回傳 BGR numpy 陣列。

    region = (x1, y1, x2, y2) 比例座標（0~1，相對 client area），None = 整個畫面。
    只拷貝需要的區塊，比整張截圖省很多。
    註：PrintWindow 在一般權限下對遊戲回傳全黑，所以改用螢幕拷貝；
    呼叫前應先確認 is_usable()，否則會截到蓋在上面的其他視窗。
    """
    cw, ch = client_size(hwnd)
    ox, oy = win32gui.ClientToScreen(hwnd, (0, 0))
    if region:
        x1, y1, x2, y2 = region
        rx, ry = int(cw * x1), int(ch * y1)
        w, h = max(1, int(cw * x2) - rx), max(1, int(ch * y2) - ry)
    else:
        rx, ry, w, h = 0, 0, cw, ch
    sdc = win32gui.GetDC(0)
    mfc_dc = win32ui.CreateDCFromHandle(sdc)
    mem_dc = mfc_dc.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    try:
        bmp.CreateCompatibleBitmap(mfc_dc, w, h)
        mem_dc.SelectObject(bmp)
        mem_dc.BitBlt((0, 0), (w, h), mfc_dc, (ox + rx, oy + ry), win32con.SRCCOPY)
        img = np.frombuffer(bmp.GetBitmapBits(True), dtype="uint8").reshape((h, w, 4))
        return np.ascontiguousarray(img[..., :3])
    finally:
        mem_dc.DeleteDC()
        mfc_dc.DeleteDC()
        win32gui.DeleteObject(bmp.GetHandle())
        win32gui.ReleaseDC(0, sdc)
