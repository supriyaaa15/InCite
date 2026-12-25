# Collection-wide visual Q&A rollout record

These gates and acceptance cases describe the original rollout. Follow the [current figure backfill guide](../figure-catalog.md#backfill-and-deletion) and [Docker guide](../docker-engineering-guide.md) for operational instructions.

## Recovery and rollout gates

1. Record the candidate commit and immutable image ID, current app and PostgreSQL IDs, mounted storage identities, current Alembic revision, database aggregates, and upload and Chroma inventories. Verify that the current Release 3 image and its private Compose override are available as the rollback pair.
2. Keep the app and workers stopped with PostgreSQL available. Take a fresh, coordinated PostgreSQL dump, upload archive, Chroma archive, and private runtime configuration backup outside the repository and build context. Verify checksums and inventories, list the PostgreSQL dump catalog, and restore to disposable PostgreSQL and Chroma storage to verify readability and matching aggregates. Preserve earlier backups. Stop if any recovery gate fails.
3. After approval, use the existing Compose project and reviewed image override to create the app without starting it. Verify its exact image and persistent mounts against the prior app using the rollout mount verifier. Do not rebuild, migrate, downgrade, or replace PostgreSQL during the rollout.
4. With the app still stopped, run the one-shot backfill with the candidate image, the verified mounts, and the actual database configuration. Use the verified candidate override with `docker compose ... run --rm --no-deps --entrypoint python app -m app.services.figure_catalog`. Ensure it is the only writer to the embedded Chroma store. A rerun skips completed documents and retries failures. Keep provider access out of this step. Review its exit status and verify ready-document counts stayed unchanged before proceeding.
5. Start the verified app with the established instrumented readiness procedure. Check all three health endpoints internally and on the published port, match request IDs to completion logs, and verify unchanged PostgreSQL identity, revision, and data. Start the corresponding frontend build and verify historical chat and PDF access with authorized read-only checks. Keep visual Q&A opt-in and preserve the existing default text configuration.
6. If a critical check fails, capture redacted inspect output and logs, stop the candidate, and restore the verified Release 3 image and override. Verify health without restoring over actual data. Release 3 cannot physically clean the new derived figure index, so restore service with document writes paused until the candidate-only catalog namespaces have been removed through a separately verified maintenance step. Keep text Chroma collections untouched. If documents remain read-only, the app rollback needs no schema downgrade or backup restoration.

## Manual acceptance

Use the public or fictional prototype PDFs and a synthetic account. Inspect the evidence and verify citations directly. Run provider-backed cases only with explicit approval.

| Check | Question or action | Expected |
| --- | --- | --- |
| Automatic discovery | In the north catchment spring survey, which month had the highest dissolved nitrate, and what was its concentration? | With figure mode enabled and no manual selection, find the spring chart and cite May, 16 mg/L. |
| Cross-document comparison | Which treatment cell had the larger seasonal nitrate drop, and by how much did the drops differ? | Reed-bed, by 4 mg/L. Both treatment charts are cited, with distinct document identities. |
| Text and visual evidence | Did the peak spring nitrate sample exceed the North Basin permit limit, and by how much? | Yes, 16 mg/L versus 12 mg/L. Cite the chart and the separate permit passage. |
| Citation highlighting | Open both figure citations from the treatment comparison, then reload the chat and reopen them. | The correct physical page and region open for each. Confirm alignment after changing zoom. Text citations navigate without an overlay. |
| Existing documents | Include a fictional PDF uploaded before the candidate. After backfill, ask its chart question without naming the PDF, page, or figure. Rerun backfill before checking a second time. | The original upload remains accessible, the chart is found, and rerunning does not duplicate its catalog entries. |
| Ordinary text Q&A | Turn figure mode off and ask what limit the North Basin permit sets for outlet nitrate. | The answer cites the permit at 12 mg/L with no figure crop or visual consent required. |

Passing these cases establishes local acceptance for the selected fixtures. A–C comparative retrieval performance remains unmeasured.
