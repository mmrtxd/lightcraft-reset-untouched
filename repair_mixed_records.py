#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 the lightcraft-reset-untouched contributors
"""Undo the first reset_untouched.py's mistake on photos with several develop records.

A Lightroom catalog can hold several develop records for one photo, one marked untouched and
another not. LightCraft's import used the last of them. The first published version of
reset_untouched.py (before the fix) treated a photo as untouched when ANY of its records said
so, and so it also reset photos whose imported settings were real Lightroom edits.

This script puts those photos' settings back from the backup that reset_untouched.py --apply
made (the `<library>.before-reset-<date>` folder). It touches only photos that:
  - have several develop records, one marked untouched, while the imported (last) one is not
  - were reset by the script and not changed since: their history is exactly "Reset"
  - have the same file name in the backup and no history there yet

Everything else stays as it is, including every other photo the reset changed.

Quit LightCraft first, then:
  python3 repair_mixed_records.py --cli path/to/lightcraft-cli --library "<library>" \
      --catalog "<catalog>.lrcat" --backup "<library>.before-reset-<date>"     # dry run
  python3 repair_mixed_records.py ... --apply

--apply first backs up the library's journal again, exactly as reset_untouched.py does.
"""

import argparse
import copy
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reset_untouched import IMPORTED_RECORD, back_up_journal, load_index, open_catalog, run_cli  # noqa: E402

LABEL = "Restore Lightroom settings"


def wrongly_reset_candidates(path):
    """{photo key: file name} for photos with an untouched record whose imported (last) record is not."""
    db = open_catalog(path)
    rows = db.execute(
        f"""SELECT i.id_global, f.idx_filename
            FROM Adobe_images i
            JOIN Adobe_imageDevelopSettings d ON d.image = i.id_local
            LEFT JOIN AgLibraryFile f ON f.id_local = i.rootFile
            WHERE {IMPORTED_RECORD}
              AND d.hasDevelopAdjustmentsEx != -1
              AND EXISTS (SELECT 1 FROM Adobe_imageDevelopSettings o
                          WHERE o.image = d.image AND o.hasDevelopAdjustmentsEx = -1)"""
    ).fetchall()
    db.close()
    return {uuid: name or "" for uuid, name in rows if uuid}


def for_merge(develop):
    """Settings JSON a merge sets completely: stored JSON leaves Remove Hot Pixels out when off."""
    s = copy.deepcopy(develop)
    s.setdefault("detail", {}).setdefault("nr_outliers", False)
    return s


def same_look(a, b):
    """Equal settings; a restored mask is marked as being on the photo's frame, which it already was."""
    a, b = copy.deepcopy(a), copy.deepcopy(b)
    for d in (a, b):
        for m in d.get("masks", []):
            m.pop("on_photo", None)
        d.setdefault("detail", {}).setdefault("nr_outliers", False)
    return a == b


def inspect(cli, library, ids):
    return {r["result"]["id"]: r["result"] for r in run_cli(cli, library, [{"command": "photo.inspect", "params": {"id": i}} for i in ids])}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cli", required=True, metavar="PATH", help="the lightcraft-cli binary, built from the same LightCraft version as your app")
    ap.add_argument("--library", required=True, metavar="DIR", help="your LightCraft library folder, the one reset_untouched.py changed")
    ap.add_argument("--catalog", required=True, metavar="FILE", help="the Lightroom catalog file (.lrcat) you passed to reset_untouched.py")
    ap.add_argument("--backup", required=True, metavar="DIR", help="the <library>.before-reset-<date> folder reset_untouched.py --apply made")
    ap.add_argument("--apply", action="store_true", help="restore the photos (default: dry run)")
    args = ap.parse_args()

    for name in ("catalog.snap", "catalog.log"):
        if not os.path.isfile(os.path.join(args.backup, name)):
            sys.exit(f"{args.backup} has no {name}: pass the <library>.before-reset-<date> folder reset_untouched.py printed")

    found = wrongly_reset_candidates(args.catalog)
    index = load_index(args.library)
    candidates = {int(index[u]): name for u, name in found.items() if u in index}
    print(f"catalog: {len(found)} photos with several develop records whose imported one is not marked untouched")
    print(f"  in the library's import index: {len(candidates)}")
    if not candidates:
        print("nothing to repair.")
        return

    ids = sorted(candidates)
    present = {p["id"] for p in run_cli(args.cli, args.library, [{"command": "catalog.query", "params": {"filter": {"only": ids}, "limit": len(ids)}}])[0]["result"]["photos"]}
    ids = [i for i in ids if i in present]
    now = inspect(args.cli, args.library, ids)

    # Read the backup from a copy, so the backup folder itself is never opened by LightCraft.
    view = tempfile.mkdtemp(prefix="lightcraft-backup-view-")
    try:
        for name in ("catalog.snap", "catalog.log"):
            shutil.copy2(os.path.join(args.backup, name), view)
        then = inspect(args.cli, view, ids)
    finally:
        shutil.rmtree(view, ignore_errors=True)

    to_restore, not_reset, changed_since, mismatch, same = [], 0, 0, 0, 0
    for i in ids:
        cur, old = now[i], then.get(i)
        history = cur.get("history") or []
        matches = bool(old) and old.get("file_name") == cur.get("file_name") and not old.get("history")
        if not history:
            not_reset += 1
        elif matches and same_look(cur["develop"], old["develop"]):
            same += 1
        elif history != ["Reset"]:
            changed_since += 1
        elif not matches:
            mismatch += 1
        else:
            to_restore.append(i)
    print(f"  in the library: {len(ids)}")
    print(f"    not reset by the script (nothing to repair): {not_reset}")
    print(f"    skipped, changed in LightCraft after the reset: {changed_since}")
    print(f"    skipped, the backup doesn't match this photo: {mismatch}")
    print(f"    already the same as in the backup (repaired already): {same}")
    print(f"  to restore: {len(to_restore)}")

    if not args.apply:
        print("dry run: nothing changed. Run again with --apply to restore them.")
        return
    if not to_restore:
        return

    backup = back_up_journal(args.library, "before-repair")
    print(f"journal backed up to {backup}")
    steps = []
    for i in to_restore:
        steps.append({"command": "library.select", "params": {"ids": [i]}})
        steps.append({"command": "develop.merge", "params": {"settings": for_merge(then[i]["develop"]), "label": LABEL}})
    run_cli(
        args.cli,
        args.library,
        steps,
        on_failure=f"the repair stopped partway. To undo it, quit LightCraft and copy catalog.snap and catalog.log from {backup} back into the library.",
    )
    after = inspect(args.cli, args.library, to_restore)
    ok = sum(1 for i in to_restore if same_look(after[i]["develop"], then[i]["develop"]))
    print(f"done: {len(to_restore)} photos restored; {ok} match the backup exactly.")
    if ok != len(to_restore):
        differ = [i for i in to_restore if not same_look(after[i]["develop"], then[i]["develop"])]
        print(f"{len(differ)} photos differ from the backup, LightCraft ids: {differ[:20]}", file=sys.stderr)
    print(f"to undo the repair, quit LightCraft and copy catalog.snap and catalog.log from {backup} back into the library.")


if __name__ == "__main__":
    main()
