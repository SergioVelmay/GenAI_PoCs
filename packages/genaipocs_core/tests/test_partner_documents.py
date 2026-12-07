"""`scripts/generate_partner_documents.py`: lo versionado en `data/documents/` es lo que genera."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

from genaipocs_core.application.ingestion import object_reference

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "generate_partner_documents.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_partner_documents", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Las dataclasses del script buscan su módulo en `sys.modules` al crearse.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_committed_documents_match_the_generator() -> None:
    files = _load().rendered_files()

    stale = [path.name for path, data in files.items() if path.read_bytes() != data]

    assert stale == [], "Regenera con: uv run python scripts/generate_partner_documents.py"


def test_every_document_follows_the_path_and_metadata_convention() -> None:
    module = _load()

    for doc in module.build_documents():
        reference = object_reference(f"s3://docs/{doc.path}")
        assert doc.path.startswith(f"{reference.doc_type.value}/")
        assert doc.metadata["language"] in ("es", "en")
        assert doc.metadata["acl"] in ("public", "internal")


def test_pdf_is_deterministic_and_well_formed() -> None:
    module = _load()

    first, second = module.venue_guide_pdf(), module.venue_guide_pdf()

    assert first == second
    assert first.startswith(b"%PDF-1.4") and first.endswith(b"%%EOF\n")
    # La tabla de xref apunta al inicio exacto de cada objeto.
    xref = int(first.rsplit(b"startxref\n", 1)[1].split(b"\n")[0])
    entries = first[xref:].split(b"\n")[3:]
    for number, entry in enumerate(entries[:9], start=1):
        offset = int(entry.split(b" ")[0])
        assert first[offset:].startswith(b"%d 0 obj" % number)
    assert json.loads(json.dumps(module.build_documents()[0].metadata))["city"] == "sevilla"
