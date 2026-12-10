"""Offline retrieval from the bundled, hash-pinned public-source corpus."""
import hashlib
import json
from pathlib import Path
from .retrieval import v10_select_references, v10_build_prompt

CORPUS = Path(__file__).resolve().parent / "knowledge" / "chunks.jsonl"
CORPUS_SHA256 = "df4af0cd4e83259c8908c1f0ed13cc4d72ff6ba5acf54c5f18bd9c385082b6b1"


def enrich_task(task_block, description, top):
    # Resolve only this package-owned path, never a path supplied by the task.
    raw = CORPUS.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != CORPUS_SHA256:
        raise ValueError("Bundled knowledge corpus SHA256 mismatch")
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line]
    selection = v10_select_references(rows, top, description)
    selection.update(corpus_SHA256=digest, corpus_rows=len(rows))
    return v10_build_prompt(task_block, selection), selection
