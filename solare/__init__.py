import os
import sys

__version__ = "0.9.1"

# 打包成 exe（PyInstaller）時為 True
FROZEN = bool(getattr(sys, "frozen", False))
# 設定檔 config.json 與 cache/ 的位置：原始碼執行＝專案資料夾；exe＝exe 所在資料夾（更新 exe 不會動到設定與紀錄）
APP_DIR = (os.path.dirname(os.path.abspath(sys.executable)) if FROZEN
           else os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
