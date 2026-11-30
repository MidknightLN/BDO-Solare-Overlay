"""抓技表（使用者提供的最終表，2026-11-30）。"""
from solare import advisor as A

AW, SU = A.AWAKENING, A.SUCCESSION


def test_counts():
    assert A.grab_count(12, AW) == 3 and A.grab_count(12, SU) == 2     # 狂戰士
    assert A.grab_count(26, AW) == 2 and A.grab_count(26, SU) == 1     # 忍者
    assert A.grab_count(24, SU) == 1                                    # 女武神(繼)


def test_awakening_only():
    for c in (4, 10, 11, 1, 2, 7, 28):   # 遊俠、珂賽爾、蘭、哈薩辛、大賢者、龍女、巫師
        assert A.has_grab(c, AW) and not A.has_grab(c, SU), A.CLASS_NAMES[c]


def test_no_grab():
    for c in (30, 31, 8, 20, 21, 27, 15, 33, 29, 17, 34, 35):
        assert not A.has_grab(c, AW) and not A.has_grab(c, SU), A.CLASS_NAMES[c]


def test_single_form_any_branch():
    # 探員 API 給分支 2、悟空給 1：兩種代碼都要對，顯示不加覺／繼
    for c, n in ((3, 1), (6, 1), (32, 1), (35, 0), (34, 0), (17, 0)):
        assert A.grab_count(c, AW) == n and A.grab_count(c, SU) == n
        assert A.class_label(c, 2) == A.CLASS_NAMES[c]


def test_every_class_in_table():
    assert set(A.CLASS_NAMES) == set(A.GRAB)
