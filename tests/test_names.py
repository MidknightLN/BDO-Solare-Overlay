"""遇過的人名快速比對：OCR 漏字、錯字時先查最可能的人（不花 API）。"""
from solare import detector as D
from solare import names

KNOWN = {"泠月星河", "小藍Q貓", "白霧", "愛吃蛋糕的狗", "路人", "甲乙丙丁", "甲乙丙戊"}


def test_match_missing_and_wrong_chars():
    assert names.match("月星可", KNOWN) == "泠月星河"        # 少第一個字＋錯一個字
    assert names.match("小Q貓", KNOWN) == "小藍Q貓"          # 少中間一個字
    assert names.match("一白霧", KNOWN) == "白霧"            # 前面多讀一個字
    assert names.match("愛乞蛋糕的狗", KNOWN) == "愛吃蛋糕的狗"
    assert names.match("路人", KNOWN) == "路人"


def test_match_does_not_guess():
    assert names.match("完全沒見過", KNOWN) is None
    assert names.match("布偶", KNOWN) is None                  # 兩個字的不確定寫法不猜
    assert names.match("甲乙丙己", KNOWN) is None              # 同時像兩個人 → 不猜


def test_alias_and_learning_persist():
    names.remember_alias("月星可", "泠月星河")
    assert names.match("月星可", set()) == "泠月星河"          # 記住的對照不需要名單
    names._data = None                                          # 重新讀檔：真的有存起來
    assert names.load()["aliases"]["月星可"] == "泠月星河"


def test_learn_from_match_only_within_that_match():
    n = names.learn_from_match(["月星可", "白霧", "完全不像"], ["泠月星河", "白霧", "某某某"])
    assert n == 1 and names.load()["aliases"] == {"月星可": "泠月星河"}
    assert "某某某" in names.load()["seen"]


def test_expand_puts_known_first(monkeypatch):
    monkeypatch.setattr(names, "known_names", lambda nick=None, refresh=False: KNOWN)
    assert names.expand([["小Q貓"], ["白霧", "白露"]]) == [["小藍Q貓", "小Q貓"], ["白霧", "白露"]]
    # 有換字：可能是 ID 很像的另一個人 → 先查讀到的，查不到才查遇過的人
    assert names.expand([["月星可"]]) == [["月星可", "泠月星河"]]


def test_similar_id_not_replaced(monkeypatch):
    """遇過「青蛙學院老師敲學生」、這次讀到「青蛙學院老師拍學生」（另一個人）：先查讀到的寫法。"""
    known = {"青蛙學院老師敲學生"}
    monkeypatch.setattr(names, "known_names", lambda nick=None, refresh=False: known)
    assert names.match_level("青蛙學院老師拍學生", known) == ("青蛙學院老師敲學生", True)
    assert names.expand([["青蛙學院老師拍學生"]]) == [["青蛙學院老師拍學生", "青蛙學院老師敲學生"]]
    assert names.match_level("學院老師敲學生", known) == ("青蛙學院老師敲學生", False)   # 只漏讀開頭
    assert names.match_level("一蛙學院老師敲學生", known)[1] is True


def test_clean_name_bar_to_l():
    assert D.clean_name("B|ueWo|f") == "BlueWolf"
