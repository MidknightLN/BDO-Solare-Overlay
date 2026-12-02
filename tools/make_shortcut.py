"""建立桌面捷徑「索拉雷 Overlay」：雙擊就開主視窗（用 pythonw，不會出現 cmd 黑窗）。

用法（專案根目錄，只要做一次）：
  .venv\\Scripts\\python.exe -m tools.make_shortcut

- 程式圖示 solare/app.ico 不存在時先畫一個（橘色圓點＋白色 S）
- 捷徑指向這個資料夾的 .venv\\Scripts\\pythonw.exe app.py；搬動專案資料夾後重跑一次即可
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON = os.path.join(ROOT, "solare", "app.ico")
NAME = "索拉雷 Overlay.lnk"


def make_icon(path=ICON):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts"))
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
    app = QGuiApplication.instance() or QGuiApplication([])
    img = QImage(256, 256, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#e5a00d"))
    p.setPen(Qt.NoPen)
    p.drawEllipse(16, 16, 224, 224)
    p.setPen(QColor("white"))
    p.setFont(QFont("Arial", 120, QFont.Bold))
    p.drawText(img.rect(), Qt.AlignCenter, "S")
    p.end()
    if not img.save(path, "ICO"):
        raise SystemExit(f"圖示存檔失敗：{path}")
    del app
    return path


def desktop_dir():
    import win32com.client
    return win32com.client.Dispatch("WScript.Shell").SpecialFolders("Desktop")


def make_shortcut(folder=None):
    import win32com.client
    if not os.path.exists(ICON):
        make_icon()
    pythonw = os.path.join(ROOT, ".venv", "Scripts", "pythonw.exe")
    if not os.path.exists(pythonw):
        raise SystemExit(f"找不到 {pythonw}：請先建立 venv（README「1-1」）")
    path = os.path.join(folder or desktop_dir(), NAME)
    sc = win32com.client.Dispatch("WScript.Shell").CreateShortcut(path)
    sc.TargetPath = pythonw
    sc.Arguments = f'"{os.path.join(ROOT, "app.py")}"'
    sc.WorkingDirectory = ROOT
    sc.IconLocation = ICON
    sc.Description = "BDO Solare Overlay"
    sc.Save()
    return path


if __name__ == "__main__":
    print("已建立：", make_shortcut(sys.argv[1] if len(sys.argv) > 1 else None))
