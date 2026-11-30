"""Windows OCR 封裝（參考 BDO-Fishing-Bot/core/ocr_utils.py），回傳每行文字與位置。

OCR 引擎用系統語言（需有繁體中文 zh-Hant-TW 語言套件），模組載入時建立一次。
"""
import asyncio

import cv2
import numpy as np
import winsdk.windows.graphics.imaging as _img
import winsdk.windows.media.ocr as _ocr
import winsdk.windows.storage.streams as _st

_engine = _ocr.OcrEngine.try_create_from_user_profile_languages()


async def _run(bgr):
    _, buf = cv2.imencode(".png", bgr)
    stream = _st.InMemoryRandomAccessStream()
    writer = _st.DataWriter(stream.get_output_stream_at(0))
    writer.write_bytes(buf.tobytes())
    await writer.store_async()
    stream.seek(0)
    bmp = await (await _img.BitmapDecoder.create_async(stream)).get_software_bitmap_async()
    res = await _engine.recognize_async(bmp)
    out = []
    for line in res.lines:
        rs = [w.bounding_rect for w in line.words]
        x1, y1 = min(r.x for r in rs), min(r.y for r in rs)
        x2, y2 = max(r.x + r.width for r in rs), max(r.y + r.height for r in rs)
        out.append((line.text.replace(" ", ""), (x1, y1, x2, y2)))
    return out


def ocr_lines(bgr):
    """回傳 [(文字, (x1, y1, x2, y2)), ...]，座標為輸入圖的像素。"""
    return asyncio.run(_run(bgr))


def ocr_text(bgr):
    return "".join(t for t, _ in ocr_lines(bgr))


def upscale(bgr, scale=2):
    return cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)


def invert(bgr):
    """深底淺字 → 白底黑字，名字辨識較穩。"""
    g = 255 - cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    return cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
