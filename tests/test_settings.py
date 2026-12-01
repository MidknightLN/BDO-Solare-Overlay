"""使用者設定（config.json）：門檻、提醒開關、顯示語言；填錯時提示並用預設值。"""
import pytest

from solare import advisor as A
from solare import i18n
from solare import session as S


@pytest.fixture(autouse=True)
def restore():
    rules, hints = dict(A.RULES), dict(A.HINTS)
    yield
    A.RULES.clear(); A.RULES.update(rules)
    A.HINTS.clear(); A.HINTS.update(hints)
    i18n.set_lang("zh-TW")


PROF = {"my_class": [30, 1], "zero_grab_adj": -0.20, "class_adj": {}}


def mate(nick, c, b):
    return {"nick": nick, "class": c, "branch": b, "recent_wr": 0.5, "recent_n": 20}


def test_rules_override_and_validation():
    w = A.apply_settings({"rules": {"rating_gap_hard": 120, "opp_gap": "abc", "nope": 1, "class_score": 1}})
    assert A.RULES["rating_gap_hard"] == 120 and A.RULES["opp_gap"] == 150
    assert any("opp_gap" in x for x in w) and any("nope" in x for x in w) and any("class_score" in x for x in w)


def test_hint_switches():
    A.apply_settings({"hints": {"zero_grab": False, "rating_gap": False}})
    v, log = A.decide(PROF, 1800, [mate("A", 31, 1), mate("B", 21, 2)], [1500, 1500])
    assert v == "打" and S.headlines(v, log) == []


def test_bad_hint_value_keeps_on():
    w = A.apply_settings({"hints": {"zero_grab": "no"}})
    assert A.HINTS["zero_grab"] is True and w


def test_english_display():
    A.apply_settings({"hint_language": "en"})
    v, log = A.decide(PROF, 1800, [mate("A", 31, 1), mate("B", 21, 2)], [1500, 1700])
    assert S.headlines(v, log) == ["Large rating gap with a teammate, be careful",
                                   "No grab skills on your team, at a disadvantage"]
    assert A.class_label(30, 1) == "Woosa (Awk)" and A.class_label(34, 1) == "Deadeye"


def test_unknown_language_falls_back():
    w = A.apply_settings({"hint_language": "ja"})
    assert i18n.LANG == "zh-TW" and w


def test_with_defaults_keeps_values_and_is_stable():
    cfg = A.with_defaults({"my_nick": "me", "rules": {"opp_gap": 120, "_x": "舊說明"}, "_說明": "舊", "custom": 1})
    assert cfg["rules"]["opp_gap"] == 120 and cfg["custom"] == 1     # 不改設定值、保留自訂欄位
    assert "_說明" not in cfg and "_x" not in cfg["rules"]             # 舊版說明欄位移除
    assert cfg["hints"]["zero_grab"] is True and "rating_gap_hard" in cfg["rules"]
    assert A.with_defaults(cfg) == cfg and A.apply_settings(cfg) == []
