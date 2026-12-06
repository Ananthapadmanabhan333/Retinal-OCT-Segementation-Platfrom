# 12. Future development roadmap

Part of the audit RLS-AUD-001 ([index](README.md)). Ordered by what blocks the next decision.
Items marked **[Clinical]**, **[RA]** or **[Legal]** cannot be completed by engineering alone.

## Now (days)

1. **Finish running work:**
   - the continual-learning study (single test-split evaluation, then its report);
   - the Attention U-Net comparison rerun (queued after the study);
   - GPU inference benchmark and GPU container test when the GPU is free.
2. **Owner actions:**
   - escrow the encryption keys;
   - delete the plaintext pre-encryption blob copy;
   - commit the working tree (large amount of uncommitted work).
3. Browser walk-through of the correction, review, learning-queue and model-governance
   workflows. The same workflows passed through the API in containers (30/30). The browser
   here does not trust the self-signed certificate: the owner decides whether to trust
   `deploy/secrets/tls_cert.pem`.
4. **Container verification still open:**
   - the `gpu` profile (inference service, worker);
   - a restore into a fresh project;
   - a Linux host (secret file modes).
5. **Test gap:** run the host integration suite as a least-privilege role as well as the owner
   (needs a test login allowed to create roles). This gap hid a production-only defect, now
   fixed.

## Next (weeks)

6. **Data:**
   - licensed or consented clinical OCT from at least one partner, with IRB approval
     **[Legal][Clinical]**;
   - at least one additional device vendor, for H-02.
7. **Evaluation:**
   - external test set;
   - per-layer boundary-error targets agreed with the Clinical Lead as non-inferiority to
     inter-grader variability (PRD §8) **[Clinical]**.
8. **Active learning:** an acquisition loop (uncertainty- and diversity-based B-scan
   selection) with a simulated-annotation study against random selection. Nothing of this is
   implemented yet.
9. **Annotation-time study:** timing instrumentation in the correction tools, plus a
   protocol comparing AI-assisted with manual annotation **[Clinical]**.
10. **Engineering:**
   - CI on Linux;
   - coverage target (NFR-MNT-002);
   - SBOM and Python vulnerability scanning (NFR-SEC-003);
   - OIDC identity provider (NFR-SEC-004);
   - MFA for all privileged roles;
   - dual control for role grants;
   - database role separation on non-container hosts;
   - keyed audit chain.
11. **Deployment:**
   - GPU container validation on a Linux host;
   - Alertmanager with an on-site receiver;
   - off-host encrypted backups;
   - image signing.

## Later (months)

12. **Interactive refinement** (click-guided correction, ADR-0006) and 3D/volumetric context
    across B-scans.
13. **Quality and regulation:**
    - QMS;
    - ISO 14971 risk management file;
    - IEC 62304 documentation set;
    - IEC 62366-1 formative evaluations;
    - HSA classification and pathway decision **[RA]**.
14. **Clinical validation study:** multi-site, multi-device, pre-registered, with endpoints
    agreed beforehand **[Clinical][RA]**.
15. **Governed model updates in the field:** a pre-agreed change protocol with HSA, if one is
    possible **[RA]**.
