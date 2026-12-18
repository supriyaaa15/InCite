# Docker engineering guide

This guide explains the Docker decisions in InCite and gives you a way to reason about containers in future backend and ML projects. **Docker principle** describes behavior you can reuse. **InCite decision** describes this repository's implementation and why it changed. The measurements are from the local candidate review.

## 1. Images, containers, layers, and build contexts

**Docker principle.** An image packages a filesystem and configuration for running a program. A container is a running or stopped instance of that image, with a writable layer of its own. Multiple containers can share the same image layers. A tag is a name that can be reassigned. A digest identifies particular image content. The build context is the set of files the builder can access for instructions such as `COPY`. In `docker build .`, the final `.` selects the current directory as that context. [Docker storage drivers](https://docs.docker.com/engine/storage/drivers/) · [Docker build context](https://docs.docker.com/build/concepts/context/)

**InCite decision.** The original Dockerfile used `COPY . .`, which copied everything available in the context into the backend image. Inspection of the existing local image found about **221 MB of uploads and 24 MB of Git metadata** baked into it. A development bind mount could hide what had been packed into the image. The current Dockerfile copies backend source and Alembic files explicitly, and the current Compose app runs that image without the repository-wide bind mount. [Dockerfile](../Dockerfile) · [Compose configuration](../docker-compose.yml)

Deleting a file in a later `RUN` instruction changes the merged container filesystem. Earlier layers still contain the bytes, so someone with the image archive can recover them. Likewise, a mount can cover existing image files without changing the image. The safe correction is to build an image that never receives the sensitive files in the first place. Keep the earlier local image out of any deployment or registry. [Docker image layers](https://docs.docker.com/engine/storage/drivers/) · [Docker bind mounts](https://docs.docker.com/engine/storage/bind-mounts/)

**Takeaway.** Treat the image as a distributable artifact. Review what the builder receives, what each stage copies, and what the runtime actually needs.

## 2. Dockerfile ordering and multi-stage builds

**Docker principle.** `FROM` selects a base image. `WORKDIR` sets the directory for later instructions and the default process directory. `COPY` adds build inputs, and `RUN` executes a command at build time. `ENV` sets defaults available to the resulting container. `EXPOSE` documents the intended port, while the runtime or Compose publishes it. `CMD` sets the default command. Copy stable dependency inputs before frequently edited source so a source edit can reuse the dependency layer.

**InCite decision.** The original image installed GCC and PostgreSQL development headers in the same stage that ran the API. The current Dockerfile prepares a Python virtual environment in a separate stage and copies it into a fresh runtime stage based on the same Python image. Minimal excerpts from the [Dockerfile](../Dockerfile) show that boundary.

```dockerfile
FROM python:3.11-slim AS base

FROM base AS dependencies
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt

FROM base AS runtime
WORKDIR /app
COPY --from=dependencies /opt/venv /opt/venv
COPY app/ app/
COPY alembic.ini ./
COPY alembic/ alembic/
```

The actual runtime also puts `/opt/venv/bin` on `PATH`, defaults to offline embeddings, and runs Uvicorn with one worker. The Linux amd64 candidate passed native PostgreSQL-driver imports, PDF extraction, Chroma search, and CPU-only PyTorch checks without GCC or the PostgreSQL headers. The installed native libraries still have to match the runtime OS and architecture. The [requirements](../requirements.txt) preserve the existing top-level pins, including CPU-only PyTorch. The moving Python base tag and transitive packages can still vary on future builds. [Docker multi-stage builds](https://docs.docker.com/build/building/multi-stage/)

**Takeaway.** Put compilation in a dependency stage when it is needed. Test actual imports and representative operations in the final image on each target architecture before removing packages. Build tools and runtime shared libraries serve different purposes.

## 3. Explicit copying, ignore rules, and secrets

**Docker principle.** Use `.dockerignore` to limit context transfer and explicit `COPY` instructions to limit what becomes image content. A small, default-deny context is easier to inspect. The ordering of include and exclude rules matters, so verify the resulting context. An excerpt from the actual [`.dockerignore`](../.dockerignore) shows the pattern for Python application files. The file also allows Alembic source and excludes sensitive directories under allowed trees.

```dockerignore
**
!Dockerfile
!.dockerignore
!requirements.txt
!alembic.ini
!app/
app/**
!app/**/*.py
```

**InCite decision.** Uploaded documents, indexes, database files, Git metadata, local environment files, private evaluations, backups, caches, and frontend development artifacts stay outside the backend image. Compose injects local runtime settings from `.env`. The backend build has no need for the Groq key or database credentials. Copying a runtime environment file into an image or passing secrets as build arguments can expose them through layers, metadata, or build tooling. If a future build needs a private dependency, use a scoped BuildKit secret mount and ensure the build step neither copies nor logs the secret. [Docker build context](https://docs.docker.com/build/concepts/context/) · [Docker build secrets](https://docs.docker.com/build/building/secrets/)

**Takeaway.** Split build inputs, runtime secrets, and user data into separate channels. In production, inject secrets through the host's secret mechanism and control access to Docker, logs, and diagnostic output. Keep image archives private until inspected. If a secret was included in a distributed image, rotate or revoke it and account for copies, caches, and old tags.

## 4. Compose, networking, and runtime configuration

**Docker principle.** Compose describes services, networks, and storage together. On a normal Compose project network, containers reach each other by service name. The app reaches PostgreSQL at `db:5432`. A host tool connecting through the current local port mapping uses `localhost:5433`. Inside a container, `localhost` refers to that container. The first number in a port mapping is the host port and the second is the container port. [Docker Compose networking](https://docs.docker.com/compose/how-tos/networking/)

**InCite decision.** The app waits for the Compose database health check at startup. Compose uses `env_file` to supply container variables and explicit `environment` entries for settings that must take precedence, including the offline embedding policy. The Compose interpolation file also supplies variables referenced in the Compose YAML, such as the name of the external model volume. Interpolation and container environment injection are separate steps. This excerpt omits unrelated settings and secrets. [Compose configuration](../docker-compose.yml) · [Compose environment precedence](https://docs.docker.com/compose/how-tos/environment-variables/envvars-precedence/)

```yaml
services:
  app:
    env_file:
      - .env
    environment:
      CHROMA_PERSIST_PATH: /app/chroma_data
      EMBEDDING_OFFLINE: "true"
      EMBEDDING_MODEL_DIR: /opt/incite/models
    depends_on:
      db:
        condition: service_healthy
```

**Takeaway.** Use service names and internal ports for service-to-service traffic. Publish only the ports the host needs. The repository's database port mapping is for local use. Check deployment exposure separately. Use `docker compose config --quiet` to validate the configuration without printing resolved secret values.

## 5. Storage and container recreation

**Docker principle.** A named volume is Docker-managed storage that can outlive a container. A bind mount exposes a specified host path to the container. A mount covers image content at its destination. Recreating a container replaces its writable layer, while unchanged mounts reconnect the same persistent data. Backups are separate copies with a verified restore path. [Docker volumes](https://docs.docker.com/engine/storage/volumes/) · [Docker bind mounts](https://docs.docker.com/engine/storage/bind-mounts/)

**InCite decision.** PostgreSQL uses `postgres_data`. Embedded Chroma uses `chroma_data`. Uploads use a host bind mount. MiniLM uses an external volume that Compose mounts read-only. During the investigation, the default model cache was in the app container's writable layer and was lost on recreation. Moving the verified snapshot outside that layer preserves it across app replacements. Removing the old repository-wide source bind also makes the running backend correspond to the built image. [Compose storage configuration](../docker-compose.yml)

```yaml
volumes:
  - ./uploads:/app/uploads
  - chroma_data:/app/chroma_data
  - embedding_models:/opt/incite/models:ro
```

The three mounts above belong to the app. PostgreSQL mounts its own data volume. The model volume is declared external and defaults to `incite_embedding_models`. Compose expects it to be provisioned separately. Native development can still use source reloads. Loading backend edits in Compose requires rebuilding the image.

**Takeaway.** Inventory every stateful directory and record its mount identity before rollout. Preserve file permissions across host platforms and capture consistent backups of related stores. A PostgreSQL dump alone cannot restore the corresponding uploaded files or vector index.

## 6. Pinning and provisioning ML models offline

**Docker principle.** Treat the model, tokenizer, and pooling configuration as versioned deployment inputs. A repository name is convenient, but a moving revision can change what loads after recreation. A pinned revision identifies a snapshot. A trusted file manifest verifies the bytes you intend to use. Embedding compatibility also depends on preprocessing, pooling, normalization, and library behavior. Vectors with equal dimensions can still represent different embedding spaces.

**InCite decision.** InCite previously loaded MiniLM by repository name at first use. After app recreation, the roughly 91 MB weights file and tokenizer assets were materialized during the first vector request. The current provisioner pins `sentence-transformers/all-MiniLM-L6-v2` to `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, the revision used by the existing runtime. It copies only the manifest's public files, verifies their SHA-256 digests, and publishes the prepared directory atomically. A verified installed snapshot is reused. An invalid one triggers an actionable failure. [Snapshot manifest and provisioner](../app/core/embedding_snapshot.py) · [Embedding loader](../app/core/embeddings.py)

Build and provision deliberately from the repository root. The provisioner can fetch the pinned public snapshot without a Hub token during a controlled step.

```text
docker build -t incite:local .
docker volume create incite_embedding_models
docker run --rm --mount type=volume,source=incite_embedding_models,target=/opt/incite/models --entrypoint python incite:local -m app.core.embedding_snapshot
```

For offline provisioning, replace `PUBLIC_SNAPSHOT_DIR` with the absolute path to the verified public snapshot files. If the snapshot is only in the old container's Hub cache, export the pinned snapshot before recreating that container. Follow the snapshot's links to their public file contents when exporting. The provisioner checks the selected files against the manifest. Use the same named model volume as in Compose.

```text
docker run --rm --pull never --network none --mount type=volume,source=incite_embedding_models,target=/opt/incite/models --mount "type=bind,source=PUBLIC_SNAPSHOT_DIR,target=/opt/public-snapshot,readonly" --entrypoint python incite:perf-candidate -m app.core.embedding_snapshot --source /opt/public-snapshot
```

Provisioning needs write access to the model volume. The server needs only file read access and directory traversal. An interrupted run can leave a hidden `.minilm-*` staging directory. A rerun can publish a verified snapshot when the final directory is absent. If the final directory is incomplete or corrupt, the provisioner refuses to replace it. Preserve it for inspection and provision a separate model-only volume before changing `INCITE_MODEL_VOLUME`. Keep the application data mounts unchanged.

The mounted volume needs about 92 MB. The deployed app validates the snapshot before it accepts requests and passes `local_files_only=True` to the MiniLM loader. The candidate reused the snapshot across container lifetimes with networking disabled. Three synthetic inputs produced identical 384-dimensional vectors in the existing and candidate images. The review exercised offline provisioning and mocked the controlled Hub download path. [Deployment instructions](architecture.md#container-build-and-embedding-model) · [Engineering results](engineering-log.md#docker-isolation-and-offline-minilm)

**Takeaway.** Make model provisioning a separate, repeatable operation. A volume keeps the application image smaller and allows reuse across releases, at the cost of an explicit setup and verification step. Plan an index rebuild when intentionally changing the embedding space.

## 7. Lazy initialization and cold starts

**Docker principle.** Startup, the first request in a fresh process, and warm requests have different costs. Importing libraries, locating or downloading assets, constructing a model, executing the first inference, and opening an index can each be measured separately. A lazy singleton postpones model allocation until needed. Multiple requests can still race on an empty cache unless initialization is synchronized.

**InCite decision.** The original process-local `lru_cache` reused successful loads but allowed overlapping cache misses. The new model getter checks for an existing model, acquires an initialization lock only on a cold path, checks again, and publishes the model after construction succeeds. Both retrieval and ingestion use the same getter. A failed constructor leaves the slot empty so a later call can retry. The hot path does not hold the initialization lock during encoding. [Embedding loader](../app/core/embeddings.py) · [Concurrency tests](../tests/test_embeddings.py)

The first recorded retrieval took 31.1 seconds, with 30.9 seconds in vector work. Cache-file timestamps placed the MiniLM weights about 26 seconds into the request, followed by tokenizer files. The Chroma client had already returned a healthy heartbeat earlier in that process. The logs did not measure network transfer and Hub lookups individually. The new offline configuration removes that download path from MiniLM serving while keeping weight loading lazy. [Vector retrieval implementation](../app/services/retrieval_service.py) · [Engineering results](engineering-log.md#docker-isolation-and-offline-minilm)

**Takeaway.** Measure where the cold time goes before adding warmup. Eager loading can move work ahead of the first user but adds startup time and memory usage even if traffic never arrives. InCite verifies the files on startup and leaves model construction for first use. Any future warmup can use synthetic text without accessing private collections.

## 8. Startup, health checks, and structured logs

**Docker principle.** A running process, a live API, and a healthy dependency are different signals. Liveness answers whether the service responds. Dependency checks answer whether selected operations reach their stores. Failing startup on invalid deployment inputs can prevent a partially provisioned service from accepting traffic.

**InCite decision.** Originally, the application could start without cached model files and discover the missing assets on first use. Offline mode now verifies the pinned snapshot during FastAPI lifespan startup. Invalid or missing files stop startup with the `embedding_snapshot_unavailable` event and an action code. There is no mandatory inference warmup. After startup, `/health` is liveness, `/health/db` runs `SELECT 1`, and `/health/chroma` checks the embedded client's heartbeat. A failed dependency check returns a redacted `503`. The heartbeat does not verify all index contents, and none of these routes calls Groq. [Startup code](../app/main.py) · [Health routes](../app/api/health_routes.py)

The server emits JSON events to stdout. HTTP responses carry a server-generated `X-Request-ID` that can be matched to a completion event with method, route template, status, and elapsed time. Retrieval and provider events supply separate stage timings. Keep questions, answers, filenames, raw provider responses, authorization headers, and credentials out of shared logs. [Request diagnostics](../app/core/observability.py) · [Operational diagnostics](architecture.md#operational-diagnostics)

```json
{"event":"request_completed","level":"INFO","method":"GET","route":"/health/db","status":200,"elapsed_ms":7.68,"request_id":"<redacted>"}
```

**Takeaway.** Verify startup and accessibility using safe health calls. Correlate failures with structured events before changing timeouts. Check model availability separately from the first inference and let readiness reflect the startup work you deliberately require.

## 9. Measuring image size, CPU, memory, and workers

**Docker principle.** Use a consistent metric when comparing image sizes. The image size field, compressed registry payload, layer-history sizes, and bytes counted in a final filesystem can describe different things. Container memory from `docker stats` differs from one process's RSS, which measures its resident pages. CPU is workload-dependent, and an idle snapshot cannot establish throughput. [Docker container stats](https://docs.docker.com/reference/cli/docker/container/stats/)

**InCite measurements.** The old and candidate probes used the same stage definitions on the local Docker VM. The vector tests used two fresh Python processes, a persisted index of 1,200 synthetic vectors, and six warm calls. Repository code was bind-mounted in the earlier probe and came from the image in the candidate. Networking was disabled for the loaded-model comparisons. [Measurement record](engineering-log.md#docker-isolation-and-offline-minilm)

- **Docker image-inspect size** fell from 871 MB to 539 MB. Docker history reported 1.89 GB for the earlier dependency layer and 1.84 GB for the candidate virtual-environment layer. Those layer figures use a different metric. The 92 MB model snapshot is outside the candidate image.
- **Disposable startup to healthy** took 24.9 s before and 21.7 s in the candidate. Candidate verification took 3.27–3.32 s in separate process measurements on the read-only test bind mount. Verification precedes readiness, so the vector timings exclude it.
- **Cached first vector calls** took 2.83 to 3.76 s before and 2.27 to 2.54 s in the candidate. **Warm calls** took 43 to 66 ms before and 45 to 82 ms in the candidate, with medians of 53 ms and 54 ms.
- **Idle process RSS** was 466 MiB before and 477 MiB in the candidate. After the first vector call, RSS was 543–544 MiB before and about 558 MiB in the candidate. The earlier running app also had a separate Docker stats reading of about 410 MiB.
- **CPU execution** used CPU-only PyTorch and six Torch compute threads on Linux amd64. Summed process CPU time for warm vector calls was approximately 216 to 297 ms before and 247 to 382 ms in the candidate. This does not establish minimum vCPU capacity or peak ingestion memory.

The samples confirm the image-size reduction and offline reuse. Local startup variance, mount behavior, and the small number of runs limit conclusions about production speed.

**InCite worker decision.** Uvicorn runs one worker, and the model cache is process-local. Additional workers can each import the libraries and allocate a model. Shared file-backed pages make exact memory scaling workload-dependent. Embedded Chroma also uses local persistent storage, so InCite runs one app process and one replica per store. **1 GiB is an initial hosting estimate** for one backend worker. Test realistic ingestion and concurrency before choosing a limit. [Docker entrypoint](../Dockerfile) · [Deployment constraints](architecture.md#deployment)

**Takeaway.** Measure idle, loaded, and peak use separately. Count worker processes and model compute threads separately too. An image can get smaller while the running process uses more memory.

## 10. Safe rebuild, rollout, and rollback

**Docker principle.** Roll out an identified image under an explicit configuration. Keep the image independent of mutable data. Decide how to restore service and data before making a change. A previous image can serve as a rollback target only while its schema, model, settings, and persistent stores remain compatible.

**InCite decision.** The existing local image was kept in place during review. The candidate was built and tested under its own local tag with disposable storage. The legacy image with baked-in private files is unsuitable as a production rollback target. Choose a reviewed clean image for rollback. This milestone changes container packaging and model provisioning without adding a database migration. The candidate applied the existing migration chain to disposable PostgreSQL 16 and passed all three health checks with Chroma. A database already at `e5f6a7b8c9d0` needs no upgrade for this rollout.

1. **Before rollout**, identify the Compose project, current app and database containers, mount identities, and exact candidate and rollback image IDs. Take coordinated backups of PostgreSQL, Chroma, and uploads as appropriate. Verify the PostgreSQL archive catalog and test restores against disposable resources. Provision and verify the external model volume before starting the app. Confirm the live PostgreSQL revision matches the candidate's Alembic head and keep the current runtime environment file in place.
2. **Select the app image explicitly.** An operator-managed Compose override can set the image shown below. Use the same Compose project and base file used for the running services. Validate the merged configuration without printing resolved secrets.
3. **Recreate only the app** after approval. Keep its dependencies and existing volumes in place. Confirm the database container and mounts are unchanged, run the three health checks, and inspect correlated logs. Use authorized read-only data checks to confirm state survived.
4. **If rollback is needed**, change the override to the prior reviewed image and repeat the app-only recreation. If schema or on-disk compatibility has changed, use the documented recovery procedure and backups. Avoid ad hoc migration downgrades or volume deletion.

**Coordinated backups.** PostgreSQL holds records that point to uploaded files and vector indexes. Each store can be individually readable while the three describe different points in time. Record the current mount identities, database revision, row counts, and file inventories. Check space at a private destination outside Git and all build contexts. Gracefully stop the app so requests, ingestion, and deletion workers finish. Keep PostgreSQL running for `pg_dump` and confirm there are no other writers before archiving uploads and Chroma. Hold writes until the three copies are captured and verified. Preserve archive and file checksums, compare inventories, and restore the database to a disposable instance to verify its schema and counts. Check a disposable copy of the archived Chroma metadata. Recovering a failed app deployment normally requires switching images while keeping the existing stores mounted. Restoring data is a separate recovery operation.

**Preparing a rollback image.** Export only the previous release's required tracked files into an isolated build context. InCite reused the audited candidate's dependency layers because the requirements were unchanged, then copied the previous release's application and Alembic files explicitly. The rollback Compose override points the old loader to the same verified MiniLM snapshot and sets Hub and Transformers offline flags. Check inherited layer identities, inspect every added layer and the final filesystem, then test startup, database schema compatibility, and model loading with disposable stores before taking the app offline.

**Local rollout result.** The first backup check flagged the Chroma full-text index with the host's SQLite version. The original app was restarted while the saved archive was checked in a disposable container using the deployment runtime. SQLite integrity, full-text index integrity, and Chroma collection access passed there. InCite then took a fresh coordinated backup and verified it with a disposable PostgreSQL restore, file checksums, and a complete Chroma restore in the matching runtime. The audited candidate replaced only the app. All three health endpoints returned HTTP 200, and their request IDs matched structured completion events. The database container, schema revision, record counts, and upload and Chroma file checksums were unchanged. Recovery was verified in the deployment runtime. Compatibility with the host SQLite version remains unverified. [Engineering log](engineering-log.md#local-deployment-recovery-preparation)

**Release 2 recovery-point reuse.** During the combined rename and PDF viewer rollout, the app was gracefully stopped and PostgreSQL remained online. The earlier coordinated backup qualified for reuse after its archive hashes, restored database row fingerprints and complete upload and Chroma file checksums matched the quiesced stores. A disposable Chroma restore passed integrity and collection-read checks in the deployment runtime. Counts alone would miss edits to existing rows. If the fingerprints or inventories differ, take and verify a fresh coordinated backup before replacement. The app-only rollout passed health, log correlation and post-start data checks with the prior audited image retained for rollback. [Release 2 rollout record](engineering-log.md#combined-release-2-local-rollout)

Build and audit the image ahead of time. For example, `docker build -t incite:perf-candidate .` builds a local candidate without starting services. Record the resulting image ID because a tag can be reused. The following local override and commands apply to an authorized rollout.

```yaml
services:
  app:
    image: incite:perf-candidate
```

```text
docker compose -f docker-compose.yml -f compose.image.yaml config --quiet
docker compose -f docker-compose.yml -f compose.image.yaml up -d --no-deps --no-build --pull never --force-recreate app
docker compose -f docker-compose.yml -f compose.image.yaml ps app db
```

`--no-deps` scopes the operation to the app. `--no-build` and `--pull never` use the selected local image. `--force-recreate` replaces the app container even if Compose would otherwise reuse it. An app-only recreation has a brief interruption unless the deployment platform supplies a separate rollout strategy. [Docker Compose up](https://docs.docker.com/reference/cli/docker/compose/up/)

**Release mount verification.** The [rollout mount verifier](../scripts/verify_rollout_mounts.py)
records the original container before replacement. For the next Release 3
attempt, create only the app with the approved image and override using
`docker compose up --no-start --no-deps --no-build --pull never --force-recreate app`.
Inspect the created container before starting it. Pass the recorded baseline,
the required image ID and the intended existing uploads directory to the
verifier. Compare the PostgreSQL container and its mounts independently.
Start the already verified app container with `docker compose start app`,
then verify its mounts again alongside startup, health and authorization checks.

```powershell
python scripts/verify_rollout_mounts.py incite-app-1 "$recovery/app-before.json"
# Create the candidate without starting it, then inspect it.
python scripts/verify_rollout_mounts.py incite-app-1 "$recovery/candidate-created.json" --baseline "$recovery/app-before.json" --image $candidateImageId --uploads (Join-Path (Get-Location) "uploads")
# After starting, repeat with candidate-started.json. On a failed health or
# compatibility check, capture candidate-failed.json before any rollback removes it.
```

Keep each inspection in the restricted recovery directory and check the exit
status before continuing. The verifier records container and image identities,
state, effective mounts and mount options, and allowed structured diagnostic
fields. It excludes environment variables, raw application logs and arbitrary
labels. If a health or compatibility check fails, capture a new evidence file
while the candidate still exists, then follow the approved rollback procedure.

**Takeaway.** Separate build, release, and data recovery decisions. A rollback is a planned compatibility operation. Never use volume removal as a shortcut for a failed deployment.

## 11. Verify the build context, final filesystem, and layers

**Docker principle.** These three views answer different questions. The filtered context shows what was sent to the builder. The flattened runtime filesystem shows what the app can see with no user mounts. The saved image layers reveal earlier contents that later layers may cover. Image history is useful for identifying large steps, but it cannot prove that a sensitive file was never included. [Docker build context](https://docs.docker.com/build/concepts/context/) · [Docker image save](https://docs.docker.com/reference/cli/docker/image/save/)

**InCite decision.** The local BuildKit audit checked 69 allowed context files, including build metadata and inputs. The exported candidate's nine layers contained 66 reviewed application files. The audit compared those files to the checkout and checked for private artifacts and credential patterns. The final filesystem checks ran in a disposable container without a source bind or any application-data mounts. The build and candidate image remained local. [Engineering verification](engineering-log.md#docker-isolation-and-offline-minilm)

Use a separate private directory outside Git if you need to save an image for inspection. From that directory, run `docker image save --output candidate-image.tar incite:perf-candidate`. Image archives can themselves contain sensitive data. Use the archive manifest to locate its layers, list their entries without extracting them, and compare application paths against the allowlist. Keep the archive private and inspect only approved source files for secret patterns.

For a small final-filesystem check against the local candidate, override the entrypoint so the API does not start.

```text
docker run --rm --pull never --network none --entrypoint python incite:perf-candidate -B -c "from pathlib import Path; assert not any(Path(p).exists() for p in ('/app/.git', '/app/.env', '/app/uploads', '/app/chroma_data'))"
```

**Takeaway.** Verify the artifact you will actually deploy, with the digest recorded. Repeat the audit after changing the context, base image, build stages, or dependency sources.

## 12. Common commands and safe scope

- `docker compose ps app db` lists the current containers and their status. `docker compose port app 8000` shows the host address for the API port.
- `docker compose config --quiet` validates the merged Compose configuration. Unfiltered config and inspect output can include sensitive values.
- `docker compose logs --tail 100 app` reads recent app logs. Look up a request reference and redact any deployment-specific details before sharing output.
- `docker image inspect --format "{{.Id}} {{.Size}}" incite:perf-candidate` reports the local image ID and size in bytes. `docker image history incite:perf-candidate` helps identify large layers.
- `docker stats --no-stream incite-app-1` takes one resource sample for that container. Use the actual name from `docker compose ps` if the project name differs.
- `docker volume ls` lists volume names. Use `docker volume inspect` to confirm a particular volume's identity locally and keep host paths out of shared reports.
- `docker build -t incite:local .` creates or retags a local image using the current directory as context. Run it from the intended repository and verify the ignore rules. The build command does not start the app.
- `docker compose stop app` stops the app while keeping its current container and data mounts. `docker compose restart app` restarts that container with its existing image and container configuration. Use an app-only recreation for a newly built image.
- `docker compose down -v`, volume removal, and prune operations can remove data or rollback assets. Keep them outside routine rollout and debugging procedures.

## Reusable Docker checklist

- [ ] Define the build context and allowlist the files that belong in the image.
- [ ] Inspect the filtered context, final filesystem, image metadata, and every layer for accidental data or credentials.
- [ ] Keep dependency installation cacheable and verify native libraries on each target architecture.
- [ ] Inject secrets at runtime and redact logs and diagnostic output.
- [ ] Map service names, internal ports, published ports, and configuration precedence.
- [ ] Identify all persistent mounts and protect data with verified backups and restore tests.
- [ ] Pin and verify model, tokenizer, and preprocessing assets. Test offline loading and embedding compatibility.
- [ ] Check concurrent cold initialization, retry after failure, readiness, and warm execution.
- [ ] Measure image size, startup, cold and warm latency, CPU, and peak memory under representative workloads.
- [ ] Choose worker count and resource limits with process-local model memory and storage constraints in mind.
- [ ] Record the release and rollback image identities and verify schema, data, model, and mount compatibility.
- [ ] Recreate only the intended service and verify health, logs, mounts, and data preservation after rollout.
