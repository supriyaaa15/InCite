"""Provision and verify the exact MiniLM files used by the existing index."""

import argparse
from hashlib import file_digest
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory


MINILM_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
MINILM_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MINILM_DIRECTORY = f"all-MiniLM-L6-v2-{MINILM_REVISION}"
FILES = {
    "1_Pooling/config.json": "4be450dde3b0273bb9787637cfbd28fe04a7ba6ab9d36ac48e92b11e350ffc23",
    "README.md": "dcd602d2fd35c203a247304a06fec6654a12f7941b739f9221a064fe8dc3b7f0",
    "config.json": "953f9c0d463486b10a6871cc2fd59f223b2c70184f49815e7efbcab5d8908b41",
    "config_sentence_transformers.json": "061ca9d39661d6c6d6de5ba27f79a1cd5770ea247f8d46412a68a498dc5ac9f3",
    "model.safetensors": "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db",
    "modules.json": "84e40c8e006c9b1d6c122e02cba9b02458120b5fb0c87b746c41e0207cf642cf",
    "sentence_bert_config.json": "fc1993fde0a95c24ec6c022539d41cf6e2f7c9721e5415d6fb6897472a9cd4b7",
    "special_tokens_map.json": "303df45a03609e4ead04bc3dc1536d0ab19b5358db685b6f3da123d05ec200e3",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
    "tokenizer_config.json": "acb92769e8195aabd29b7b2137a9e6d6e25c476a4f15aa4355c233426c61576b",
    "vocab.txt": "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
}


class EmbeddingSnapshotUnavailable(RuntimeError):
    """The pinned local model cannot be verified."""


def verify_snapshot(snapshot: Path) -> Path:
    """Reject incomplete, changed, or extra files before using this snapshot."""
    error = (
        "Pinned MiniLM snapshot is missing or invalid. "
        "Provision the model volume as described in docs/architecture.md."
    )
    try:
        if not snapshot.is_dir() or snapshot.is_symlink():
            raise EmbeddingSnapshotUnavailable(error)
        files = set()
        for path in snapshot.rglob("*"):
            if path.is_symlink():
                raise EmbeddingSnapshotUnavailable(error)
            if path.is_file():
                files.add(path.relative_to(snapshot).as_posix())
        if files != FILES.keys():
            raise EmbeddingSnapshotUnavailable(error)
        for name, expected in FILES.items():
            with (snapshot / name).open("rb") as model_file:
                if file_digest(model_file, "sha256").hexdigest() != expected:
                    raise EmbeddingSnapshotUnavailable(error)
    except OSError:
        raise EmbeddingSnapshotUnavailable(error) from None
    return snapshot


def provision_snapshot(root: Path, *, source: Path | None = None) -> Path:
    """Publish only allowlisted, checksum-verified public model files."""
    root.mkdir(parents=True, exist_ok=True)
    destination = root / MINILM_DIRECTORY
    if destination.exists() or destination.is_symlink():
        return verify_snapshot(destination)

    with TemporaryDirectory(prefix=".minilm-", dir=root) as temporary:
        work = Path(temporary)
        if source is None:
            from huggingface_hub import snapshot_download

            source = Path(snapshot_download(
                repo_id=MINILM_MODEL, revision=MINILM_REVISION,
                allow_patterns=list(FILES), cache_dir=work / "download", token=False,
            ))
        prepared = work / "snapshot"
        for name in FILES:
            target = prepared / name
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                copyfile(source / name, target)
            except OSError:
                raise EmbeddingSnapshotUnavailable(
                    "Could not copy the pinned MiniLM snapshot. Check the provisioning source and volume."
                ) from None
        verify_snapshot(prepared)
        try:
            prepared.rename(destination)
        except OSError:
            if destination.is_dir():
                return verify_snapshot(destination)
            raise
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/opt/incite/models"))
    parser.add_argument("--source", type=Path, help="use existing public snapshot files without downloading")
    args = parser.parse_args()
    try:
        provision_snapshot(args.root, source=args.source)
    except EmbeddingSnapshotUnavailable as error:
        parser.exit(1, f"{error}\n")
    except Exception:
        parser.exit(1, "Could not provision the public MiniLM snapshot. Check the Hub or local source and volume.\n")
    print(f"Verified MiniLM revision {MINILM_REVISION}.")


if __name__ == "__main__":
    main()
