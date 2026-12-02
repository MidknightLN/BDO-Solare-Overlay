"""打包成 exe（發佈新版本時執行；自己日常使用直接跑原始碼即可，不用打包）。

用法（專案根目錄）：
  .venv\\Scripts\\python.exe -m tools.build_exe

產生：
  dist\\SolareOverlay\\SolareOverlay.exe       （資料夾版：啟動快、可單獨替換資料檔）
  dist\\SolareOverlay-<版本>.zip                （上傳到 GitHub Releases 的檔案）

- 資料檔（職業圖示指紋、程式圖示、職業相性表）放在 SolareOverlay\\_internal\\solare\\，之後只更新資料時換檔即可
- 使用者的 config.json、cache\\ 會建在 exe 旁邊（更新 exe 時保留）；打包內容不含任何個人資料
- 打包後自動執行 exe 的自我檢查（--selftest），有問題就停止、不產生 zip
"""
import glob
import os
import shutil
import subprocess
import sys
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "SolareOverlay"
DIST = os.path.join(ROOT, "dist")
OUT = os.path.join(DIST, NAME)
DOCS = ("README.md", "README.en.md", "config.example.json", "config_說明.txt")
EXCLUDE = ("pytest", "tkinter", "matplotlib", "IPython", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
           "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia")
# 不可以出現在打包結果裡的東西（個人資料）
FORBIDDEN = ("config.json", "cache", "samples")


def version():
    sys.path.insert(0, ROOT)
    from solare import __version__
    return __version__


def build():
    import PyInstaller.__main__
    data = [os.path.join("solare", "icon_fingerprints.json"), os.path.join("solare", "app.ico")]
    data += [os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, "solare", "class_matrix_*.json"))]
    args = [os.path.join(ROOT, "app.py"), "--name", NAME, "--windowed", "--noconfirm", "--clean",
            "--icon", os.path.join(ROOT, "solare", "app.ico"),
            "--distpath", DIST, "--workpath", os.path.join(ROOT, "build"), "--specpath", os.path.join(ROOT, "build"),
            "--collect-submodules", "winsdk"]
    for d in data:
        args += ["--add-data", f"{os.path.join(ROOT, d)}{os.pathsep}solare"]
    for m in EXCLUDE:
        args += ["--exclude-module", m]
    PyInstaller.__main__.run(args)
    for d in DOCS:
        shutil.copy2(os.path.join(ROOT, d), OUT)


def selftest():
    exe = os.path.join(OUT, NAME + ".exe")
    report = os.path.join(OUT, "selftest.txt")
    if os.path.exists(report):
        os.remove(report)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    code = subprocess.run([exe, "--selftest"], cwd=OUT, env=env, timeout=120).returncode
    text = open(report, encoding="utf-8").read() if os.path.exists(report) else "（沒有產生 selftest.txt）"
    os.remove(report) if os.path.exists(report) else None
    print(text)
    return code == 0


def check_clean():
    bad = [p for p in FORBIDDEN if os.path.exists(os.path.join(OUT, p))]
    if bad:
        raise SystemExit(f"打包結果含個人資料，停止：{bad}")


def make_zip(ver):
    path = os.path.join(DIST, f"{NAME}-{ver}.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, _, files in os.walk(OUT):
            for f in files:
                full = os.path.join(folder, f)
                z.write(full, os.path.join(NAME, os.path.relpath(full, OUT)))
    return path


def main():
    t0 = time.time()
    ver = version()
    build()
    if not selftest():
        raise SystemExit("自我檢查沒通過，沒有產生 zip（看上面的 NG 項目）")
    check_clean()
    path = make_zip(ver)
    size = os.path.getsize(path) / 1024 / 1024
    print(f"\n完成（{time.time() - t0:.0f} 秒）：{path}（{size:.0f} MB）")


if __name__ == "__main__":
    main()
