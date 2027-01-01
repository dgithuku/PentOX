"""Guided missions: step-by-step playbooks that explain why each step matters.

A mission is a plain text file, so anyone can write one:

    title: Map a network
    level: Beginner
    about: One line on what you will achieve.

    step: Find live hosts
    why: One or two sentences.
    run: pentox run nmap -sn SCOPE

In a command, TARGET becomes the first single machine in your scope, SCOPE the first entry of any
kind, and WORDS the starter word list. Steps without "run" are done by hand.
"""

import shutil
from pathlib import Path

from pentox import HOST_RE, PentoxError, Workspace, as_net, check_name, friendly, home, now

DATA = Path(__file__).parent / "data"


def parse(text, name):
    mission = {"name": name, "title": name, "level": "", "about": "", "steps": []}
    where = mission
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        key, sep, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if not sep or key not in ("title", "level", "about", "step", "why", "run"):
            raise PentoxError(f"{name}: line {number} should start with title, level, about, step, why or run")
        if key == "step":
            where = {"title": value, "why": "", "run": ""}
            mission["steps"].append(where)
        elif key not in where or (where is not mission and key in ("level", "about")):
            raise PentoxError(f"{name}: '{key}' on line {number} is in the wrong place")
        else:
            where[key] = value
    titles = [s["title"] for s in mission["steps"]]
    if not titles or len(set(titles)) != len(titles):
        raise PentoxError(f"{name}: a mission needs steps, each with its own title")
    return mission


def load_all():
    found = {}
    for folder in (DATA / "missions", home() / ".missions"):
        for f in sorted(folder.glob("*.txt")):
            name = f.stem.split("-", 1)[1] if f.stem[:1].isdigit() else f.stem
            found[name] = parse(f.read_text(encoding="utf-8-sig"), name)
    return found


def fill(command, ws):
    scope = ws.scope(False) if ws else []
    single = [s for s in scope if (as_net(s).num_addresses == 1 if as_net(s) else HOST_RE.match(s))]
    command = command.replace("WORDS", str(DATA / "web-words.txt"))
    if single:
        command = command.replace("TARGET", friendly(single[0]))
    if scope:
        command = command.replace("SCOPE", friendly(scope[0]))
    return command


def progress(ws, name):
    return {r["step"] for r in ws.db.execute("SELECT step FROM steps WHERE mission=?", (name,))} if ws else set()


def mark(ws, mission, title, done):
    with ws.db:
        ws.db.execute("DELETE FROM steps WHERE mission=? AND step=?", (mission["name"], title))
        if done:
            ws.db.execute("INSERT INTO steps VALUES(?,?,?)", (mission["name"], title, now()))


def command(a):
    if a.name == "add":
        source = Path(a.action or "")
        if not source.is_file():
            raise PentoxError("usage: pentox mission add FILE.txt")
        check_name(source.stem)
        parse(source.read_text(encoding="utf-8-sig"), source.stem)
        (home() / ".missions").mkdir(exist_ok=True)
        shutil.copyfile(source, home() / ".missions" / f"{source.stem}.txt")
        print(f"Added mission '{source.stem}'. Read its commands before you run them.")
        return
    missions = load_all()
    try:
        ws = Workspace.active()
    except PentoxError:
        ws = None
    if not a.name:
        for m in missions.values():
            count = len(progress(ws, m["name"]) & {s["title"] for s in m["steps"]})
            print(f"  {m['name']:<10} {m['title']} ({m['level']})  {count}/{len(m['steps'])} done")
        print("\nOpen one: pentox mission NAME")
        return
    if a.name not in missions:
        raise PentoxError(f"no mission called '{a.name}'. List them with: pentox mission")
    m = missions[a.name]
    if a.action:
        if a.action not in ("done", "undo") or not a.step or not 1 <= a.step <= len(m["steps"]):
            raise PentoxError(f"usage: pentox mission {a.name} done STEP (1 to {len(m['steps'])})")
        if not ws:
            Workspace.active()
        mark(ws, m, m["steps"][a.step - 1]["title"], a.action == "done")
    done = progress(ws, m["name"])
    print(f"\n{m['title']} ({m['level']})\n{m['about']}\n")
    for n, s in enumerate(m["steps"], 1):
        print(f"[{'x' if s['title'] in done else ' '}] {n}. {s['title']}\n       {s['why']}")
        if s["run"]:
            print(f"       $ {fill(s['run'], ws)}")
        print()
    print(f"Tick one off: pentox mission {m['name']} done STEP")
