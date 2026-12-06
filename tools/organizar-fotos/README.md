# organizar-fotos

A layered pipeline that sorts a personal photo and video library into themed folders.
It copies, never moves: originals are only read. Every step runs locally except the optional
LLM labelling, the only step that sends photos (as contact sheets) to a model. It is built so that a
human decides first and the system learns from those decisions, instead of trusting a model from
day one.

Status: working and tested end to end on a scratch copy. Calibrated on 712 labelled photos.
The local model layer (`scores/`) is ported from the drone and runs offline. Not yet merged to `main`.

## Why it is built this way

Three constraints shaped the design:

1. **Originals are sacred.** The pipeline reads, hashes and copies. It has no delete or move
   path. Dry run is the default for the copy step.
2. **Models are not trusted by default.** A label only leaves the system when a human has checked
   a sample of automatic suggestions and the measured accuracy clears a bar. Until then, the
   automatic suggestions are ignored.
3. **The LLM is optional and isolated.** Only `llm/` may call a language model. Everything else
   runs without one, so the pipeline keeps working when no model is available.

## Layers

| Layer | Folder | Uses LLM | Uses network | Role |
|---|---|---|---|---|
| Deterministic | `deterministico/` | no | no | read metadata, exact and near duplicates, groups, contact sheets, copy |
| Scores | `scores/` | no | no | local ONNX models for face and plate, plus sharpness (ported from the drone; optional) |
| LLM | `llm/` | yes, optional | yes | visual reading of contact sheets; writes labels with `origem=llm` |
| Training | `treino/` | no | no | propagates human labels to visually similar photos, validates by sample |

Only `llm/` is allowed to import a language-model SDK. Nothing else does.

## Contract between layers

All layers talk through files in the `organizar-fotos/` working folder, which sits next to the
photo folder. No layer imports another layer's internals to pass state.

| File | Written by | Meaning |
|---|---|---|
| `fotos.csv` | ingest | one row per file; `visual` is a 64-bit difference hash in hex |
| `classificacao.csv` | human, llm, or training after validation | final label; `origem` is `humano`, `llm` or `auto` |
| `sugestoes.csv` | training | automatic proposals with `confianca` |
| `fila_humana.csv` | training | photos the training layer could not decide |
| `validacao.csv` | training, filled in by a human | sample to check the proposals |
| `validacao_feitas.csv` | avaliar | archive of checked samples |
| `metricas.csv` | avaliar | cumulative accuracy; the last row decides whether suggestions are released |

Automation never overwrites a `humano` row. Legacy rows without `origem` are read as `llm`.

## Training layers: human first, then validated automation

0. **Seed.** A human, or the LLM layer, labels photos in `classificacao.csv`.
1. **Propagate.** An unlabeled photo gets a proposal if at least 2 of its 3 nearest labeled
   neighbours (within 13 of 64 bits) agree at 80% or more. Proposals never become seeds, so an
   error cannot feed back into the training set.
2. **Validate.** `treinar` writes a random sample of 30 proposals to `validacao.csv`. A human fills
   in `pasta_correta`.
3. **Release.** `avaliar` archives the sample, turns each human correction into a `humano` label
   (which then becomes a seed), and recomputes cumulative accuracy. Proposals are used by
   `aplicar` only when there are at least 30 validated samples with accuracy of 95% or more.
   Otherwise they are ignored.

The thresholds are set in `treino/propaga.py` and `treino/estado.py`.

### Calibration

`treino/calibra.py` runs leave-one-out over the human labels: each labelled photo is hidden in
turn, the others act as seeds, and the same rule from `propaga.py` predicts its folder.

Data: 712 labelled photos across 9 folders. Baseline (always guess the most common folder): 39.6%.

| Setting | Coverage (photos that get a suggestion) | Accuracy on those |
|---|---|---|
| dist 13, k 3, consensus 0.8 (**chosen**) | 19.1% | 95.6% |
| dist 14, k 3, consensus 0.7 to 1.0 | 20.4% | 95.2% |
| dist 12, k 5, consensus 0.6 | 19.7% | 95.0% |

Swept 380 settings (distance 2 to 20 bits, k in 3, 5, 7, 9, consensus 0.6 to 1.0). 237 of them
reached 95% accuracy. Among those, coverage tops out near 20%. The chosen setting leaves a
margin above the 95% bar instead of sitting on its edge.

**What this says:** the 64-bit difference hash is coarse. Most photos that should share a folder
are not close enough in that hash, so propagation can only label about one photo in five with
useful accuracy. Raising coverage needs a better signal (learned embeddings, or the local
model layer), not tuning these thresholds.

## Setup

Tested with Python 3.14 on macOS. Other versions are untested.

```bash
cd tools/organizar-fotos
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Optional: `ffprobe` (from ffmpeg) for video GPS and dates. Without it, videos are still
ingested, just without location.

### Commands

`PATH/TO/PHOTOS` can be a folder or a `.zip` (a folder of zip parts also works). A zip is extracted to a sibling `<name>-extraido/` folder, and the original zip is not changed.

```bash
cd tools/organizar-fotos
PY=.venv/bin/python
$PY pipeline.py ingerir "PATH/TO/PHOTOS"            # deterministic
$PY pipeline.py cartelas "PATH/TO/PHOTOS"           # deterministic
# a human (or the llm layer) fills classificacao.csv
$PY pipeline.py treinar "PATH/TO/PHOTOS"            # training
# a human fills pasta_correta in validacao.csv
$PY pipeline.py avaliar "PATH/TO/PHOTOS"            # training
$PY pipeline.py calibrar "PATH/TO/PHOTOS"           # training, leave-one-out sweep
$PY pipeline.py aplicar "PATH/TO/PHOTOS" --simular  # dry run
$PY pipeline.py aplicar "PATH/TO/PHOTOS"            # copy into "Fotos organizadas"
$PY pipeline.py visao "PATH/TO/PHOTOS"              # write visao.json for the orbit view
$PY pipeline.py pontuar "PATH/TO/PHOTOS"            # optional: scores.csv (needs the models, see below)
```

Regression tests (zip safety, human corrections, release gate). They do not need photos:

```bash
$PY -m pip install -r requirements-dev.txt
$PY -m pytest tests -q
```

### MCP server

`mcp_server.py` exposes the stages as MCP tools, so an agent can drive the same layers:

| Tool | Stage | Notes |
|---|---|---|
| `status` | read | counts, labels by origin, release state, samples waiting for a human |
| `ingerir` | deterministic | reads the folder, writes `fotos.csv` |
| `cartelas_gerar` | deterministic | draws the contact sheets |
| `rotular` | labels | writes labels; `origem` must be `llm`, or `humano` only when a human dictated it |
| `treinar` | training | propagates and builds the validation sample |
| `avaliar` | training | reads the filled sample, recomputes release state |
| `aplicar_organizacao` | deterministic | dry run unless `confirmar=true` |
| `visao_gerar` | deterministic | writes `visao.json`, the data behind `visual/orbitas.html` |
| `pontuar` | scores | sharpness, face and plate per photo into `scores.csv`; resumable; needs the models |

Rules enforced by the server and by the skill: originals are never touched, the copy step is a dry
run by default, and the server never fills in a validation row or a human label on its own.

To register it in a client, copy `mcp.json.example`, replace the two placeholder paths, and merge
it into the client's MCP configuration. It is not enabled for the repository by default.

Note for the MCP client: the server writes protocol messages on stdout only. Pipeline output goes
to stderr. Do not add `print` calls that write to stdout in the server module.

### Skill

`.claude/skills/brisar-organiza-fotos/SKILL.md` drives the flow in the order above and stops at
every human decision: which folder, who labels, validation, and the final copy.

## Decisions worth noting

- **Offline except labelling.** Only the LLM labelling step sends photos, as contact sheets (16
  thumbnails of 300 px per sheet), to the model the client uses. Original files and zips never
  leave the machine. City names come from an offline reverse-geocoding dataset.
- **Stable ids across runs.** Re-ingesting keeps existing ids and labels, so the work can be
  resumed.
- **Groups by day and place.** A new group starts after more than 6 hours or more than 25 km from
  the group's anchor point, using the photo's GPS.
- **Near duplicates** use a 64-bit difference hash within a 15-minute window. Exact duplicates use
  SHA-1.
- **Stdout is protocol.** The MCP server keeps pipeline output off stdout so the stream stays valid.
- **A close-up is a face covering more than 7% of the photo's area.** This is the drone's rule
  (`classifica_midia.py`) and it sets the "retrato" situation. The drone's other rule, the longest
  side over 7%, fires far more often; it is kept only as the `maior_rosto` column.

## Limitations

- Propagation coverage is about 20% with the current signal (see calibration above).
- `scores/` needs two ONNX model files that are not in git (see the Scores section). Without them, `pontuar` stops with the command to copy them from the drone.
- Face and plate scores are not used by any folder decision yet. They only feed `scores.csv`.
- Vector search is brute force. Fine for tens of thousands of photos, not for millions.
- Module docstrings and most code comments are still in Portuguese. Identifiers and user-facing
  messages are Portuguese on purpose, since the people using it are Portuguese speakers. Only
  this README and the skill are in English.
- Keeping this in sync across machines is a git workflow (merge, then pull on each machine),
  not automation.

## Roadmap

1. Use `scores.csv` as an optional input to propagation and to the LLM layer, and measure it with the same leave-one-out harness.
2. Measure a better visual signal (embeddings) against the same leave-one-out harness before
   adopting it.
3. Run the validation loop on a real library end to end and record its accuracy in
   `metricas.csv`.
4. Decide where the pipeline runs long-term, and register the MCP server there.

## History

- `5413b81e` splits the pipeline into layers with the file contract.
- `0eafb664` adds leave-one-out calibration and sets the thresholds.
- `80fc29d3` adds the `brisar-organiza-fotos` skill.
