# Dataset Datasheet: OCT5k (+ Rasti 2018 images)

| Field | Value |
|---|---|
| Document ID | RLS-DS-OCT5K-001 |
| Version | 0.1 (Draft) |
| Status | Draft — **RESEARCH-ONLY, legal review required before any commercial use** |
| Date | 2026-11-21 |
| Prepared by | AI-assisted (Claude Code) from primary sources and direct inspection of the files; requires human review |
| Owner | TBD (Data/ML Lead; Legal for §3) |

Every statement is tagged with its basis: **[paper]** *Sci Data* article, **[repo]** UCL repository record, **[provider]** Rasti dataset web page, **[files]** measured by us on the downloaded files, **[inferred]** our interpretation (needs confirmation).

## 1. What OCT5k is

- OCT5k provides **annotations only**. Images come from a separate dataset by Rasti et al. (2018), acquired at Noor Eye Hospital, Tehran **[paper][provider]**.
- Device: Heidelberg Spectralis **[paper]**.
- Layer annotations: **60 volumes** (paper: 20 AMD, 20 DME, 20 healthy), **1,672 B-scans**, each graded **three times** (5,016 manual labels) **[paper][files]**.
- Bounding-box biomarker annotations: 4,698 boxes on 566 scans, partly on Kermany et al. images **[paper]**. *Not used by this pipeline.*
- **Automatic (model-generated) layer segmentations** for 88 further volumes (2,924 masks) **[paper][files]**. **These are not ground truth** (§5.4).

## 2. Primary sources

| Item | Source |
|---|---|
| Publication | Arikan M. et al., "OCT5k: A dataset of multi-disease and multi-graded annotations for retinal layers", *Scientific Data* 12:267 (2025), doi:10.1038/s41597-024-04259-z |
| Annotations | UCL Research Data Repository, doi:10.5522/04/22128671.v4 — `OCT5k.zip`, published MD5 `e3480fb94728c8481ad20ebd54ed8e7e` |
| Images (manual-label packaging) | `Macular-Dataset-R.Rasti_old.rar` via `http://cutt.ly/wGOhQeK` → Google Drive (link used by OCT5k's own preparation script) |
| Images (automatic-label packaging) | `Macular Dataset-Heidelberg.rar`, linked from the provider page |
| Image provider page | https://hrabbani.site123.me/available-datasets/dataset-for-oct-classification-50-normal-48-amd-50-dme |
| Image citation | Rasti R. et al., IEEE Trans Med Imaging 37(4):1024–1034 (2018) |

## 3. Licensing and permitted use

| Component | Licence | Commercial use | Basis |
|---|---|---|---|
| OCT5k annotations | **CC0 1.0** (public-domain dedication) | Not restricted by the licence | **[repo]** API record, 2026-11-21 |
| Rasti 2018 images (both packagings) | **None stated.** The page asks only for citation; the site footer says "All rights reserved" | **NOT GRANTED** | **[provider]** |
| Patient consent / ethics approval for images | **Not stated** by the provider | Unknown | **[provider]** |

**Consequences (owner decision 2026-11-21: research-only, quarantined):**

1. Absence of a licence ≠ permission. All image-derived artefacts (processed volumes, masks, splits, reports with images, models) are tagged `commercial_use: not_granted`, `research_only: true`.
2. No model trained on these images may be promoted to a commercial or clinical release (ADR-0007/0010 governance) without a documented licence decision.
3. Related patents: the authors declare patents assigned to UCL Business Ltd. **[paper]**. CC0 on the annotations does not grant patent rights; Legal should review.
4. Open legal questions: obtaining a written licence from the image provider; consent/ethics basis; data-origin considerations.

## 4. Structure as delivered **[files]**

```text
OCT5k/
  Boundaries/Boundaries_Manual/Grading_{1,2,3}/<Group>/<Vol>.E2E/<export-time>/Image N.csv
  Boundaries/Boundaries_Automatic/Grading/<Group>/<Vol>/Image (N).csv
  Masks/Masks_Manual/Grading_{1,2,3}/... .png      (grey, values 0..5)
  Masks/Masks_Manual_RGB/...                        (RGB visualisation)
  Masks/Masks_Automatic[_RGB]/Grading/...
  Detection/all_bounding_boxes.csv, all_classes.csv
  Scripts/paths/{manual,automatic,original,detection}_paths.csv
Rasti_old (4 password-protected zips): <Group>/<Vol>.E2E/<export-time>/Image N.TIFF
Heidelberg rar: Dataset_3x50_Final/{AMD,DME,Normal}/<Vol>/Image (N).TIFF|PNG
```

| Measured fact | Value |
|---|---|
| Manual gradings | 3 × 1,672 boundary CSVs, 3 × 1,672 grey masks. **No missing cells** |
| Boundary CSV format | header `x,ILM,OPL,IS-OS,IBRPE,OBRPE`, 512 rows (`x` = 0..511), integer y |
| Mask format | 8-bit grey PNG, **512 × 512**, values {0,…,5} |
| Annotated originals | All 1,672 resolve to TIFFs in `Rasti_old`. Every one is **512 rows × 496 columns**, uint8 |
| Annotated volumes by folder | AMD 21, DME 19, Normal 20 (**differs from the paper's 20/20/20**) |
| Automatic labels | 2,924 masks but **2,787 CSVs** (137 CSVs missing) |
| All volumes (Rasti_old) | 148, one export-time folder each |
| Heidelberg packaging | 148 volumes; 4,254 TIFF + 72 PNG + a `Thumbs.db`; mixed shapes 496×512 and 512×496 |
| TIFF calibration tags | Meaningless (72 dpi or placeholder values). **No physical pixel spacing in the files** |
| Boundary ordering | Crossings in 66 / 58 / 56 scans (Gradings 1/2/3); max crossing 44 / 65 / 28 px (512-space) |
| **Placeholder gradings** | **4** Grading-3 files (`Image 1` of Normal (9), (37), (38), (49)) have ILM…IBRPE at row 0 and OBRPE at the bottom edge in 100 % of columns, i.e. unedited placeholders. **Excluded** from the reference standard (`exclusion_reason`). All other 5,012 annotations have ≤ 0.2 % border columns |
| Unannotated B-scans | 62 B-scans in the 60 annotated volumes have no manual label (`Image 0`, and for some volumes `Image 1`) |
| Images per diagnosis folder | AMD 739, DME 403, Normal 530 (paper Table 1: 722 / 422 / 530, total 1,674 vs 1,672 delivered). At least one volume's diagnosis differs between folder and paper. **Folder label (provider's) is used** |
| Provider masks vs our rasterisation of the CSVs (512-space) | Mean agreement 1.0000, min 0.9963. Exact for 1,606 / 1,614 / 1,616 scans; differences only where boundaries cross |
| Inter-grader mean abs. boundary distance (native px, usable gradings) | Median 0.84–1.39 px per boundary. Largest: DME OPL, up to 36.6 px (genuine disagreement in oedema, visible in the visual report) |
| Image-quality screen | 11 / 1,672 flagged (9 `mostly_zero`, 2 `saturation`). Flagged, not removed |
| Duplicate / linkage screen | No exact or near-duplicate content across volumes (max cross-volume similarity 0.78 vs threshold 0.95) |

## 5. Annotation semantics and conversion strategy

### 5.1 Boundary definitions

| Boundary | Paper definition **[paper]** | README wording **[files]** |
|---|---|---|
| ILM | Inner limiting membrane | ILM |
| OPL | "segmented on **top** of the bright band of the OPL" | "**OPL-Henles**" |
| IS-OS | IS/OS junction, "may also be referred to as EZ" | IS/OS junction |
| IBRPE | Inner boundary of RPE | IBRPE |
| OBRPE | Outer boundary of RPE | OBRPE |

**Discrepancy:** "top of OPL" (≈ INL/OPL) and "OPL-Henle" (≈ OPL/Henle fibre layer) are different anatomical positions. The paper definition is used below. **Clinical Lead to confirm.** Also, EZ is not anatomically identical to the IS/OS junction. The mapping treats the boundary as the IS/OS split, with that caveat.

### 5.2 Bands → canonical ontology (ontology v0.2.0-draft)

OCT5k masks label 6 bands, 0–5 **[paper][files]**. They map to the canonical ontology through groups added in v0.2.0-draft. Groups are contiguous, so anatomical order is preserved:

| OCT5k value | Band | Canonical target | Canonical classes |
|---|---|---|---|
| 0 | above ILM | `vitreous` | vitreous |
| 1 | ILM → OPL | `ilm_opl` *(new group)* | rnfl, gcl, ipl, inl |
| 2 | OPL → IS-OS | `opl_isos` *(new group)* | opl, onl, is |
| 3 | IS-OS → IBRPE | `os` | os |
| 4 | IBRPE → OBRPE | `rpe` | rpe |
| 5 | below OBRPE | `sub_rpe` | choroid, below |

### 5.3 Geometry: preserving original dimensions

**Finding [files]:** the manual annotations were made on images that OCT5k's script resized from native 512×496 to **512×512** with `cv2.resize` (bilinear, pixel-centre aligned). The masks are therefore *not* in native geometry.

**Strategy:**

1. **Source of truth = boundary CSVs** (vector, 1 value per column), not the resized masks.
2. Map annotation coordinates (512×512) to native pixel coordinates (H×W) with the same pixel-centre convention cv2 uses: `x_n = (x+0.5)·W/512 − 0.5`, `y_n = (y+0.5)·H/512 − 0.5`.
3. Resample each boundary at the native column centres by linear interpolation. Keep sub-pixel float values.
4. Rasterise at **native resolution** with the rule `label(r) = #{k : y_k ≤ r}`. This rule reproduces OCT5k's own 512×512 masks with 99.9997% pixel agreement (117/120 sampled exactly) **[files]**.
5. Images are never resized by the loader. Any training-time resize is an explicit, recorded preprocessing step.
6. Verified visually: native image + mapped boundaries align. ILM shows an ~8× intensity step (mean 18.7 above vs 149.4 below on the sample).

### 5.4 What counts as ground truth

| Annotation set | Origin | Reference standard? |
|---|---|---|
| Manual Grading 1/2/3 | Graders corrected **model-generated pre-segmentations**, with 3 rounds of IQR-based outlier review **[paper]** | **Yes**, each grading kept separately, `origin = manual_corrected_from_model_presegmentation`, **except 4 placeholder files** (§4) which carry `exclusion_reason` |
| Automatic | Model output **[paper]** | **No.** Indexed only as `automatic_model_output`; never used as ground truth or for evaluation |
| Consensus / fused labels | Not provided | **Not created.** Any future fusion (e.g. majority vote) must be labelled `derived` |

"Grading 1/2/3" are **slots, not persons**: images were shuffled across graders **[paper]**, so a slot is not one consistent grader. Number of distinct graders: ~13 annotating authors are listed **[paper]**. The grader-to-image assignment is not published.

### 5.5 Boundary crossings

Raw boundaries are stored unmodified. Validation counts out-of-order columns per scan and grading. For mask generation the `crossing_policy` is configurable: `cumulative_max` (default; enforce anatomical order top→down and record corrected columns) or `flag_only`.

## 6. Identifiers, patients, leakage

- **No patient identifier exists** in either packaging **[files]**. The `<export-time>` folders are export timestamps minutes apart on the same day, not visit dates **[files][inferred]**.
- Unit of splitting = **volume**, treated as **one subject per volume (assumption)**. If the provider included both eyes of one person, a volume-level split could leak. This cannot be verified from the data. Ask the provider.
- Mitigation implemented: **content-based duplicate detection across volumes** (exact SHA-256 of image files, plus near-duplicate cosine similarity of high-pass 128×128 features, including lateral mirror). Volumes found linked are merged into one split group.
- Threshold evidence **[files]**: plain 32×32 thumbnails reached 0.97 similarity between *different* volumes, too close to any duplicate threshold. High-pass 128×128 features gave cross-volume best matches of median 0.52 / p99 0.71 / max 0.78, while duplicated content scores ≈1.0. Threshold = **0.95**. This detects duplicated content, **not** fellow eyes.
- Splits: group-level (volume/linked-group), stratified by diagnosis folder, fixed seed, verified disjoint.

## 7. Spatial calibration

| Quantity | Value | Status |
|---|---|---|
| Axial | 3.5 µm stated as "axial resolution" **[provider][paper]** | **Nominal, unverified as pixel spacing** (optical resolution ≠ sampling interval) |
| Lateral | Not stated per image ("not consistent for all patients" **[provider]**). Scan dimension "8.9 × 7.4 mm²" | **Unknown** |
| In-file | None (TIFF resolution tags meaningless) | — |

Calibration is recorded per image as `source = dataset_documentation_nominal`, `verified = false`. **µm measurements are disabled** for this dataset (FR-SEG-005). Native pixel geometry is preserved so calibration can be applied later if obtained.

## 8. Known issues / limitations

1. Image licence absent (research-only).
2. Folder diagnosis counts differ from the paper (21/19/20 vs 20/20/20).
3. OPL boundary definition ambiguity (§5.1).
4. Manual labels are model-assisted (pre-segmentation bias possible).
5. Boundary crossings present.
6. Automatic set: 137 CSVs missing relative to masks.
7. No patient IDs; one-volume-per-subject is an assumption.
8. Calibration nominal only.
9. Mixed image orientations/exports in the Heidelberg packaging (not used for ground truth).
10. 4 placeholder Grading-3 files masquerade as annotations (excluded).
11. 62 B-scans in annotated volumes are unlabelled.

## 9. Pipeline outputs (first validated run, 2026-11-21)

| Output | Location | Tracked in git? |
|---|---|---|
| Dataset index (metadata) | `data/processed/oct5k/333023d671fd/index.json` (version `oct5k@333023d671fd`) | No (data/) |
| Per-image validation | `data/processed/oct5k/333023d671fd/validation_1452ba0402a2.json` | No |
| Splits (seed 20261121, 70/15/15, stratified, group-disjoint) | `data/splits/oct5k/333023d671fd/1452ba0402a2/` | No |
| Aggregate audit (no images) | `reports/datasets/oct5k_333023d671fd_1452ba0402a2_audit.{md,json}` | Yes |
| Visual inspection (contains images) | `data/reports/oct5k/333023d671fd_1452ba0402a2_visual_inspection.html` | **No — research-only images** |
| Superseded first run (before placeholder check) | `data/superseded/2026-11-21_oct5k_4fda362ccafd_before_placeholder_check/` | No; do not use |
