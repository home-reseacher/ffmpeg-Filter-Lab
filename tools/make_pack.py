#!/usr/bin/env python3
"""Инструмент автора: собирает preset_pack.json (готовый набор для редакции «Эксперт расширенный») из ваших файлов пресетов.
  python3 make_pack.py --chains settings/ffmpeg_filter_lab.presets.json --templates settings/ffmpeg_filter_lab.templates.json --owner "Имя покупателя" --name "Набор 1.0"
Пути к файлам пресетов — как у вашей программы (смотрите PRESETS_FILE и TPL_PRESETS_FILE в ffmpeg_filter_lab.py).
Группа каждого пресета берётся из названия страницы банка (если задано), иначе «Страница N». Для каждого покупателя запускайте заново
с его именем в --owner: имя показывается на вкладке «Готовые» (простой «водяной знак»)."""
import argparse, json, sys


def load(path, tpl):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if not text.strip():
            print("Пропускаю %s: файл пуст (в нём пока нет пресетов)" % path)
            return []
        d = json.loads(text)
    except OSError as e:
        sys.exit("Не удалось открыть %s: %s" % (path, e))
    except ValueError as e:
        sys.exit("Файл %s не является JSON (%s). Откройте его в текстовом редакторе: возможно, это не файл пресетов." % (path, e))
    pages = d.get("pages") or {}
    out = []
    for k, p in sorted((d.get("presets") or {}).items(), key=lambda kv: int(kv[0])):
        alias = str(p.get("alias", "")).strip()
        if not alias:
            continue
        page = int(p.get("page", p.get("slot", 0)) or 0)
        name = str((pages.get(str(page)) or {}).get("name", "")).strip()
        e = {"alias": alias, "desc": str(p.get("desc", "")).strip(), "group": name or "Страница %d" % (page + 1)}
        if tpl:
            if not isinstance(p.get("graph"), dict):
                continue
            e["graph"] = p["graph"]
        else:
            e["items"] = [{"f": str(i["f"]).strip(), "on": bool(i.get("on", True))} for i in p.get("items", []) if str(i.get("f", "")).strip()]
            if not e["items"]:
                continue
            if isinstance(p.get("wrap"), dict):
                e["wrap"] = p["wrap"]
        out.append(e)
    return out


ap = argparse.ArgumentParser()
ap.add_argument("--chains", help="файл пресетов цепочек (JSON)")
ap.add_argument("--templates", help="файл пресетов шаблонов (JSON)")
ap.add_argument("--owner", default="", help="кому выдан набор (показывается в программе)")
ap.add_argument("--name", default="")
ap.add_argument("--out", default="preset_pack.json")
a = ap.parse_args()
if not (a.chains or a.templates):
    sys.exit("Укажите --chains и/или --templates")
pack = {"format": 1, "name": a.name, "owner": a.owner,
        "chains": load(a.chains, False) if a.chains else [], "templates": load(a.templates, True) if a.templates else []}
with open(a.out, "w", encoding="utf-8") as f:
    json.dump(pack, f, ensure_ascii=False, indent=1)
    f.write("\n")
print("Записано %s: цепочек %d, шаблонов %d" % (a.out, len(pack["chains"]), len(pack["templates"])))
