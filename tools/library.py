"""Manage the view libraries from design/. Run with the refactor Python environment."""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
from library_files import (ACTION, ARTIST, BACKGROUND, CHARACTER, CLOTHING, VIBE,
                           action_rows, assets, check_clothing, external, materialize, publish,
                           real_dir, require)

ROOT = Path(__file__).resolve().parents[1]
VIEWS = {"background": BACKGROUND, "character": CHARACTER, "action": ACTION}
ALL = (*VIEWS, "clothing", "artist", "vibe")
SUBMODULES = (*VIEWS.values(), ARTIST, VIBE)


def execute(*cmd):
    result = subprocess.run(
        cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"},
    )
    if result.returncode:
        raise ValueError((result.stderr or result.stdout or str(cmd[0])).strip()[-1500:])
    return result.stdout


def tool(folder, script, *args):
    logging.info("%s  %s %s", folder, script, args[0] if args else "")
    path = ROOT / folder / "tools" / script
    require(path.is_file() and path.resolve() == path, f"Missing local tool: {path}")
    return execute(sys.executable, "-B", path, *args)


def views(key, command, *args):
    script = "action_views.py" if key == "action" else "views.py"
    data = json.loads(tool(VIEWS[key], script, command, *args))
    if key == "action":
        # The action CLI permits temporarily unavailable cloud sources.
        require(not data.get("missing_source"), f"Missing action sources: {data.get('missing_source')}")
        require(not data.get("failed"), f"Action view update failed: {data.get('errors')}")
    if key == "background":
        require(not data.get("legacy"), "Missing background manifest")
    return data


@contextmanager
def lock(name):
    """Share the Web application's lock files. Never acquire them in reverse order."""
    path = real_dir(ROOT / ACTION) / name
    require(path.resolve() == path, f"Redirected lock: {path}")
    with path.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError(f"Another process is using {name}. Retry later.") from exc
        yield


def init_modules():
    # Never check out a different revision in an existing working tree.
    missing = []
    for name in SUBMODULES:
        path = ROOT / name
        if os.path.lexists(path):
            real_dir(path)
            if any(path.iterdir()):
                continue
        missing.append(name)
    if missing:
        execute("git", "submodule", "update", "--init", "--", *missing)
    return missing


def mounts(new, legacy):
    action = real_dir(ROOT / ACTION)
    sources = {}
    for name, arg in (("new", new), ("legacy", legacy)):
        slot = action / name
        if not os.path.lexists(slot) and not arg:
            raise ValueError(f"Missing {slot}. Supply --{name} PATH to init or relink.")
        source = (arg or slot).resolve(strict=True)
        require(source.is_dir() and not ROOT.is_relative_to(source), f"Invalid source: {source}")
        if os.path.lexists(slot):
            require(slot.resolve(strict=True) == source, f"Will not replace {slot}")
        else:
            require(not source.is_relative_to(ROOT), f"Use an external source: {source}")
        sources[name] = source
    a, b = sources.values()
    require(not (a.is_relative_to(b) or b.is_relative_to(a)), "Overlapping action sources")
    if not os.path.lexists(action / "new"):
        rows = json.loads((action / "category_view_manifest.json").read_bytes())["items"]
        names = {Path(row["source"].replace("\\", "/")).name for row in rows}
        require(names and all((a / name / "tags.txt").is_file() for name in names),
                f"Missing tags.txt under {a}. Check the new source and cloud sync.")
    if not os.path.lexists(action / "legacy"):
        tool(ACTION, "legacy_views.py", "--mount", "--source", b)
    if not os.path.lexists(action / "new"):
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(a), str(action / "new"))
        else:
            (action / "new").symlink_to(a, target_is_directory=True)
    return {name: str(path) for name, path in sources.items()}


def runtime_check(key):
    """Use the application's own readers without starting Web or sending a request."""
    sys.path[:0] = [str(ROOT.parent / "refactor" / "src"), str(ROOT.parent)]
    if key == "vibe":
        from utils import vibe
        paths = list((ROOT / VIBE).glob("*.naiv4vibe"))
        for path in paths:
            vibe.references(vibe.load(path))
        return {"read": len(paths)}
    from tags_machine_core.web.services.node_workspace import NodeWorkspace
    ws = NodeWorkspace(design_root=ROOT)
    offset = 0
    while True:
        page, more = ws.list_nodes_page(key, offset=offset, limit=500)
        for row in page:
            ws.read_runtime_node(row["ref"], role=key)
        offset += len(page)
        if not more:
            break
        require(page, "Empty page with more results")
    require(offset, f"No {key} nodes visible to Web")
    return {"read": offset}


def check_one(key):
    if key == "clothing":
        return check_clothing(ROOT / CLOTHING)
    if key in ("artist", "vibe"):
        return assets(ROOT, key)
    folder = real_dir(ROOT / VIEWS[key])
    if key == "background":
        require((folder / ".background-links.json").is_file(), "Run relink for backgrounds")
        return views(key, "validate")
    result = views(key, "check")
    if key == "action":
        sources = {folder / src for src, _ in action_rows(folder)}
        for src in sources:
            require((src / "tags.txt").is_file(), f"Missing tags.txt: {src}")
        result["sources"] = len(sources)
    return result


def check_all(only, runtime=False):
    report = {}
    for key in ([only] if only else ALL):
        try:
            logging.info("Checking %s", key)
            report[key] = check_one(key)
            if runtime and key in ("artist", "clothing", "vibe"):
                report[key].update(runtime_check(key))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, ImportError, yaml.YAMLError) as exc:
            report[key] = {"error": str(exc)}
    return report


def reconcile(args):
    keys = [args.only] if args.only else list(VIEWS)
    rebuild = args.command == "rebuild"
    result = {}
    if args.command == "init":
        result["initialized"] = init_modules()
    if "action" in keys:
        with lock(".category_view.lock"):
            result["mounts"] = mounts(args.new, args.legacy)
            if not rebuild:
                views("action", "plan")
            result["action"] = views("action", "build" if rebuild else "link")
    if "background" in keys:
        result["background"] = views("background", "generate" if rebuild else "sync")
    if "character" in keys:
        result["character"] = views("character", "build" if rebuild else "link")
    if args.command == "init":
        if not os.path.lexists(ROOT / CLOTHING):
            result["clothing"] = clothing(None, "symlink")
        else:
            result["clothing"] = check_clothing(ROOT / CLOTHING)
        for key in ("artist", "vibe"):
            result[key] = assets(ROOT, key)
    return result


def clothing(output, images):
    target = external(ROOT, output) if output else ROOT / CLOTHING
    with lock(".category_view.lock"), lock(".clothing_pool.lock"):
        check_one("action")
        if output:
            parent = target.parent
        else:
            if os.path.lexists(target):
                real_dir(target)
            parent = ROOT / ".library-work"
            parent.mkdir(exist_ok=True)
            real_dir(parent)
            ignore = parent / ".gitignore"
            if not os.path.lexists(ignore):
                with ignore.open("x", encoding="ascii") as stream:
                    stream.write("*\n")
        work = Path(tempfile.mkdtemp(prefix="clothes-", dir=parent))
        stage = work / CLOTHING
        report = work / "export.json"
        tool(ACTION, "extract_action_clothes.py", "--root", ROOT / ACTION, "--export",
             "--export-dir", stage, "--images", images, "--min-tags", "4", "--save-report", report)
        summary = json.loads(report.read_bytes())["summary"]
        stats = check_clothing(stage)
        require(stats["nodes"] == summary["exported_count"] and
                stats["images"] == summary["image_stats"]["images"], "Incomplete clothing export")
        backup = work / "previous" if not output else None
        publish(stage, target, backup)
        stats.update(output=str(target), candidates=summary["total_candidates"],
                     copied=summary["image_stats"]["copied"])
        if backup and backup.exists():
            stats["backup"] = str(backup)
        if output:
            report.unlink()
            work.rmdir()
        return stats


def portable(output, previews):
    target = external(ROOT, output or ROOT.with_name(ROOT.name + "-portable"))
    with lock(".category_view.lock"), lock(".clothing_pool.lock"):
        work = Path(tempfile.mkdtemp(prefix=".portable-", dir=target.parent))
        stage = work / "design"
        stage.mkdir()
        try:
            result = {}
            for key, folder in VIEWS.items():
                extra = []
                if key == "character":
                    extra = ["--no-shortcuts"] + (["--with-previews"] if previews else [])
                result[key] = views(key, "export", "--output", stage / folder, *extra)
            logging.info("Copying direct action nodes, artists, vibes and clothing")
            result.update(materialize(ROOT, stage, previews))
            publish(stage, target)
        except Exception as exc:
            raise ValueError(f"{exc}\nUnpublished staging area: {work}") from exc
        work.rmdir()
        return dict(output=str(target), **result)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [
        ("check", "Validate manifests, links and assets"),
        ("init", "Initialize missing submodules, restore views and create missing clothing"),
        ("relink", "Restore views using the existing manifests"),
        ("rebuild", "Regenerate manifests and links from current collections and classifications"),
        ("sync-characters", "Plan character write-back, including stash"),
        ("export", "Regenerate clothing or create an independent physical design tree"),
    ]:
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--json", action="store_true", help="Machine-readable output")
        if name == "check":
            sub.add_argument("--runtime", action="store_true", help="Also read clothing, artists and vibes with the application")
        if name in ("check", "relink", "rebuild"):
            sub.add_argument("--only", choices=ALL if name == "check" else list(VIEWS))
        if name in ("init", "relink"):
            sub.add_argument("--new", type=Path, help="Current new source, e.g. G:/GoogleDrive/action")
            sub.add_argument("--legacy", type=Path, help="Pinned action.git checkout")
        if name == "sync-characters":
            sub.add_argument("--apply", action="store_true", help="Write reviewed edits back to nodes")
        if name == "export":
            sub.add_argument("kind", choices=("clothing", "portable"))
            sub.add_argument("--output", type=Path, help="Fresh external directory")
            sub.add_argument("--images", choices=("symlink", "copy", "none"), help="Clothing only")
            sub.add_argument("--with-previews", action="store_true", help="Portable only")
    parser.set_defaults(only=None, new=None, legacy=None)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING if args.json else logging.INFO, format="%(message)s")
    try:
        if args.command == "check":
            result = check_all(args.only, args.runtime)
        elif args.command == "sync-characters":
            result = {"character": json.loads(tool(CHARACTER, "sync.py", *(["--apply"] if args.apply else [])))}
        elif args.command == "export":
            if args.kind == "portable":
                require(not args.images, "Use --with-previews for a portable export")
                result = portable(args.output, args.with_previews)
            else:
                require(not args.with_previews, "Use --images for a clothing export")
                result = {"clothing": clothing(args.output, args.images or "symlink")}
        else:
            require(not (args.only and args.only != "action" and (args.new or args.legacy)),
                    "Source paths apply to actions only")
            result = reconcile(args)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, yaml.YAMLError) as exc:
        result = {args.command: {"error": str(exc)}}
    failed = any(isinstance(v, dict) and "error" in v for v in result.values())
    if args.json:
        print(json.dumps(dict(ok=not failed, result=result), ensure_ascii=False))
    else:
        for key, value in result.items():
            print(key, json.dumps(value, ensure_ascii=False))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
