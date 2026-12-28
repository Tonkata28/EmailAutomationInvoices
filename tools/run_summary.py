"""
Writes the result of a button run (result.json from the app) as a readable table on the run's page
(GitHub "Summary", visible on the phone too) and fails the run when something went wrong.

usage: python3 tools/run_summary.py recover|draft result.json [status.json]
"""
import json
import os
import re
import sys

NAMES = {"noreply@vivacom.bg": "Виваком", "fakturi@vik.bg": "ВиК", "notify@efaktura.bg": "ЕВН (известие)"}


def explain(status: str) -> tuple[str, bool]:
    """(text in Bulgarian, is_problem)"""
    s = str(status)
    if s.startswith("check only:"):
        m = re.match(r"check only: (\d+) PDF (attached|via link) \(([^)]*)\)(.*)", s)
        if m:
            how = "прикачен" if m.group(2) == "attached" else "свален от бутона"
            old = " (писмото е преди началната дата, не се записва)" if "before START_DATE" in m.group(4) else ""
            return f"✅ PDF намерен, {how}: {m.group(3)}{old}", False
        return s, False
    if s == "processed":
        return "✅ записана", False
    if s == "already processed":
        return "☑️ вече е записана", False
    if s == "duplicate invoice":
        return "☑️ същата фактура вече е записана", False
    if s.startswith("before START_DATE"):
        return "⏭ пропусната, писмото е преди началната дата " + s[len("before START_DATE"):], False
    if s.startswith("efaktura notification"):
        return "ℹ️ известие от efaktura.bg, ЕВН се проверява отделно (долу)", False
    if s.startswith("no pdf found"):
        return "❌ няма намерен PDF: " + s[len("no pdf found"):], True
    if s.startswith("error"):
        return "❌ грешка: " + s, True
    return s, False


def status_lines(status: dict) -> list[str]:
    collected = status.get("collected", {})
    names = {"vivacom": "Виваком", "vik": "ВиК", "evn": "ЕВН"}
    lines = ["| Доставчик | Записани фактури |", "|---|---|"]
    for key, ids in collected.items():
        lines.append(f"| {names.get(key, key)} | {len(ids)} {('(' + ', '.join(ids) + ')') if ids else ''} |")
    missing = status.get("missing") or []
    lines.append("")
    lines.append("**Липсват:** " + (", ".join(missing) if missing else "нищо, всичко е събрано ✅"))
    return lines


def recover(r: dict) -> bool:
    problem = False
    out = ["## Резултат по писма", "", "| Подател | Резултат |", "|---|---|"]
    for key, value in r.get("emails", {}).items():
        m = re.search(r"\(([^)]+)\)$", key)
        sender = NAMES.get(m.group(1).lower(), m.group(1)) if m else key
        text, bad = explain(value)
        problem |= bad
        out.append(f"| {sender} | {text.replace('|', '/')} |")

    out += ["", "## ЕВН от efaktura.bg", ""]
    evn_new = r.get("evn_new_invoices")
    if str(evn_new).startswith("error"):
        problem = True
        out.append(f"❌ Проверката не мина: {evn_new}")
    elif isinstance(evn_new, list):
        out.append("Нови фактури: " + (", ".join(evn_new) if evn_new else "няма"))
    seen = r.get("evn_on_efaktura")
    if isinstance(seen, str):
        out.append(f"\n⚠️ {seen}")
    elif seen:
        out.append("\n| Номер | Доставена | Записана |\n|---|---|---|")
        for row in seen:
            if "issuers_on_page" in row:
                out.append(f"\nНяма издател „ЕВН“. Издатели на страницата: {', '.join(row['issuers_on_page'])}")
                continue
            out.append(f"| {row['number']} | {row['delivered']} | {'да' if row['stored_in_app'] else 'не'}"
                       f"{' (преди началната дата)' if row.get('before_START_DATE') else ''} |")

    out += ["", "## Събрано за черновата", ""] + status_lines(r.get("status", {}))
    write(out)
    return problem


def draft(r: dict) -> bool:
    out = ["## Чернова", ""]
    if r.get("bundled"):
        out.append(f"✅ Черновата е направена в Gmail ({r.get('invoices')} фактури).")
    else:
        reason = r.get("reason", "?").replace("waiting for:", "чака:").replace("nothing collected", "няма събрани фактури")
        out.append(f"❌ Не е направена чернова: {reason}")
    out += ["", "## Събрано", ""] + status_lines(r)
    write(out)
    return not r.get("bundled")


def write(lines: list[str]) -> None:
    text = "\n".join(lines) + "\n"
    print(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


if __name__ == "__main__":
    mode, file = sys.argv[1], sys.argv[2]
    result = json.load(open(file, encoding="utf-8"))
    failed = recover(result) if mode == "recover" else draft(result)
    sys.exit("Има проблем, виж таблицата в Summary." if failed else 0)
