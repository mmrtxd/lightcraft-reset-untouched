# lightcraft-reset-untouched

Fixes LightCraft libraries imported from a Lightroom Classic catalog in which photos you never
edited in Lightroom show up as **edited**.

## The problem

Lightroom Classic stores develop settings for every photo, including ones you never touched. It
marks those untouched photos in its catalog (`hasDevelopAdjustmentsEx = -1`). Earlier LightCraft
releases didn't read that mark. Their catalog import treated Lightroom's defaults as your edits,
for example an older process version's "Medium Contrast" tone curve or Sharpness 25.

In a library imported that way:

- Most photos count as edited, though you never edited them.
- They look slightly different from a plain import.
- Building previews takes far longer, because an edited raw needs a full decode instead of its
  embedded preview. On a library of about 40,000 photos this took days.

A LightCraft fix that reads the mark at import is in
[storytold/lightcraft#5062](https://github.com/storytold/lightcraft/pull/5062). It changes future
imports only. This script corrects photos that are already in your library.

## What the script does

In short, it finds every photo that Lightroom marked as untouched and that you haven't changed in
LightCraft since the import, and runs LightCraft's **Reset Edits** on it. Step by step:

1. **It reads your Lightroom catalog.** It opens the `.lrcat` file **read-only** and lists every
   photo Lightroom marks as untouched. Nothing in the catalog is changed. A catalog can hold
   several develop records for one photo, and they can disagree. LightCraft's import used the
   last one, so the script decides by that record too.
2. **It finds those photos in your LightCraft library.** At import, LightCraft saved a map from
   each Lightroom photo to its LightCraft photo (`Interop/lightroom-index.json` in the library).
   The script uses that map, so it matches photos by Lightroom's own photo IDs, not by guessing
   from file names.
3. **It checks each photo.** It looks up each photo in the library and skips:
   - photos already at their import look, which need nothing
   - photos you've edited in LightCraft since the import. Two checks find them: the photo has
     edit history in LightCraft, or its edit time is later than the catalog import. Either one
     is enough to skip it.
   - photos whose file name doesn't match the catalog's, where the map no longer fits
   - photos in Recently Deleted or no longer in the library

   Photos you edited in Lightroom aren't marked untouched, so the script never looks at them.
4. **It reports what it found.** Without `--apply`, that's all it does: a dry run that changes
   nothing.
5. **With `--apply`, it resets the remaining photos.** First it backs up the library's journal
   (see [Undo](#undo)). Then it runs LightCraft's own Reset Edits on the photos, and each one
   returns to the look a plain import gives it.
6. **It puts crops back.** Lightroom doesn't count a crop as a develop adjustment, so a cropped
   photo can still be marked untouched. Reset Edits resets the crop too, so the script gives each
   photo that was cropped before the reset its crop back, and only its crop, as a separate
   "Restore Lightroom crop" step. It then checks each crop against the one the photo had.

The script doesn't change any files itself. It works through `lightcraft-cli`, LightCraft's
command-line tool, so every change goes through LightCraft's engine and its library journal, just
as if you'd chosen Reset Edits in the app. It doesn't compare individual settings: whatever
Lightroom marks untouched and you haven't changed in LightCraft since is reset.

## If you ran the first version

The first published version of `reset_untouched.py` (commit `279d915`) had a bug. When a photo had
several develop records in the catalog, it treated the photo as untouched if *any* record said so,
even though LightCraft had imported the last record, which held real Lightroom edits. Such photos
were reset and lost their imported Lightroom settings. In the catalog this was tested with, that
was 21 of about 40,000 photos. All other photos were handled correctly.

`repair_mixed_records.py` puts those photos' settings back from the backup the reset made:

```
python3 repair_mixed_records.py \
  --cli path/to/lightcraft-cli \
  --library "/path/to/your/LightCraft Library" \
  --catalog "/path/to/Lightroom Catalog.lrcat" \
  --backup "/path/to/your/LightCraft Library.before-reset-<date>"
```

It takes the same `--cli`, `--library` and `--catalog` as the reset, plus `--backup`: the
`<library>.before-reset-<date>` folder the reset printed. If you ran the reset more than once, use
the first one's backup. The repair only reads the backup, from a temporary copy.

It restores only photos that:

- have several develop records, where the one LightCraft imported isn't marked untouched
- were reset by the script and haven't been changed since (their history is exactly "Reset")
- have the same file name in the backup and no history there yet

Without `--apply` it only reports. With `--apply` it backs up the journal again, to
`<library>.before-repair-<date>`, restores the photos with LightCraft's own Apply Settings command,
and then checks each one against the backup.

## If you ran it before crops were kept

Versions up to commit `bad0199` reset cropped photos that Lightroom marks untouched along with
everything else, so those photos lost their crop. In the catalog this was tested with, that was
128 of about 40,000 photos.

`repair_crops.py` puts the crops back from the backup the reset made. It takes the same arguments
as `repair_mixed_records.py`:

```
python3 repair_crops.py \
  --cli path/to/lightcraft-cli \
  --library "/path/to/your/LightCraft Library" \
  --catalog "/path/to/Lightroom Catalog.lrcat" \
  --backup "/path/to/your/LightCraft Library.before-reset-<date>"
```

It restores only the crop of photos that:

- Lightroom marks untouched
- were reset by the script and haven't been changed since (their history is exactly "Reset")
- have the same file name in the backup, no history there yet, and a crop there

Without `--apply` it only reports. With `--apply` it backs up the journal again, to
`<library>.before-crop-repair-<date>`, restores the crops, and then checks each one against the
backup. The two repairs touch different photos, so their order doesn't matter.

## Requirements

- Python 3.9 or later. Only the standard library is used.
- `lightcraft-cli` from the **same LightCraft version** as the app you use. To build it from a
  LightCraft checkout:
  ```
  cargo build --release -p lightcraft-cli
  ```
  The binary is then at `target/release/lightcraft-cli`.
- Your LightCraft library and the Lightroom catalog you imported into it. See
  [Command-line arguments](#command-line-arguments).

Tested on Linux and macOS (Apple silicon). It should also run on Windows, but that hasn't been
tested.

## Usage

**Quit LightCraft first.** The library is locked while the app has it open.

Do a dry run first. It changes nothing and prints what it would do:

```
python3 reset_untouched.py \
  --cli path/to/lightcraft-cli \
  --library "/path/to/your/LightCraft Library" \
  --catalog "/path/to/Lightroom Catalog.lrcat"
```

Put paths in quotes: library and catalog names usually contain spaces. You can run the script from
any folder.

Example output:

```
catalog: 40000 photos Lightroom marks untouched
  in the library's import index: 40000 (not imported: 0)
  in the library: 40000 (gone or in Recently Deleted: 0)
  already at their import look: 1000
  counted as edited: 39000
  catalog imported at: 2026-12-03T06:47:31 (the import's own time on 45000 photos)
    skipped, edited in LightCraft since the import (history): 10
    skipped, changed after the catalog import (edit time): 0
    skipped, file name doesn't match the catalog: 0
  to reset: 38990
dry run: nothing changed. Run again with --apply to reset them.
```

If the numbers look right, run the same command again with `--apply` added. It took about 15
seconds for roughly 40,000 photos.

## Command-line arguments

Three arguments are required: where `lightcraft-cli` is, your **LightCraft library folder**, and
the **Lightroom catalog file** you imported into it.

### `--library DIR` (required): your LightCraft library folder

The folder of the LightCraft library the Lightroom catalog was imported into. LightCraft keeps its
data about your photos there: you'll find `catalog.snap`, `catalog.log` and an `Interop` folder
holding `lightroom-index.json`. The script needs that index file and stops with
`no Lightroom import index at …` if it isn't there.

It is **not**:

- the folder with LightCraft's source code, the one you build `lightcraft-cli` in
- your photos' folder
- Lightroom's catalog folder

To find it:

- **In LightCraft:** **File ▸ Open Recent Library** lists each library as "name — folder". The open
  one has a checkmark. The path to pass is the folder followed by the name, for example
  `"/Users/you/Pictures/Lightroom Catalog"`.
- **In a terminal:** `find ~ -path "*/Interop/lightroom-index.json"` lists every library that has
  an import index. Pass the folder above `Interop`. For a library on an external drive, search
  there instead of `~`.

When you import a Lightroom catalog, LightCraft usually suggests a new library named after the
catalog, in the folder of the default library, `~/Pictures/LightCraft Library`.

### `--catalog FILE` (required): the Lightroom catalog you imported

The Lightroom Classic catalog **file**, ending in `.lrcat`, that you imported into the library. The
script reads it to learn which photos Lightroom marks untouched, and opens it read-only.

- Pass the `.lrcat` **file** itself, not the folder it's in and not its `.lrdata` folders.
- A Lightroom backup `.zip` doesn't work directly. Unzip it and pass the `.lrcat` inside.
- A later copy or backup of the **same** catalog works too, because photos are matched by
  Lightroom's own photo IDs, which a copy keeps. Photos added to the catalog after your import show
  up as "not imported" and are left alone.

If you don't remember which catalog you imported, the library's import index recorded its path as
it was at the time:

```
python3 -c "import json; print({k.rsplit(':',1)[0] for k in json.load(open('<library>/Interop/lightroom-index.json'))['collections']})"
```

Replace `<library>` with your library folder. If it prints `set()`, the catalog had no
collections. Look in Lightroom's default folder, `~/Pictures/Lightroom/`.

### `--cli PATH` (required): the `lightcraft-cli` binary

The path to `lightcraft-cli`, for example `~/src/lightcraft/target/release/lightcraft-cli`. Use one
built from the same LightCraft version as your app. See [Requirements](#requirements).

### Optional arguments

| Argument | Meaning |
|---|---|
| `--apply` | Reset the photos. Without it the script only reports what it would do and changes nothing. |
| `--include-edited-in-lightcraft` | Also reset photos you've edited in LightCraft since the import. **Their LightCraft edits are lost.** |
| `--import-time TIME` | When the catalog was imported, exactly as the script prints it, e.g. `2026-12-03T06:47:31`. Only needed when the script asks for it (see below). |
| `--batch N` | Photos per Reset Edits command (default 500). You shouldn't need to change it. |

### When the catalog was imported

To find photos changed after the import, the script needs the moment the catalog was imported. It
gets that from the photos themselves. The catalog import stamps every photo it adds with one
`imported` time, the moment it ran. The script takes the `imported` time most of the catalog's
photos share and prints it as `catalog imported at:`. Photos that were already in the library
before the catalog import keep their older time, so they don't change the result.

The times are compared exactly as LightCraft writes them, with no time zone conversion.

If the photos show several import times, for example because you imported the catalog in more than
one go, the script stops and lists them. Run it again with the right one, for example
`--import-time 2026-12-03T06:47:31`.

## Undo

A headless run's changes don't appear in the app's undo history. So before it changes anything,
`--apply` copies the library's journal (`catalog.snap` and `catalog.log`) to a folder next to the
library, named `<library>.before-reset-<date>`.

To undo, quit LightCraft and copy both files back into the library folder. Once you're happy with
the result, you can delete the backup folder.

To be extra safe, try it on a copy of your library first.

## Troubleshooting

- **`no Lightroom import index at …`**: `--library` doesn't point at the library the catalog was
  imported into. See [`--library`](#--library-dir-required-your-lightcraft-library-folder). If no
  library has the index, it was imported by a LightCraft release that didn't write it, and this
  script can't match its photos.
- **`This library is already open in …`**: quit LightCraft, or the other `lightcraft-cli`, first.
- **`the catalog's photos were added to the library at several times`** or **`no photo carries
  that time from the catalog import`**: the script couldn't tell when the catalog was imported.
  Pick the time from the list it prints and pass it with `--import-time`.
- **`not imported: N` is large**: the catalog has photos added after your import, or it's a
  different catalog.

## Licence

Copyright (C) 2026 the lightcraft-reset-untouched contributors.

Licensed under the [GNU General Public License, version 3](LICENSE) or (at your option) any later
version. Versions published before this change were also available under MIT or Apache-2.0.

## Not affiliated

This is an independent community script. It is not part of LightCraft and is not affiliated with
or endorsed by Adobe. Lightroom is a trademark of Adobe Inc.
