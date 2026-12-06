# ADR-0019: Human-in-the-loop annotation, ground truth and the learning queue

- **Status:** Accepted
- **Approved:** 2026-11-21. The project owner requested the human-in-the-loop annotation system with these rules: "Never overwrite original annotations"; "Never treat an unapproved annotation as ground truth".
- **Date:** 2026-11-21
- **Related:** ADR-0007 (governance), ADR-0012 (security), ADR-0007 (continual learning), ADR-0018 (platform)

## Context

Qualified experts correct AI segmentations in the web workspace and in 3D Slicer. The platform
already stores immutable annotation versions with a two-person review (ADR-0018). Missing were:
- a principled way to point experts at regions that need review;
- boundary-level editing;
- geometry and quality validation;
- a comparison of prediction and correction;
- the full revision history;
- patient pseudonyms;
- a definition of ground truth;
- a queue of annotations that may later be used for learning.

## Decision

1. **Records are append-only** (database triggers, as ADR-0018).
   - A correction is a new version that points to its parent (a prediction or an earlier
     version). Earlier versions and model outputs are never changed.
   - Every version records its **root prediction**, the **model version** that produced it,
     its **revision number**, its **quality report** and its **boundary representation**.

2. **Ground truth** for an image is the **most recently approved** version only.
   - Drafts, submitted versions and versions with requested changes are never ground truth.
     The API labels them `ground_truth: false`, and the interface says so on screen.
   - Older approved versions remain approved history; they are marked as superseded.

3. **Regions needing review** are produced in two separate ways, and neither is presented as a
   validated clinical flag:
   - **Anatomical-order findings** (deterministic): A-scan columns where the predicted bands
     are not in anatomical order from top to bottom, or where a band appears in more than one
     separate run.
   - **Uncertainty ranking**: columns are grouped into fixed-width segments and ranked by mean
     model uncertainty inside the predicted retina, across the whole volume. The interface
     shows the top N segments as a *ranking*. No cut-off value is claimed to separate correct
     from incorrect.

4. **Boundary editing** moves the boundary between two *adjacent* bands, column by column.
   - Only pixels already belonging to one of those two bands are reassigned. Other layers are
     never altered by the boundary tool.
   - Brush and erase edits remain available. Erase produces *unlabelled* pixels.

5. **Quality checks** run when a version is created, and the report is stored with it:

   | Level | Check |
   |---|---|
   | Blocking (version refused) | geometry differs from the image (size, spacing, origin, direction) |
   | Blocking (version refused) | label values outside the ontology |
   | Blocking (version refused) | empty annotation |
   | Warning (author must acknowledge before submitting; reviewer sees it) | unlabelled pixels inside the retina |
   | Warning | anatomical-order violations (columns) |
   | Warning | bands split into several separate pieces in a column |
   | Warning | B-scans with no retina at all |

   The checks are structural and rule-based. None depends on an uncertainty threshold.

6. **Comparison** of a version with its root prediction:
   - changed pixels per B-scan;
   - per-band Dice;
   - mean and maximum boundary displacement per boundary, in pixels.

7. **Patient pseudonym** on each image (optional at upload, required for learning).
   - Format: 3–40 letters, digits, `-` or `_`.
   - Refused: values that look like a Singapore NRIC/FIN, an email address, or a phone number
     (8 or more consecutive digits).

8. **Learning queue** (input to ADR-0020; nothing trains automatically). When a version is
   approved, an append-only entry is written with its eligibility decision and the reasons.
   - **Criteria v1** (all required):
     1. Approved by a person other than the author.
     2. No blocking quality issues.
     3. Warnings acknowledged at submission.
     4. The image has a patient pseudonym, which is needed for patient-level splits that
        prevent leakage.
     5. It is the image's current ground truth.
   - **Provenance flags carried:**
     - the image's dataset version;
     - whether that dataset is research-only;
     - "no registered dataset" when none is linked.
     Commercial use is never assumed.
   - **Supersession:** when a newer version of the same image is approved, the older queue entry
     receives a `superseded` event.
   - **Withdrawal:** ML engineers can withdraw an entry, with a reason, through a `withdrawn`
     event.
   - The queue is exported as a manifest (version IDs, file hashes, pseudonyms, provenance
     flags) for a future learning run.

9. **RBAC additions:** `learning:read` (ML engineer, auditor) and `learning:manage` (ML engineer).
   Reviewing stays `annotation:review`. Only the author submits. Only another reviewer approves
   or rejects. Status changes lock the version row, so two reviewers cannot decide at once.

## Consequences

- Positive:
  - Ground truth is defined in one place.
  - Every learning input is traceable to an approved, quality-checked, pseudonymised version.
  - Review effort is directed by deterministic findings and an honest uncertainty ranking.
- Negative:
  - Migration `0002` adds columns. Versions created before it carry no stored quality report,
    so it is computed when read.
- The learning queue does **not** start training (continual learning is ADR-0007 and ADR-0020, a separate
  decision).

## Implementation

- Backend: `services/api/src/rls_api/services/annotation_qc.py` (quality checks, comparison,
  boundaries, review regions), `services/annotations.py` (pseudonyms, lineage, ground truth,
  learning queue), `routers/hitl.py`, and changes to `routers/predictions.py` and
  `routers/images.py`. Migration `0002_hitl_annotation`.
- Web app: review regions, boundary tool, compare tab and display modes, quality report and
  acknowledgement, version history, pseudonym editor, learning queue page.
- 3D Slicer: submit asks for acknowledgement of quality warnings; the annotation summary shows
  revision, model version, pseudonym and ground-truth state.
- Tests: `tests/unit/test_annotation_qc.py`, `tests/integration/test_hitl_annotation.py`, and
  updated platform and Slicer client tests.

## Regulatory / safety impact

Research use only. Approval is a research decision by an authenticated reviewer, not a clinical
sign-off. Pseudonyms must come from an approved pseudonymisation process. The format check only
catches obvious direct identifiers.
