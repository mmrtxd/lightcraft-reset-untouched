#!/usr/bin/env python3
"""Reset photos that Lightroom marked untouched back to their import look in LightCraft.

Lightroom marks a photo whose develop settings are only its defaults with
Adobe_imageDevelopSettings.hasDevelopAdjustmentsEx = -1. LightCraft imports before
that flag was read mapped those defaults (an old-process curve, Sharpness 25...) as an
edit. This script finds those photos and runs LightCraft's own "Reset Edits"
(`develop.reset`) on them with `lightcraft-cli run --library`, headless, so every
change goes through the engine and the library journal.

Photos are matched through the library's Interop/lightroom-index.json, the map
LightCraft writes at import from each Lightroom photo's id to its LightCraft photo.

Skipped, and counted in the report:
  - photos already at their import look (nothing to do)
  - photos with any edit history in LightCraft (edited after the import), unless
    --include-edited-in-lightcraft
  - photos whose edit time is later than the catalog import, unless
    --include-edited-in-lightcraft. The import time is the `imported` time most of the
    catalog's photos share; it is compared as LightCraft writes it, unconverted. If the
    photos show several import times, the script stops and lists them: pass the right one
    with --import-time.
  - photos whose file name differs from the catalog's (the index no longer fits)
  - photos in Recently Deleted or no longer in the library

Quit LightCraft first (the library is locked while it is open), then:
  python3 reset_untouched.py --cli path/to/lightcraft-cli --library ~/Pictures/LightCraft \
      --catalog "Lightroom Catalog.lrcat"            # dry run: changes nothing
  python3 reset_untouched.py ... --apply              # backs up the journal, then resets

--apply first copies the library's catalog.snap and catalog.log to a folder next to
the library (printed at the end). To undo, with LightCraft closed, copy both files back.
"""

import argparse
import collections
import datetime
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.parse


def run_cli(cli, library, steps):
    """Run `steps` ({"command", "params"}) in one headless session; yield each reply line."""
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
        for step in steps:
            f.write(json.dumps(step) + "\n")
        script = f.name
    try:
        proc = subprocess.Popen(
            [cli, "run", "--library", library, "--script", script],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        for line in proc.stdout:
            if line.startswith("{"):
                yield json.loads(line)
        err = proc.stderr.read()
        if proc.wait() != 0:
            sys.exit(f"lightcraft-cli failed: {err.strip()}")
    finally:
        os.unlink(script)


def untouched_from_catalog(path):
    """{photo key: file name} for every image whose develop settings Lightroom marks untouched."""
    uri = "file:" + urllib.parse.quote(os.path.abspath(path)) + "?mode=ro&immutable=1"
    db = sqlite3.connect(uri, uri=True)
    rows = db.execute(
        """SELECT i.id_global, f.idx_filename
           FROM Adobe_images i
           JOIN Adobe_imageDevelopSettings d ON d.image = i.id_local
           LEFT JOIN AgLibraryFile f ON f.id_local = i.rootFile
           WHERE d.hasDevelopAdjustmentsEx = -1"""
    ).fetchall()
    db.close()
    return {uuid: name or "" for uuid, name in rows if uuid}


def load_index(library):
    path = os.path.join(library, "Interop", "lightroom-index.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f).get("photos", {})
    except FileNotFoundError:
        sys.exit(f"no Lightroom import index at {path}: is --library the LightCraft library the catalog was imported into?")


def back_up_journal(library):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    lib = os.path.abspath(library).rstrip(os.sep)
    dest = f"{lib}.before-reset-{stamp}"
    os.makedirs(dest)
    for name in ("catalog.snap", "catalog.log"):
        src = os.path.join(lib, name)
        if os.path.exists(src):
            shutil.copy2(src, dest)
    return dest


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cli", required=True, metavar="PATH", help="the lightcraft-cli binary, built from the same LightCraft version as your app")
    ap.add_argument("--library", required=True, metavar="DIR", help="your LightCraft library folder, the one the catalog was imported into (it holds catalog.snap and Interop/lightroom-index.json)")
    ap.add_argument("--catalog", required=True, metavar="FILE", help="the Lightroom catalog file (.lrcat) you imported into that library; opened read-only")
    ap.add_argument("--apply", action="store_true", help="reset the photos (default: dry run)")
    ap.add_argument("--batch", type=int, default=500, metavar="N", help="photos per Reset Edits command (default 500)")
    ap.add_argument("--include-edited-in-lightcraft", action="store_true", help="also reset photos edited in LightCraft after the import (their edits are lost)")
    ap.add_argument("--import-time", metavar="TIME", help="when the catalog was imported, as the script prints it (e.g. 2026-12-03T06:47:31); found on its own when omitted")
    args = ap.parse_args()

    untouched = untouched_from_catalog(args.catalog)
    index = load_index(args.library)
    print(f"catalog: {len(untouched)} photos Lightroom marks untouched")

    candidates = {}  # LightCraft id -> catalog file name
    for uuid, name in untouched.items():
        if uuid in index:
            candidates[int(index[uuid])] = name
    print(f"  in the library's import index: {len(candidates)} (not imported: {len(untouched) - len(candidates)})")
    if not candidates:
        return

    # Pass 1 (read only): every photo the catalog import made or matched that is still in the
    # library, which candidates count as edited, and each photo's times and history.
    all_ids = sorted({int(v) for v in index.values()})
    ids = sorted(candidates)
    replies = list(
        run_cli(
            args.cli,
            args.library,
            [
                {"command": "catalog.query", "params": {"filter": {"only": all_ids}, "limit": len(all_ids)}},
                {"command": "catalog.query", "params": {"filter": {"only": ids, "edited": True}, "limit": len(ids)}},
            ],
        )
    )
    in_library = [p["id"] for p in replies[0]["result"]["photos"]]
    edited_ids = [p["id"] for p in replies[1]["result"]["photos"]]
    present = sum(1 for i in in_library if i in candidates)
    print(f"  in the library: {present} (gone or in Recently Deleted: {len(candidates) - present})")
    print(f"  already at their import look: {present - len(edited_ids)}")
    print(f"  counted as edited: {len(edited_ids)}")

    inspect = [{"command": "photo.inspect", "params": {"id": i}} for i in in_library]
    # (a list: the CLI must have exited, releasing the library, before the next pass)
    photos = {i: reply["result"] for i, reply in zip(in_library, list(run_cli(args.cli, args.library, inspect)))}

    # When the catalog was imported: the catalog import stamps every photo it adds with that moment
    # (`imported`) and every photo it maps settings onto with the same moment (`edited`); a plain
    # file import leaves `edited` empty. Times are compared as LightCraft writes them, unconverted.
    import_time = None
    if not args.include_edited_in_lightcraft:
        if args.import_time:
            import_time = args.import_time
        else:
            counts = collections.Counter(p.get("imported") for p in photos.values() if p.get("imported"))
            floor = max(1, len(photos) // 100)
            times = [t for t, n in counts.most_common() if n >= floor]
            if len(times) != 1:
                print("the catalog's photos were added to the library at several times:", file=sys.stderr)
                for t, n in counts.most_common(10):
                    print(f"  {t}  {n} photo{'s' if n != 1 else ''}", file=sys.stderr)
                sys.exit("run again with --import-time set to the time of the Lightroom catalog import")
            import_time = times[0]
        stamped = sum(1 for p in photos.values() if p.get("edited") == import_time)
        print(f"  catalog imported at: {import_time} (the import's own time on {stamped} photos)")
        if stamped == 0:
            print("no photo carries that time from the catalog import, so it may be the time of an earlier file import.", file=sys.stderr)
            print("most common edit times of the catalog's photos:", file=sys.stderr)
            for t, n in collections.Counter(p.get("edited") for p in photos.values() if p.get("edited")).most_common(5):
                print(f"  {t}  {n} photo{'s' if n != 1 else ''}", file=sys.stderr)
            sys.exit("run again with --import-time set to the time of the Lightroom catalog import")

    to_reset, edited_here, edited_later, name_mismatch = [], 0, 0, 0
    for lc_id in edited_ids:
        photo = photos[lc_id]
        expected = candidates[lc_id]
        if expected and photo.get("file_name", "").lower() != expected.lower():
            name_mismatch += 1
        elif photo.get("history") and not args.include_edited_in_lightcraft:
            edited_here += 1
        elif import_time and (photo.get("edited") or "") > import_time:
            edited_later += 1
        else:
            to_reset.append(lc_id)
    print(f"    skipped, edited in LightCraft since the import (history): {edited_here}")
    print(f"    skipped, changed after the catalog import (edit time): {edited_later}")
    print(f"    skipped, file name doesn't match the catalog: {name_mismatch}")
    print(f"  to reset: {len(to_reset)}")

    if not args.apply:
        print("dry run: nothing changed. Run again with --apply to reset them.")
        return
    if not to_reset:
        return

    backup = back_up_journal(args.library)
    print(f"journal backed up to {backup}")
    # Pass 2: Reset Edits is only enabled with a selection; select each batch, then reset it.
    steps = []
    for i in range(0, len(to_reset), args.batch):
        batch = to_reset[i : i + args.batch]
        steps.append({"command": "library.select", "params": {"ids": batch}})
        steps.append({"command": "develop.reset", "params": {"ids": batch}})
    for _ in run_cli(args.cli, args.library, steps):
        pass
    print(f"done: {len(to_reset)} photos reset.")
    print(f"to undo, quit LightCraft and copy catalog.snap and catalog.log from {backup} back into the library.")


if __name__ == "__main__":
    main()
