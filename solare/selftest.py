"""自我檢查（打包成 exe 後確認所有元件都在）：app.py --selftest

檢查：各模組能載入、Windows OCR 能讀字、職業圖示指紋、程式圖示、圖表元件、主視窗能建立。
結果寫到 <程式資料夾>/selftest.txt（exe 沒有 cmd 視窗，看這個檔），全部通過回傳 0。
"""
import os
import sys
import traceback


def run():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from solare import APP_DIR, FROZEN, __version__
    results = []

    def check(name, fn):
        try:
            detail = fn()
            results.append((True, name, detail or ""))
        except Exception as e:
            results.append((False, name, f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=3)}"))

    def modules():
        import importlib
        for m in ("solare.advisor", "solare.analysis", "solare.capture", "solare.detector", "solare.history",
                  "solare.icons", "solare.layout", "solare.names", "solare.obs", "solare.session",
                  "solare.mainwin"):
            importlib.import_module(m)
        return "11 個模組"

    def ocr():
        import cv2
        import numpy as np
        from solare import ocr as O
        img = np.full((80, 420, 3), 255, np.uint8)
        cv2.putText(img, "Solare 2026", (10, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 3)
        text = O.ocr_text(img)
        if "2026" not in text:
            raise RuntimeError(f"讀到「{text}」（應包含 2026）")
        return f"讀到「{text}」"

    def icons():
        from solare import icons as I
        db = I.load_db()
        n = sum(len(v) for v in db.values()) if isinstance(db, dict) else len(db)
        if not n:
            raise RuntimeError("指紋檔是空的")
        return f"{n} 筆"

    def app_icon():
        from solare import advisor as A
        p = os.path.join(os.path.dirname(os.path.abspath(A.__file__)), "app.ico")
        if not os.path.exists(p):
            raise RuntimeError(f"找不到 {p}")
        return p

    def gui():
        from PySide6.QtCharts import QChart  # noqa: F401  圖表元件
        from PySide6.QtCore import QObject, Signal
        from PySide6.QtWidgets import QApplication
        from solare import mainwin

        class Ctl(QObject):
            changed = Signal()
            running = busy = building = False
        app = QApplication.instance() or QApplication([])
        w = mainwin.MainWindow({"region": "TW"}, Ctl(), lambda c, k: None, lambda on, p: (None, ""),
                               lambda x: None, lambda d: "", lambda t: None)
        n = w.pages.count()
        w.deleteLater()
        del app
        return f"{n} 頁"

    check("模組", modules)
    check("Windows OCR", ocr)
    check("職業圖示指紋", icons)
    check("程式圖示", app_icon)
    check("主視窗", gui)
    ok = all(r[0] for r in results)
    lines = [f"Solare Overlay {__version__} 自我檢查（{'exe' if FROZEN else '原始碼'}）：{'全部通過' if ok else '有問題'}"]
    lines += [f"{'OK ' if r[0] else 'NG '} {r[1]}：{r[2]}" for r in results]
    text = "\n".join(lines)
    try:
        with open(os.path.join(APP_DIR, "selftest.txt"), "w", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError:
        pass
    if sys.stdout is not None:
        print(text, flush=True)
    return 0 if ok else 1
