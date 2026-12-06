#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 the lightcraft-reset-untouched contributors
"""Give back the crop that reset_untouched.py took from photos Lightroom marks untouched.

Lightroom doesn't count a crop as a develop adjustment, so a cropped photo can be marked
untouched (hasDevelopAdjustmentsEx = -1). reset_untouched.py before this fix ran Reset Edits on
such photos, which also resets the crop.

This script puts the crop, and only the crop, back from the backup that reset_untouched.py
--apply made (the `<library>.before-reset-<date>` folder). It touches only photos that:
  - Lightroom marks untouched in their imported (last) develop record, with a crop
  - were reset by the script and not changed since: their history is exactly "Reset"
  - have the same file name in the backup, no history there yet and a crop there

Everything else stays as it is.

Quit LightCraft first, then:
  python3 repair_crops.py --cli path/to/lightcraft-cli --library "<library>" \
      --catalog "<catalog>.lrcat" --backup "<library>.before-reset-<date>"     # dry run
  python3 repair_crops.py ... --apply

--apply first backs up the library's journal again, exactly as reset_untouched.py does.
"""

import argparse
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reset_untouched import (  # noqa: E402
    back_up_journal,
    crop_geometry,
    is_cropped,
    load_index,
    restore_crop_steps,
    run_cli,
    untouched_from_catalog,
)


def inspect(cli, library, ids):
    return {r["result"]["id"]: r["result"] for r in run_cli(cli, library, [{"command": "photo.inspect", "params": {"id": i}} for i in ids])}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cli", required=True, metavar="PATH", help="the lightcraft-cli binary, built from the same LightCraft version as your app")
    ap.add_argument("--library", required=True, metavar="DIR", help="your LightCraft library folder, the one reset_untouched.py changed")
    ap.add_argument("--catalog", required=True, metavar="FILE", help="the Lightroom catalog file (.lrcat) you passed to reset_untouched.py")
    ap.add_argument("--backup", required=True, metavar="DIR", help="the <library>.before-reset-<date> folder reset_untouched.py --apply made")
    ap.add_argument("--apply", action="store_true", help="restore the crops (default: dry run)")
    args = ap.parse_args()

    for name in ("catalog.snap", "catalog.log"):
        if not os.path.isfile(os.path.join(args.backup, name)):
            sys.exit(f"{args.backup} has no {name}: pass the <library>.before-reset-<date> folder reset_untouched.py printed")

    untouched = untouched_from_catalog(args.catalog)
    index = load_index(args.library)
    candidates = {int(index[u]): name for u, name in untouched.items() if u in index}
    print(f"catalog: {len(untouched)} photos Lightroom marks untouched; in the library's import index: {len(candidates)}")
    if not candidates:
        print("nothing to repair.")
        return

    ids = sorted(candidates)
    present = {p["id"] for p in run_cli(args.cli, args.library, [{"command": "catalog.query", "params": {"filter": {"only": ids}, "limit": len(ids)}}])[0]["result"]["photos"]}
    ids = [i for i in ids if i in present]
    now = inspect(args.cli, args.library, ids)
    reset = [i for i in ids if (now[i].get("history") or []) == ["Reset"]]

    # Read the backup from a copy, so the backup folder itself is never opened by LightCraft.
    view = tempfile.mkdtemp(prefix="lightcraft-backup-view-")
    try:
        for name in ("catalog.snap", "catalog.log"):
            shutil.copy2(os.path.join(args.backup, name), view)
        then = inspect(args.cli, view, reset)
    finally:
        shutil.rmtree(view, ignore_errors=True)

    crops, uncropped, mismatch, has_crop = {}, 0, 0, 0
    for i in reset:
        cur, old = now[i], then.get(i)
        if not old or old.get("file_name") != cur.get("file_name") or old.get("history"):
            mismatch += 1
        elif not is_cropped(old.get("develop")):
            uncropped += 1
        elif is_cropped(cur.get("develop")):
            has_crop += 1
        else:
            crops[i] = crop_geometry(old["develop"])
    print(f"  in the library: {len(ids)}; reset by the script and unchanged since: {len(reset)}")
    print(f"    not cropped before the reset (nothing to repair): {uncropped}")
    print(f"    cropped already: {has_crop}")
    print(f"    skipped, the backup doesn't match this photo: {mismatch}")
    print(f"  crops to restore: {len(crops)}")

    if not args.apply:
        print("dry run: nothing changed. Run again with --apply to restore them.")
        return
    if not crops:
        return

    backup = back_up_journal(args.library, "before-crop-repair")
    print(f"journal backed up to {backup}")
    run_cli(
        args.cli,
        args.library,
        restore_crop_steps(crops),
        on_failure=f"the repair stopped partway. To undo it, quit LightCraft and copy catalog.snap and catalog.log from {backup} back into the library.",
    )
    after = inspect(args.cli, args.library, list(crops))
    ok = sum(1 for i, g in crops.items() if crop_geometry(after[i].get("develop")) == g)
    print(f"done: {len(crops)} crops restored; {ok} match the backup exactly.")
    if ok != len(crops):
        print(f"crop differs on LightCraft ids: {[i for i, g in crops.items() if crop_geometry(after[i].get('develop')) != g][:20]}", file=sys.stderr)
    print(f"to undo the repair, quit LightCraft and copy catalog.snap and catalog.log from {backup} back into the library.")


if __name__ == "__main__":
    main()
