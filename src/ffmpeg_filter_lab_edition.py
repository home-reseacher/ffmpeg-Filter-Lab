# -*- coding: utf-8 -*-
"""Редакции ffmpeg Filter Lab. Редакция задаётся при сборке пакета (строка BUILD_EDITION ниже), а не файлом лицензии.

Редакции (по возрастанию): basic < extended < expert < expert_plus.
Возможности:  bank, graphs -> extended;  templates -> expert;  preset_pack -> expert_plus.

В исходниках по умолчанию стоит полная редакция (expert_plus). Скрипты сборки AppImage/Flatpak подставляют в эту строку
выбранную в config.sh редакцию. Для проверки других редакций из исходников: FFMPEG_LAB_EDITION=basic ./ffmpeg_filter_lab_qt.py
Это не защита (программа открыта, GPL): редакции — разные наборы возможностей в разных пакетах.
"""
import json
import os

BUILD_EDITION = "expert_plus"

# Кнопка «На чашку кофе» и раздел 20 руководства: только в этих редакциях (в basic и expert — нет).
DONATE_EDITIONS = ("extended", "expert_plus")
DONATE = True          # сборка может выключить кнопку (Магазин): скрипты сборки подставляют False
# Адреса криптокошельков: ((«Название и сеть», «адрес»), ...). Пока пусто — кнопка и раздел не показываются.
# Пример: (("Bitcoin (BTC)", "bc1..."), ("USDT (TRC20)", "T..."))
DONATE_WALLETS = ()

# Адрес исходного кода: показывается в руководстве (раздел 21) во всех редакциях, кроме basic.
SOURCE_URL = "https://github.com/home-reseacher/ffmpeg-Filter-Lab"

ORDER = ("basic", "extended", "expert", "expert_plus")
FEATURE_MIN = {"bank": "extended", "graphs": "extended", "templates": "expert", "preset_pack": "expert_plus"}


def current():
    env = os.environ.get("FFMPEG_LAB_EDITION", "").strip()     # для проверки из исходников
    if env in ORDER:
        return env
    return BUILD_EDITION if BUILD_EDITION in ORDER else "basic"


class Edition:
    def __init__(self, data_dir=None):               # data_dir оставлен для совместимости вызовов
        self.name = current()
        self.owner = ""

    def has(self, feature):
        need = FEATURE_MIN.get(feature, "expert_plus")
        return ORDER.index(self.name) >= ORDER.index(need)

    def show_source(self):
        return self.name != "basic" and bool(SOURCE_URL)

    def donate(self):
        return bool(DONATE and DONATE_WALLETS and self.name in DONATE_EDITIONS)

    def need(self, feature):
        return FEATURE_MIN.get(feature, "expert_plus")


# ---------------------------------------------------------------- набор готовых пресетов и шаблонов
PACK_FILE = "preset_pack.json"


class PresetPack:
    """Готовые цепочки и шаблоны (только чтение), отдельно от пользовательских пресетов. Файл preset_pack.json ищется в папке данных,
    затем рядом с программой (так его кладёт в пакет скрипт сборки редакции «Эксперт расширенный»):
    {"format": 1, "name": "...", "owner": "кому выдан", "chains": [{"alias","desc","group","items":[{"f","on"}],"wrap":{...}}],
     "templates": [{"alias","desc","group","graph":{...}}]}"""

    def __init__(self, data_dir=None):
        self.name, self.owner, self.error = "", "", ""
        self.chains, self.templates = [], []
        dirs = [d for d in (data_dir, os.path.dirname(os.path.abspath(__file__))) if d]
        path = next((os.path.join(d, PACK_FILE) for d in dirs if os.path.isfile(os.path.join(d, PACK_FILE))), None)
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            self.name, self.owner = str(d.get("name", "")), str(d.get("owner", ""))
            self.chains = [x for x in (self._norm(p, False) for p in d.get("chains", [])) if x]
            self.templates = [x for x in (self._norm(p, True) for p in d.get("templates", [])) if x]
        except (OSError, ValueError, TypeError, AttributeError) as e:
            self.error = str(e)

    @staticmethod
    def _norm(p, tpl):
        if not isinstance(p, dict) or not str(p.get("alias", "")).strip():
            return None
        out = {"alias": str(p["alias"]).strip(), "desc": str(p.get("desc", "")).strip(), "group": str(p.get("group", "")).strip(),
               "kind": "pack", "slot": 0, "page": 0, "home": False, "wrap": p.get("wrap") if isinstance(p.get("wrap"), dict) else None,
               "items": [{"f": str(i["f"]).strip(), "on": bool(i.get("on", True))}
                         for i in p.get("items", []) if isinstance(i, dict) and str(i.get("f", "")).strip()]}
        if tpl:
            if not isinstance(p.get("graph"), dict):
                return None
            out["graph"] = p["graph"]
        elif not out["items"]:
            return None
        return out

    def entries(self, tpl):
        return self.templates if tpl else self.chains
