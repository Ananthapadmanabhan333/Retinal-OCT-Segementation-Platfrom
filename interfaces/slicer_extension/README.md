# RetinaLayerSeg — 3D Slicer extension (software item SI-5)

> **RESEARCH USE ONLY — NOT FOR CLINICAL USE.** No regulatory clearance. Uncertainty maps show
> **model** uncertainty (Monte Carlo dropout), **not clinical certainty**. No uncertainty
> threshold is validated for flagging cases.

A thin client (ADR-0003) for the RLS backend. It talks to the development API slice
(ADR-0017, `services/api`). There is no PyTorch, MONAI or model inside Slicer. All inference
runs on the server.

| Item | Value |
|---|---|
| Tested Slicer release | **3D Slicer 5.12.4** (Windows x64), Slicer Python 3.12.10, numpy 2.4.6 |
| Module | `RetinaLayerSeg` (category *Segmentation*), scripted loadable module |
| Dependencies inside Slicer | none beyond Slicer itself: the client uses only the Python standard library and numpy |
| Server | RLS development API ≥ 0.1.0-dev (`/api/v1`) |

Slicer's bundled Python is **not** the backend environment. Do not `pip install` anything into
Slicer for this module, and do not point Slicer at the project's `.venv`.

## Features

| Panel | What it does |
|---|---|
| Banner | Research-use and model-uncertainty notice, always visible |
| Connection | Server URL, user name, API key (taken from `RLS_API_KEY` if set; the key is never saved). URL and user are kept in Slicer settings |
| Model information | Model version (`architecture@weights-hash`), run, weights SHA-256, epoch, dataset/split, ontology, server-reported validation metrics, disclaimers. An untrained test model is flagged |
| OCT volume | Load an OCT file (NRRD, NIfTI, MHA, TIFF, PNG, DICOM via Slicer readers) or a **synthetic test phantom**. Shows dimensions and file spacing (flagged *calibration not verified*). Rejects colour images |
| Segmentation | Chunked, resumable, SHA-256-verified upload with progress, then MC-dropout inference (samples, seed) |
| Layers and uncertainty | One checkbox per layer (vitreous and sub-RPE hidden by default), show/hide all, fill / outline (boundary) display, fill opacity, entropy or mutual-information overlay with opacity, zoom in/out/fit, B-scan slider. Pan and zoom also work with the normal Slicer mouse controls |
| Prediction metadata | Prediction id, model version, time, samples, seed, inference time, and per-B-scan uncertainty summary for the B-scan in view |
| Regions of interest | Add an ROI on the current B-scan, compute pixel counts per layer and uncertainty statistics inside it. The regions can be cited in the annotation note |
| Correct boundaries | Embedded Segment Editor (Paint, Erase, Draw, Smoothing, …) on the layer segments. Overwrite mode prevents overlapping layers |
| Save, submit, approve | Save locally (create-only folder: `segmentation.seg.nrrd`, `labels_encoded.nrrd`, `provenance.json`), save a draft annotation to the server (linked to its parent prediction), submit for review (author only), approve (a different user, with a written statement and a confirmation tick), status history |

### Data handling rules built into the module

- **Geometry is checked, never assumed.** Every label and uncertainty volume from the server
  must have exactly the image's dimensions and IJK-to-RAS matrix (tolerance 1e-4). Otherwise the
  module refuses to display it (`GeometryError`).
- **Label transport encoding:** value = band + 1, 0 = unlabelled. A pixel in no segment is
  exported as *unlabelled*, never silently as vitreous. Pixels in more than one segment are also
  exported as unlabelled, and the user is warned.
- Segments that the user adds and that are not linked to a model band block the server export,
  so they are never dropped silently.
- The annotation note automatically records how many pixels changed, on which B-scans, and the
  cited regions.
- Downloads are verified against the server's `X-RLS-Content-SHA256` header.
- Only idempotent requests are retried (GET, chunk upload, upload create/complete, image create).
  Inference and annotation creation are never retried automatically.
- Errors are shown as dialogs with a plain-language hint (wrong key, server down, no model, file
  too large, conflicting state, …).

### Known limitations (development slice)

- The user name is **self-declared** (ADR-0017). The server enforces that the approver is a
  different user name from the author, but it does not verify who is typing. Approvals are
  **not** governance-grade records. The status panel says so.
- Inference is synchronous. Slicer waits (busy cursor) until the server answers (timeout 15 min).
- One active result per module session. Loading a new prediction replaces the panels (earlier
  nodes stay in the scene).
- Spacing comes from the file and is not verified as a device calibration. Do not take
  micrometre measurements from it.

## Installation

### 1. Install 3D Slicer 5.12.4

Download it from <https://download.slicer.org/> and verify the installer checksum shown there.
Reference machine: `%LOCALAPPDATA%\slicer.org\Slicer 5.12.4\Slicer.exe`.

### 2. Add the module to Slicer (no build needed)

Pick one:

- **Settings (permanent):** *Edit → Application Settings → Modules → Additional module paths →
  Add* the folder `interfaces/slicer_extension/RetinaLayerSeg`, then restart Slicer.
- **Command line (one session):**

  ```bash
  "%LOCALAPPDATA%\slicer.org\Slicer 5.12.4\Slicer.exe" --additional-module-paths "D:\Chandu chettan Project\interfaces\slicer_extension\RetinaLayerSeg"
  ```

The module appears under *Modules → Segmentation → Retina Layer Segmentation (RLS)*.

A packaged extension can also be built with the Slicer extension build system
(`CMakeLists.txt` files are included). This needs a Slicer build tree, and it has not been done
on the reference machine.

### 3. Start the development server

See [services/api/README.md](../../services/api/README.md). In short, from the repository root:

```bash
uv run --frozen python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Then set `RLS_API_KEY` to that value and `RLS_API_MODEL` to a checkpoint manifest, and run:

```bash
uv run --frozen rls-api
```

The server listens on `http://127.0.0.1:8765` only.

### 4. Connect

In the module: enter the URL, a user name, and the API key. Or start Slicer with `RLS_API_KEY`
in its environment, and the key field is filled in. Click **Connect** and check the model panel.

## First use: synthetic data before any real data

1. **Load synthetic OCT (test phantom)**: a 4-B-scan phantom with nominal spacing. It is not
   patient data, and its band geometry is not an annotation.
2. **Upload and run inference**. On the phantom the output is meaningless: the phantom is out of
   distribution, and the test server uses an untrained model.
3. Toggle layers and the uncertainty overlay, step through B-scans, zoom, add a region and
   compute its statistics.
4. Edit a boundary in *Correct boundaries*, **Save draft to server**, **Submit for review**.
5. Reconnect as a different user and **Approve**.

Only after this works, load research data whose licence allows it (see
[docs/datasets/oct5k.md](../../docs/datasets/oct5k.md)). Never use identifiable patient data
with the development server.

## Functional tests

The module ships a `ScriptedLoadableModuleTest` (`RetinaLayerSegTest`) that uses **synthetic
phantoms only**:

| Test | Checks |
|---|---|
| `test_library_encoding` | band+1 encoding, overlap handling, segment ids |
| `test_synthetic_volume_export_preserves_geometry` | NRRD export round trip: identical IJK-to-RAS and voxels; the source node's storage is not redirected |
| `test_segmentation_roundtrip_and_display` | labels → segmentation → labels is lossless; erased pixels become unlabelled; change summary; exported labels keep the geometry; visibility/style controls; ROI statistics; B-scan navigation and zoom |
| `test_widget_builds` | the module GUI builds, buttons are disabled until connected, the synthetic flag is shown |
| `test_end_to_end_with_server` | connect, upload with progress, inference, geometry-checked overlays, uncertainty range 0..1, simulated edit, ROI statistics, local save, draft → submit → self-approval refused (403) → approval by a second user, server copy identical to the export, audit chain valid, wrong key → clear 401 |

Run them all in Slicer against a temporary server (random port, random key, CPU, **untrained
test model**), from the repository root:

```bash
uv run --frozen python interfaces/slicer_extension/scripts/run_slicer_tests.py
```

Options: `--slicer PATH` (or `SLICER_EXE`), `--model checkpoints/<run>/best.json` to use a
trained checkpoint, `--device cuda`, `--no-server` (offline tests only; the end-to-end test is
then reported as SKIP).

Inside an interactive Slicer session you can also run the tests from the Python console. For
the end-to-end test, set `RLS_TEST_API_URL` / `RLS_TEST_API_KEY` before starting Slicer:

```python
import RetinaLayerSeg; RetinaLayerSeg.RetinaLayerSegTest().runTest()
```

The server and the client library are also tested without Slicer (part of `uv run pytest`):
`tests/integration/test_api_slice.py` (live server + client: workflow, geometry, review rules,
upload resume after a lost response, hash mismatch, geometry mismatch, bad label values,
immutability triggers, audit tamper detection, 401/400/404/409/413/422/503) and
`tests/unit/test_slicer_lib.py` (the library imports only the standard library and numpy).

## Layout

```
interfaces/slicer_extension/
├── CMakeLists.txt                      extension (Slicer build system)
├── RetinaLayerSeg/
│   ├── CMakeLists.txt                  scripted module
│   ├── RetinaLayerSeg.py               module, widget, logic, tests
│   ├── RetinaLayerSegLib/
│   │   ├── client.py                   HTTP client (stdlib only)
│   │   ├── layers.py                   segments, encoding, regions (numpy)
│   │   ├── report.py                   metadata text
│   │   └── synthetic.py                synthetic phantom
│   ├── Resources/Icons/RetinaLayerSeg.png
│   └── Testing/Python/slicer_test_entry.py
└── scripts/run_slicer_tests.py         starts a test server and runs the tests in Slicer
```
