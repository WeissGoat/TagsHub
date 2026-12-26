"""Asset checks and file publishing for library.py. No action or collection edits."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import yaml

BACKGROUND, CHARACTER, ACTION, CLOTHING, ARTIST, VIBE = "背景", "角色", "动作改2", "服装", "画风", "vibe"
PICTURES = {".png", ".jpg", ".jpeg", ".webp"}
NODE_FILES = {"tags.txt", "node.yaml", "meta.yaml", "classify.yaml"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def real_dir(path):
    require(path.is_dir() and not linked(path) and path.resolve() == path, f"Expected local directory: {path}")
    return path


def external(root, path):
    path = Path(os.path.abspath(path))
    real_dir(path.parent)
    require(not os.path.lexists(path), f"Use a new output directory: {path}")
    for source in (root, root / ACTION / "new", root / ACTION / "legacy"):
        source = source.resolve()
        require(not path.is_relative_to(source), f"Output inside source: {path}")
    return path


def publish(stage, target, backup=None):
    """Rename on one volume. Keep the previous tree intact, including file links."""
    real_dir(stage)
    real_dir(target.parent)
    previous = None
    if os.path.lexists(target):
        require(backup is not None and not os.path.lexists(backup), f"Occupied: {target}")
        real_dir(target)
        real_dir(backup.parent)
        target.rename(backup)
        previous = backup
    try:
        require(not os.path.lexists(target), f"Occupied: {target}")
        stage.rename(target)
    except BaseException:
        if previous and not os.path.lexists(target):
            previous.rename(target)
        raise


def tree(root, *, image_links=False):
    """Never traverse directory junctions, even on Python 3.11."""
    stack = [real_dir(root)]
    while stack:
        folder = stack.pop()
        for item in folder.iterdir():
            if item.name.startswith(".") or item.name == "__pycache__":
                continue
            if linked(item):
                require(image_links and item.suffix.lower() in PICTURES and item.is_file(),
                        f"Unexpected or broken link: {item}")
            elif item.is_dir():
                stack.append(item)
                continue
            require(item.is_file(), f"Expected file: {item}")
            yield item


def check_clothing(root):
    nodes = images = 0
    for path in tree(root, image_links=True):
        if path.name == "meta.yaml":
            doc = yaml.load(path.read_bytes(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
            require(isinstance(doc, dict) and doc.get("kind") == "clothing" and doc.get("tags"),
                    f"Invalid clothing definition: {path}")
            nodes += 1
        elif path.suffix.lower() in PICTURES:
            require(path.stat().st_size > 0, f"Empty preview: {path}")
            images += 1
    require(nodes, f"No clothing nodes: {root}")
    return dict(nodes=nodes, images=images)


def assets(root, key):
    folder = root / (VIBE if key == "vibe" else ARTIST)
    if key == "vibe":
        files = [p for p in tree(folder) if p.suffix == ".naiv4vibe"]
        require(files and all(p.stat().st_size for p in files), "Missing or empty vibe data")
        return dict(files=len(files))
    nodes = {p.parent for p in tree(folder)
             if p.name in ("tags.txt", "node.yaml", "meta.yaml") and p.stat().st_size}
    require(nodes, f"No artist nodes: {folder}")
    return dict(nodes=len(nodes))


def copy_file(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as source, dest.open("xb") as output:
        shutil.copyfileobj(source, output)


def action_rows(root):
    for name in ("category_view_manifest.json", "legacy_category_view_manifest.json"):
        for item in json.loads((root / name).read_bytes())["items"]:
            yield item["source"].replace("\\", "/"), item["dest"].replace("\\", "/")
    for group in json.loads((root / "legacy_manifest.json").read_bytes())["groups"]:
        for item in group["members"]:
            yield "legacy/" + item["source"], group["name"] + "/" + item["name"]


def action_files(root, output, previews):
    # The native exporter handles the managed views and their classification overrides.
    # new and new_repeat are also directly addressable in the Web application.
    direct = 0
    for name in ("new", "new_repeat"):
        folder = root / name
        if name == "new_repeat" and not os.path.lexists(folder):
            continue
        source = folder.resolve(strict=True) if name == "new" else real_dir(folder)
        for p in tree(source):
            if p.name in NODE_FILES or (previews and p.suffix.lower() in PICTURES):
                copy_file(p, output / name / p.relative_to(source))
                direct += p.name == "tags.txt"
    require(direct, "Empty action source")
    # The native exporter has already validated each two-component path.
    for source, dest in action_rows(root):
        src, dst = root / source, output / dest
        require(".." not in Path(dest).parts and ".." not in Path(source).parts
                and len(Path(source).parts) == len(Path(dest).parts) == 2
                and src.parent in (root / "new", root / "legacy")
                and dst.parent.parent == output and dst.is_dir(), f"Invalid view: {dest}")
        # Reuse the copied new metadata rather than re-reading files from the cloud.
        if src.parent.name == "new":
            src = output / source
        for name in ("meta.yaml", "node.yaml"):
            p = src / name
            if p.is_file():
                require(not linked(p), f"Unexpected metadata link: {p}")
                copy_file(p, dst / name)
        if previews:
            for p in src.iterdir():
                if p.suffix.lower() in PICTURES and p.is_file():
                    require(not linked(p), f"Unexpected preview link: {p}")
                    copy_file(p, dst / p.name)
    return direct


def materialize(root, output, previews):
    direct = action_files(root / ACTION, output / ACTION, previews)
    for name in (ARTIST, VIBE, CLOTHING):
        folder = root / name
        for src in tree(folder, image_links=name == CLOTHING):
            rel = src.relative_to(folder)
            if name == VIBE:
                include = src.suffix == ".naiv4vibe"
            elif name == ARTIST:
                include = src.name in NODE_FILES or ("workflows" in rel.parts and src.suffix in {".json", ".py"})
            else:
                include = src.name == "meta.yaml"
            if include or (previews and src.suffix.lower() in PICTURES):
                if linked(src):
                    target = src.resolve(strict=True)
                    allowed = (root / ACTION, root / ACTION / "new", root / ACTION / "legacy")
                    require(target.suffix.lower() in PICTURES and any(
                        target.is_relative_to(p.resolve()) for p in allowed), f"External preview: {src}")
                copy_file(src, output / name / rel)
    for rel in ("masks.txt", f"{ACTION}/story_control_path.txt", f"{ARTIST}/arist.txt",
                f"{ARTIST}/not_tags_dir_images.txt"):
        if (root / rel).is_file():
            require(not linked(root / rel), f"Unexpected link: {rel}")
            copy_file(root / rel, output / rel)
    count = 0
    for p in tree(output):
        require(p.suffix.lower() != ".lnk", f"Shortcut in export: {p}")
        count += 1
    return dict(direct_actions=direct, files=count, clothing=check_clothing(output / CLOTHING),
                artist=assets(output, "artist"), vibe=assets(output, "vibe"))
