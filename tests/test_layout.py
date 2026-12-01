"""自動校正：版面依畫面大小與介面縮放比例；比分條量縮放比例。"""
import numpy as np
import pytest

from solare import detector as D
from solare import layout as L


def close(a, b, tol=0.003):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def test_default_matches_measured_2560():
    lay = L.Layout(2560, 1369, 1.0)
    assert close(lay.bars, D.BARS) and close(lay.center, D.CENTER)
    assert close(lay.side_left, D.SIDE_LEFT) and close(lay.side_right, D.SIDE_RIGHT)
    assert close(lay.server, D.SERVER) and close(lay.slots, D.SIDE_SLOTS, 0.004)


def test_slots_scale_around_center_1080():
    # 1920x1080 實測：介面 80% 三列約 0.443/0.501/0.557，70% 約 0.450/0.500/0.549
    assert close(L.Layout(1920, 1080, 0.804).slots, (0.443, 0.501, 0.557), 0.006)
    assert close(L.Layout(1920, 1080, 0.696).slots, (0.450, 0.500, 0.549), 0.006)


def test_scale_from_bar_top():
    assert L.scale_from_bar_top(112) == 1.0
    assert L.scale_from_bar_top(90) == pytest.approx(0.80, abs=0.01)
    assert L.scale_from_bar_top(20) is None and L.scale_from_bar_top(400) is None


def test_find_bars_synthetic():
    img = np.zeros((300, 960, 3), np.uint8)
    img[90:125, 200:480] = (20, 20, 160)      # 左紅
    img[90:125, 480:760] = (150, 120, 40)     # 右藍綠
    assert L.find_bars(img) == (90, 125)
    assert L.find_bars(np.zeros((300, 960, 3), np.uint8)) is None
