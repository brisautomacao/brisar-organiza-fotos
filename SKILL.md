---
name: brisar-organiza-fotos
description: |
  Sorts a photo and video library into themed folders by copying (never moving) into
  "Fotos organizadas", using the layered pipeline in tools/organizar-fotos (deterministic
  steps, optional LLM labelling, and training with human validation). Use when the user asks to
  organize their photos ("organiza minhas fotos", "classifica essa pasta de fotos",
  "organiza as fotos do meu zip", "organize my photos") or to continue an existing organization
  (a folder named organizar-fotos already exists next to the photos).
---

# brisar-organiza-fotos

A pipeline in code, split into layers. You drive the steps and stop whenever a human decision is
needed. The logic lives in the code, not in prompts.

## Where the pipeline lives

`tools/organizar-fotos/` at the repository root. Run every command from that folder, with an
interpreter that has `pillow` and `pillow-heif` installed (see Setup).

If the folder does not exist (wrong checkout, or the branch was not merged yet), tell the user in
one line and ask for the correct path. Do not rewrite the pipeline from scratch.

## Setup (once per machine)

```bash
cd tools/organizar-fotos
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Use `PY=.venv/bin/python` in the commands below. `ffprobe` is optional: without it, videos are
ingested without GPS.

## Rules that do not bend

- Never delete, move or rename original photos or zips. The pipeline only reads and copies.
- Never apply (`aplicar` or `aplicar_organizacao` with `confirmar=true`) before showing the dry run
  and getting an explicit yes from the user.
- Never write a label with `origem=humano` on the user's behalf, unless they dictated the folder.
  Labels written by the agent use `origem=llm`.
- Never fill `pasta_correta` in `validacao.csv` yourself. That human check is what releases
  automatic suggestions.
- Only the LLM labelling sends photos, and only as contact sheets, and only when the user chose it
  (step 2). Every other step runs locally. Never send original files or zips to any service.
- Do not publish the view to a public address (for example, the brisar site) without an explicit yes.

## Autonomous mode (the agent drives the whole flow)

Use this when the person wants to watch their photos get organized, without doing the steps.

1. **Ask once, before anything runs:** "Do you want me to label the photos myself? I will look at
   small contact sheets of your photos, and they go to the model you are using now. Yes or no?"
   - **Yes:** you label in step 4, and the photos are seen by the model.
   - **No:** stop after the contact sheets and ask the person to label them.
   Do not ask again. Do not label without this yes.
2. **Ingest:** `$PY pipeline.py ingerir "FOLDER_OR_ZIP"`.
3. **Contact sheets:** `$PY pipeline.py cartelas "FOLDER_OR_ZIP"`. Then open the live page right
   away (`$PY pipeline.py visao "FOLDER_OR_ZIP"` and `$PY pipeline.py painel "FOLDER_OR_ZIP"`), so
   the person sees the photos fill the folders as the labels come in.
4. **Label (only if the person said yes):** open each sheet in `organizar-fotos/cartelas/`, decide
   a folder for each photo from the folder names the person agreed on, and write a JSON list
   `[{"id": 1, "pasta": "Praia"}, ...]`. Then run `$PY pipeline.py rotular "FOLDER_OR_ZIP" labels.json`.
   Labels from the agent are always `llm`. Never write a `humano` label.
   `rotular` refreshes `visao.json` by itself, so the page updates after each batch of labels.
5. **Train:** `$PY pipeline.py treinar "FOLDER_OR_ZIP"`. It also refreshes the view.
6. **Check the view:** tell the person to look at the page, and say how many photos are in each
   folder now and how many are still waiting. Repeat steps 4 and 5 in batches while the person
   wants to keep going.
7. **Dry run:** `$PY pipeline.py aplicar "FOLDER_OR_ZIP" --simular`. Show the counts per folder.
8. **Copy only after an explicit yes.** Never run `aplicar` without `--simular` on your own.
   Never fill `pasta_correta` in `validacao.csv`.
   If the person prefers not to copy anything, offer the catalog instead (see "The catalog").

The page reads only files on this computer. The photos are not uploaded anywhere by these steps.
Step 4 is the only one that sends photos (as contact sheets) to a model, and only after the yes.

## Quick start

1. Ask where the photos are (see step 0). If `organizar-fotos/fotos.csv` already exists next to the
   photos, the folder was started before: continue from the first step still missing. Otherwise run
   `ingerir`.
2. Draw the contact sheets, have the user (or, if they asked for it, the LLM layer) label them.
3. Train, validate with the user, and evaluate.
4. Dry run the copy, show the counts, and copy only after the user says yes.

## Flow

**0. Where are the photos.** Unless the message already says, ask how the photos come:

- **A folder** with the photos (sub-folders are fine). Give the path.
- **A `.zip`**, for example a Google Takeout export. Give the path to the zip. If the export is
  split into several zips, put all of them in one folder and give that folder's path.

Either way, originals are never changed. A zip is extracted next to itself into `<name>-extraido/`,
and only photos and videos are extracted. The original zip is not changed.

**1. Ingest (deterministic).** Pass the folder or the zip path. The step detects which one it is.

```bash
$PY pipeline.py ingerir "FOLDER_OR_ZIP"
```

Show the summary: photos read, exact duplicates, near duplicates, photos with GPS, day-and-place
groups, videos. Ingestion is idempotent: photo ids and existing labels are kept on a re-run.

**2. Contact sheets (deterministic).**

```bash
$PY pipeline.py cartelas "FOLDER_OR_ZIP"
```

Say where the sheets are (`organizar-fotos/cartelas/`, next to the photo folder) and how many
photos still need a label. Ask who labels them: the user, looking at the sheets, or the agent (the
`llm` layer, only if the user asks). Do not label on your own without that choice.

**3. Labels.** Labels live in `organizar-fotos/classificacao.csv`, with columns
`id,pasta,tags,origem,confianca`. Use the folder names the user chose. Do not invent folders.
Automation never overwrites a `humano` row.

The easiest way for the person to label is the quiz page. It shows a thumbnail of each photo. The
person taps a folder button (or creates a new folder with one tap) and then taps the photos of that
folder; each photo is saved at once as `humano`, and the view refreshes:

```bash
$PY pipeline.py quiz "FOLDER_OR_ZIP"
```

Tell the person the page is open (it runs on `127.0.0.1` and is served until they stop it with
Ctrl+C). Labels typed there are the person's own, so `origem=humano` is correct for them.

**4. Train (training).**

```bash
$PY pipeline.py treinar "FOLDER_OR_ZIP"
```

Report how many automatic suggestions were made and how many photos went to the human queue
(`fila_humana.csv`). If the run made no suggestions, say so: with few labels, propagation has
nothing to copy from. That is not an error. If `validacao.csv` has a sample, ask the user to fill
its `pasta_correta` column.

**5. Evaluate (training).** Only once the user has filled in the sample.

```bash
$PY pipeline.py avaliar "FOLDER_OR_ZIP"
```

Show the cumulative accuracy and whether suggestions are released (the last row of `metricas.csv`
decides). Repeat step 4 for the next round. The release bar is 95% accuracy with at least 30
validated samples.

Optional, when the user wants to tune the thresholds on their own labels:

```bash
$PY pipeline.py calibrar "FOLDER_OR_ZIP" --meta 0.95
```

This sweeps the distance, neighbour and consensus settings by leave-one-out and prints the best
ones. It does not change any setting by itself.

**6. Apply (deterministic).** Always dry run first.

```bash
$PY pipeline.py aplicar "FOLDER_OR_ZIP" --simular
```

Show the count per folder. After an explicit yes:

```bash
$PY pipeline.py aplicar "FOLDER_OR_ZIP"
```

Options: `--por-ano`, `--por-mes`, `--por-lugar` (subfolders by year, month or day-and-place).
When done, say where "Fotos organizadas" is and that the originals were not touched.
If the person prefers not to copy anything, offer the catalog instead (section below).

## The catalog (the map, instead of moving files)

Some people prefer the map to the copy. `catalogo` writes one file, `organizar-fotos/catalogo.json`,
describing the whole collection without touching anything:

```bash
$PY pipeline.py catalogo "FOLDER_OR_ZIP"
```

One entry per photo and video: where the file is (`arquivo`, relative to `base`), where it would
go (`pasta`, the same plan `aplicar` copies), who decided the label (`origem_do_rotulo`), and the
metadata (date, city, country, camera, size, GPS, day-and-place group, duplicates, thumbnail
path). Schema `brisar-catalogo/1`. It is derived data: refreshed together with `visao.json`, and
can be regenerated at any time.

Hand the file to the person (one small JSON, ~0.1 MB per hundred photos). They can give it to
their own AI (ChatGPT, Claude) and reason about the collection with no file moved. If the person
only wants the map, stop here: skip the copy step entirely.

After `treinar`, `avaliar` or `aplicar --simular`, show the user the organization as a view. Always
include the text summary, because it is the real result.

First export the data (deterministic, offline):

```bash
$PY pipeline.py visao "FOLDER_OR_ZIP"
```

This writes `organizar-fotos/visao.json`, with the same folder plan that `aplicar` would copy.

The view is the Brisar page (`visual/orbitas.html`, the same page the Brisar site serves at
`/fotos/organizar`). It carries the `@brisar.ai` watermark. Do not remove or hide the watermark, and
do not fork the page into another design.

Then show the view, using the first option the client supports:

1. **Artifact or widget.** If the agent can show rendered HTML (for example a chat app with an artifact pane),
   publish or render `visual/orbitas.html` (in the repo) inline. Artifacts are private by default;
   do not change sharing without asking. The page starts with sample data: tell the user to click
   "Carregar visao.json" and pick `organizar-fotos/visao.json`. The page cannot read local files by
   itself, so the user must pick the file.
2. **Standalone HTML file.** If the client cannot render either, send `visual/orbitas.html` as a
   file, and send `visao.json` next to it. The user opens the page in any browser, then loads
   `visao.json`. Local photos can be picked in the page as thumbnails; they never leave the browser.
3. **Text summary (always).** Show counts per folder, photos waiting for a human, whether
   suggestions are released, and the next step. It works in any chat, including text-only ones.

The view shows only what `visao.json` contains. Suggestions appear as automatic only after
`avaliar` releases them; before that they are not in the export.

## Optional signals (scores)

`pontuar` measures each photo locally: sharpness, whether a face is present and how large, and
whether a licence plate is visible. It writes `organizar-fotos/scores.csv`. It needs two model
files that are not in git. If they are missing, the step stops and tells the user how to copy them
from the drone. Skip it when the user does not need it.

The signals are inputs, not decisions. They do not pick folders. Use them to flag photos for a
human to check, for example a close-up of a person or a plate in view.

## When to stop and ask

- The folder or zip path was not given, or does not exist.
- Who labels the contact sheets (the user or the LLM layer).
- A folder name appears that was not in the labels.
- Before the real `aplicar` (or `confirmar=true`).
- If `avaliar` says NÃO and the user wants to release anyway: explain that release depends on
  accuracy, and do not force it.

## Common errors

- `Falta a biblioteca Pillow`: install with `$PY -m pip install -r requirements.txt`.
- `Zip com caminho suspeito, abortado`: the zip has paths that leave its folder. Do not extract it
  by hand. Tell the user the zip was refused and why.
- No ffprobe: videos are ingested without GPS. Warn, do not block.
- HEIC photo without `pillow-heif`: ingestion warns. Install it and run again.
- `Nada para avaliar`: `validacao.csv` has no filled `pasta_correta` yet. Ask the user to fill it.
