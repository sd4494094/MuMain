# Prepare a MuEx asset candidate

The offline assembly tool creates a separate `Data/` and `fonts/` tree for evaluating MuEx
resources with the current MuMain client. It copies the original assets, then adds MuMain's
current data definitions, UI themes and fonts. It does not install or launch a client.

```bash
python3 tools/MuEx/assemble_candidate.py \
  --muex /path/to/original/MuEx \
  --output /path/to/new/candidate \
  --prefer-mumain
```

The output directory must not exist and must be outside both inputs. The default MuMain
asset input is this checkout's `src/bin`; use `--mumain-assets` to choose a matching
release's asset directory instead. The original files remain untouched. Candidate files
are independent copies, so editing them does not change either input.

`--prefer-mumain` explicitly selects current MuMain content when both inputs contain the
same asset path with different bytes. Without that choice, a different-content overlap
stops assembly before creating the output. The report preserves both hashes and the
chosen source. Existing output is never merged or overwritten; choose a fresh directory
for another assembly.

Only `Data/` and `fonts/` are imported. Executables, libraries and command-line scripts
are excluded by extension or executable header and reported; symlinks stop assembly.
This is an asset selection rule, not a malware scanner: opaque game resources such as
SWF/GFx remain data inputs for later review, not an assertion that they contain no code.
If a developer checkout contains local asset symlinks, pass `--skip-symlinks` to omit
and report them explicitly; links are never followed or copied. Supply the real matching
assets separately rather than assuming a skipped link supplied its content.
For explicitly reviewed additional assets, use `--supplement-assets /path/to/extra`.
That directory must have its own real `Data/` or `fonts/` tree. The option is repeatable;
each file is copied independently and its source and hash are recorded as `supplement:N`.
Supplements can only add missing paths: an overlap with either input or another supplement
stops assembly before writing, even when the bytes are identical. The same executable and
symlink rules apply. This allows selected local NPC assets without following checkout links.
The tool makes no network requests. MuEx's original launcher, private DLLs and root
configuration are not part of this asset candidate.

For the seven reviewed MuEx models `Data/Item/CustomJewel01.bmd` through
`CustomJewel07.bmd`, assembly writes a MuMain-compatible four-byte model header
when it selects the reviewed MuEx file. The model body is copied byte for byte.
The asset manifest records both the input and output hashes. This conversion
covers model loading. Extended item IDs, server configuration and gameplay
still require matching client and server support.

### Import reviewed item presentation

Pass `--item-presentation /path/to/reviewed-presentation.json` to add display
entries to the output item and model catalogs. Supply a version 1 manifest
reviewed against the asset set used for assembly.

```json
{
  "formatVersion": 1,
  "items": [
    {
      "group": 0,
      "number": 500,
      "name": {"en": "Example blade"},
      "width": 1,
      "height": 3,
      "model": {"file": "Data/Item/Example.bmd", "sha256": "<model SHA-256>"},
      "textures": [
        {"file": "Data/Item/Texture/Example.OZJ", "sha256": "<texture SHA-256>"}
      ],
      "inventory": {"anchor": [0.5, 0.6], "rotation": [270, -10, 0], "scale": 0.0025}
    }
  ]
}
```

List texture files in search order. The assembler derives the ordered folders
from the supplied paths and checks the asset hashes after resolving input
overlaps. A reviewed entry may include a `renderStyle` naming a style
registered by the client. The assembler writes the style to the model catalog.
Groups 0 through 15 require matching base item and model catalogs.
For groups 16 through 31, the assembler creates missing catalogs as
`GroupNN_Extended.json`. Use JSON for extended items in the editor. Legacy
`item.bmd` import preserves existing extended entries and export reports when
the catalog contains extended items. An existing item or model number stops
assembly before output is written. Review actual
client bindings after assembly, especially for models that use textures from
multiple folders. The import covers client presentation. Item availability,
equip requirements and gameplay values come from the server configuration.
Use `"inventory": {"visible": false}` for a reviewed entry whose model is
hidden in inventory previews.

## Check the result

- `asset-manifest.json` records every output file's source path, size and SHA-256.
  MuMain-source rows also identify whether the input path is tracked by Git when the
  input is in a checkout. A recorded commit does not imply local assets match that commit;
  the hashes identify the actual bytes copied.
- `assembly-report.json` lists overlaps, excluded files, root entries not imported,
  missing required assets and work still needing verification.
- `.assembly-incomplete` remains if copying fails. Do not use that directory as a
  finished candidate. Keep it for diagnosis, and choose another fresh output path.

The report's status is **assembled-unverified-candidate**, even if its required-path
check finds no missing files. MuMain JSON definitions do not automatically reproduce
MuEx's item IDs, monster definitions, shop catalogue or protocol extensions. `GameData.rpk`
and OZS resources are copied without decoding by the assembly tool; separate format
investigations may provide additional evidence. Model bodies, animation, texture references,
UI behaviour and server compatibility still require their own checks.

Use a matching client executable and NativeAOT network library, and review connection
configuration separately. Neither runtime binaries nor a server connection are created by
this tool. A missing `Data/Local/ServerList.json`, for example, must be supplied from the
matching current dataset; the tool does not invent a server list.

Run its isolated regression tests without building or starting the game:

```bash
python3 tests/test_muex_assembly.py
```

Keep frozen candidates read-only. Do not use them as writable overlays for unit tests:
tests that prepare or save data need their own disposable directory. The item and monster
test fixtures isolate `MU_DATA_OVERLAY` and restore it afterwards, but this does not establish
that every test fixture in the repository is safe with an inherited overlay. Use a separate
runtime copy with matching code and UI resources for client startup checks, and record any
intentional differences from the frozen manifest.

## Audit resource references before testing a candidate

Run the separate offline audit against a candidate and save its report outside that
directory. Existing report files are not overwritten; choose a fresh output path.

```bash
python3 tools/MuEx/audit_candidate.py \
  --candidate /path/to/candidate \
  --output /path/to/research/candidate-reference-audit.json
python3 tests/test_muex_reference_audit.py
```

The default source contract is this checkout; `--source` selects another matching
MuMain checkout. The report hashes the relevant loader/schema sources, every JSON
definition it reads, and the candidate manifest when present. It does not change
the candidate or either import source, start the game or access a server.

The audit covers the general model replacement table, every immediate lowercase
`.json` file in `Data/Items/Models`, monster/NPC models and part models, declared
texture folders and explicit texture-name overrides, global sound files, monster
sound sets and map-object sound files. It checks item group/number pairs from JSON
contents, named shared models, compiled model and sound lookup names, and monster
sound IDs assigned different files across sets. File numbers do not define those
identities. Map references retain the actual server map/stage values; the audit
does not guess a `WorldN` directory from them.

Interpret resource results as follows:

- `exact`: a nonempty loose file or the requested directory exists as spelled.
- `case_difference`: one unambiguous match exists with different case. MuMain's
  Linux model file shim and audio backend use its case-correcting path resolver.
  Keep this as a spelling difference, not an automatic compatibility failure.
- `missing_loose`: the candidate has no matching loose file/directory. Review
  whether the feature is needed and whether a supported pack/overlay supplies it;
  this tool does not inspect packs or read the user's overlay environment.
- `invalid_path`, `wrong_kind`, `empty_file`, or `ambiguous_case`: investigate the
  referenced path or candidate assembly before client testing. Symlinks are
  reported and never traversed.

This is a bounded file-reference audit, not a replacement for the client's complete
JSON validators. A clean identity check does not prove MuEx/OpenMU ID compatibility.
Existing texture directories do not prove that all BMD mesh textures are present;
model bodies, animations, texture/audio decoding and visual fidelity still need
separate verification. Sound editor folder organization, general sound-event rule
semantics, map lighting and hard-coded map resource loading are outside this audit.
Its status remains `static-reference-audit-only` even if no issue is found.

## Join an existing BMD inventory to model textures

When a separate BMD investigation has already exported `bmd-body-files.jsonl`,
reuse those observations without decrypting models again:

```bash
python3 tools/MuEx/audit_candidate.py \
  --candidate /path/to/candidate \
  --bmd-inventory /path/to/bmd-body-files.jsonl \
  --output /path/to/research/candidate-model-texture-audit.json
python3 tests/test_muex_model_texture_audit.py
```

With `--bmd-inventory`, the chosen output contains a **separate model-texture
audit**, rather than overwriting the earlier reference report. It retains the
definition issues, source hashes, inventory hash and candidate manifest hash.
The input inventory must contain the original full asset path, before/after source
SHA-256 and the successful body's mesh texture-name observations. Duplicate full
paths, changed candidate bytes, incomplete bodies or malformed names stay unknown.
Models are never associated by basename alone. This matters when the candidate's
baseline overlay replaced an original MuEx model.

The join checks direct item definitions, shared item models with their explicit
users, monster/NPC definitions and part models. It applies monster JSON texture
name overrides to the mesh ordinal, checks each declared map texture-folder branch
separately, and translates `.jpg` to `.OZJ` and `.tga` to `.OZT`. An empty folder
list performs no texture loading. Lowercase `hid` names are hidden textures.
`skin`, `hair` and `level` names still follow the normal file lookup; the loader
marks bitmap metadata after attempting to load them.

`loose_reference_present` establishes an unambiguous nonempty file in the declared
folder list, including case correction. It does not establish successful decoding.
`unknown_runtime_fallback_or_pack` means no declared loose path satisfied the
lookup. MuMain can reuse another model's already loaded texture by name or read an
active texture pack, so the offline audit cannot call this a missing runtime
texture. Any `possible_loaded_fallback_paths` are investigation leads only; the
report does not select one or claim that the game loaded it.

Map conditions, part ownership and shared item users remain attached to the source
definition in the report. The audit does not simulate map transitions, slot reuse,
render overrides or load order. General glTF replacements, dynamic character
textures and hard-coded map/effect resource definitions remain separate work.

## Check the restored startup resources

Sparse Git checkouts can omit assets even when the model JSON is present. Check
the candidate against MuMain's actual native/RmlUi font declarations, the tracked
font package, render look files and map-name ornament references:

```bash
python3 tools/MuEx/audit_readiness.py \
  --candidate /path/to/candidate \
  --output /path/to/research/candidate-startup-assets-audit.json
python3 tests/test_muex_readiness_audit.py
```

The font report separates runtime font faces from license/notice packaging files.
The current package has 25 tracked files; the native and RmlUi declarations name
16 distinct font faces. Font presence does not prove glyph coverage or successful
loading. Font package expectations come from the Git tree, so sparse-checkout
omissions remain visible instead of shrinking the expected set to existing files.

The map-name check follows `MapIcons.json` entries through valid `Layout.json`
placements, and RML swirl image references through the `.tga`/`.OZT` file contract.
Missing look documents and malformed JSON are reported. This check covers paths
and bounded document shape; render parameter validation and actual on-screen
appearance still need client verification.

After restoring omitted baseline directories, create a new candidate rather than
merging into an existing one. Compare its manifest and overlap report with the
previous candidate: newly restored data can increase overlaps, and local untracked
assets may have disappeared independently of the Git commit. Review each such
change; using MuMain's overlay does not establish MuEx visual equivalence.

## Prepare the cash shop catalog

MuEx's `InGameShopCategory.txt`, `InGameShopPackage.txt` and
`InGameShopProduct.txt` are custom tables. Copying or renaming them to the
standard `IBSCategory.txt`, `IBSPackage.txt` and `IBSProduct.txt` does not make
them compatible. The inspected MuEx tables contain 3, 4 and 15 fields per row;
MuMain reads 7 category fields, 27 package fields and 17 product fields. Package
rows may omit the last three cash options, which retain their existing zero
defaults; at least the first 24 fields are required.

Use a verified catalog whose version and package/product/price sequence numbers
match the server configuration. OpenMU's default Season 6 catalog version is
`512.2012.084`; the inspected MuEx resources do not contain it. Do not change the
server version to a custom folder name merely to make the files load, and do not
infer currency, prices or deliverable items from custom text or hexadecimal blobs.

A package whose preview item is `65535` has no item preview. The client keeps the
package card and its server-defined actions, and leaves its model area empty.
Preview item numbers outside the item table are not drawn.

Player builds do not display cash-shop package/product diagnostics or script/banner
version labels. They remain available in builds with `ENABLE_CONTROL_SOCKET=ON`.

Long Chinese gift messages wrap in both themes. If the message exceeds the
dialog's text area, use the mouse wheel over the text to read the rest.

For a local catalog with a truncated row, an unreadable row or an empty required
table, loading fails and clears the catalog loaded in memory. The original local
files remain available for correction; replace them with a matching catalog and
retry. Blank lines are ignored. This is a structural check: loading successfully
does not validate prices, sale permissions, item support or server compatibility.
Download failures keep their existing cleanup behavior.

After the data agrees on both sides, check the displayed name, currency, quantity
and price, refusal conditions, purchase, gift and storage withdrawal with isolated
test accounts. Parser tests alone are not evidence that these transactions work
in a running client.

## Preserve the original quest tables and Chinese text

The default assembly still selects the matching MuMain baseline on overlaps. To evaluate
all of MuEx's original NPC dialogue and quest steps, explicitly opt into the quest importer:

```bash
python3 tools/MuEx/assemble_candidate.py \
  --muex /path/to/original/MuEx \
  --mumain-assets /path/to/frozen/baseline \
  --output /path/to/new/candidate \
  --prefer-mumain --muex-quest-encoding gb18030 --quest-language Eng
python3 tests/test_muex_quest_import.py
```

`--muex-quest-encoding` requires an explicit `gb18030`, `cp936`, or `utf-8` source
encoding. Choose it from the source data; the tool neither detects nor silently repairs
encoding. It preserves `NPCDialogue.bmd` and `QuestProgress.bmd` byte for byte, and converts
`QuestWords.bmd` into UTF-8 at both `Data/Local/QuestWords.bmd` and the selected legacy
language path (for example `Data/Local/Eng/QuestWords_eng.bmd`). The legacy table language
must match the client's configuration; it is separate from the RmlUi locale.

Malformed/truncated records, duplicate IDs, missing text references, invalid text terminators,
wrong encodings and converted strings exceeding the client's 1024-byte limit stop assembly.
Conversion is validated before the output is created. A later I/O failure retains
`.assembly-incomplete`; keep the failed output and use a fresh path after correcting the
cause. `quest-import-report.json` records every input hash, original text offset and length,
converted length, record counts and replaced baseline assets. The asset manifest distinguishes
transformed output hashes from original source hashes. Other baseline assets are selected by
the usual assembly policy. Neither original files nor an existing candidate are overwritten.

For only the four converted resource files and their report, use:

```bash
python3 tools/MuEx/import_quest_tables.py \
  --muex /path/to/original/MuEx --output /path/to/new/quest-resources \
  --source-encoding gb18030 --language Eng
```

The standalone exporter also refuses existing output and input/output overlap, and retains
`.quest-import-incomplete` if writing fails. Source symlinks and ambiguous filename case are
rejected. These are offline tools: they do not execute MuEx, access a server, infer rewards,
or create missing quest/NPC/map/gameplay configuration. Extra table records are declarations;
using them in a playable client still requires matching authoritative OpenMU rules and runtime
validation. Keep both the baseline and converted candidate as separate evaluation inputs.

## Empty map model placeholders

Some imported maps contain a 42-byte BMD carrier with a zero version, an empty
name, and zero mesh, bone and action counts. MuMain accepts only this exact
empty format as a loaded model with no geometry. Other version-zero contents,
truncated carriers and missing model files still fail to load.

This support does not restore missing scenery. Keep the original files and
check the map's object placements and rendered scene separately. In the examined
MuEx Devias package, Object25, Object27, Object33 and Object90 are identical empty
carriers and have no placements in its EncTerrain3.obj.

