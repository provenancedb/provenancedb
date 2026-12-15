from __future__ import annotations
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
from ..psl import SchemaAST, parse_psl, validate_record_against_entity, validate_schema


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_canonical(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


class StorageError(Exception):
    pass


class LocalStorageEngine:
    """v0.1 local file-mode storage engine (.provenancedb/)."""

    SUBDIRS = ("schemas", "records", "events", "indexes", "vectors", "snapshots")

    def __init__(self, root: str | Path = ".provenancedb"):
        self.root = Path(root)

    @property
    def manifest_path(self) -> Path:
        return self.root / "manifest.json"

    def is_initialized(self) -> bool:
        return self.manifest_path.exists()

    def init(self, name: str = "default") -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        for sub in self.SUBDIRS:
            (self.root / sub).mkdir(parents=True, exist_ok=True)
        if not self.manifest_path.exists():
            manifest = {
                "format_version": "0.1.0",
                "database_name": name,
                "created_at": utc_now_iso(),
                "updated_at": utc_now_iso(),
                "event_count": 0,
                "record_count": 0,
                "schemas": [],
            }
            self._write_json(self.manifest_path, manifest)
            self._rebuild_indexes()
        return self.root

    def _require_init(self) -> None:
        if not self.is_initialized():
            raise StorageError(f"ProvenanceDB store not initialized at {self.root}. Run 'provenancedb init' first.")

    @staticmethod
    def _write_json(path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def _read_json(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def register_schema(self, psl_path: str | Path) -> SchemaAST:
        self._require_init()
        src_path = Path(psl_path)
        source_text = src_path.read_text(encoding="utf-8")
        ast = parse_psl(source_text)
        issues = validate_schema(ast)
        if issues:
            raise StorageError(f"Schema validation failed: {[i.to_dict() for i in issues]}")

        dest = self.root / "schemas" / src_path.name
        dest.write_text(source_text, encoding="utf-8")

        manifest = self._read_json(self.manifest_path)
        if src_path.name not in manifest["schemas"]:
            manifest["schemas"].append(src_path.name)
            manifest["updated_at"] = utc_now_iso()
            self._write_json(self.manifest_path, manifest)

        for ent in ast.entities:
            (self.root / "records" / ent.name).mkdir(parents=True, exist_ok=True)
        return ast

    def load_combined_schema(self) -> SchemaAST:
        self._require_init()
        combined = SchemaAST()
        schema_dir = self.root / "schemas"
        for psl_file in sorted(schema_dir.glob("*.psl")):
            ast = parse_psl(psl_file.read_text(encoding="utf-8"))
            if ast.namespace and not combined.namespace:
                combined.namespace = ast.namespace
            combined.entities.extend(ast.entities)
            combined.types.extend(ast.types)
            combined.enums.extend(ast.enums)
            combined.policies.extend(ast.policies)
        return combined

    def existing_ids_by_type(self) -> Dict[str, Set[str]]:
        ids: Dict[str, Set[str]] = {}
        records_root = self.root / "records"
        if not records_root.exists():
            return ids
        for ent_dir in records_root.iterdir():
            if ent_dir.is_dir():
                ids[ent_dir.name] = {p.stem for p in ent_dir.glob("*.json")}
        return ids

    def _next_version(self, current_version: Optional[str]) -> str:
        if not current_version or not current_version.startswith("v"):
            return "v1"
        return f"v{int(current_version[1:]) + 1}"

    def _append_event(self, event_type: str, record_id: str, entity_type: str, actor: str, payload: Any) -> Dict[str, Any]:
        manifest = self._read_json(self.manifest_path)
        seq = int(manifest.get("event_count", 0)) + 1
        now = utc_now_iso()
        year = now[:4]
        log_file = self.root / "events" / year / "eventlog-0001.jsonl"
        log_file.parent.mkdir(parents=True, exist_ok=True)

        event = {
            "event_id": f"evt_{seq:04d}",
            "event_type": event_type,
            "record_id": record_id,
            "entity_type": entity_type,
            "actor": actor,
            "timestamp": now,
            "payload_hash": sha256_canonical(payload),
        }
        with log_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, sort_keys=True) + "\n")

        manifest["event_count"] = seq
        manifest["updated_at"] = now
        self._write_json(self.manifest_path, manifest)
        return event

    def put_record(
        self,
        record: Dict[str, Any],
        actor: str = "system",
        event_type: Optional[str] = None,
        validate_refs: bool = True,
    ) -> Dict[str, Any]:
        """Execute 4-step durability pipeline: validate -> append event -> materialize record -> update indexes."""
        self._require_init()
        rec_id = record.get("id")
        ent_type = record.get("type")
        if not rec_id or not ent_type:
            raise StorageError("Record must include non-empty 'id' and 'type'.")

        schema = self.load_combined_schema()
        entity_decl = next((e for e in schema.entities if e.name == ent_type), None)
        if entity_decl is None:
            raise StorageError(f"Unknown entity type '{ent_type}'. Register a .psl schema defining it first.")

        # Step 1: Validate
        ref_map = self.existing_ids_by_type() if validate_refs else None
        issues = validate_record_against_entity(record, entity_decl, existing_ids_by_type=ref_map)
        if issues:
            raise StorageError(f"Record '{rec_id}' failed validation: {[i.to_dict() for i in issues]}")

        rec_path = self.root / "records" / ent_type / f"{rec_id}.json"
        existed = rec_path.exists()
        prev = self._read_json(rec_path) if existed else {}
        now = utc_now_iso()

        materialized = {
            "id": rec_id,
            "type": ent_type,
            "version": record.get("version") if (not existed and record.get("version")) else self._next_version(prev.get("version")),
            "fields": record.get("fields", {}),
            "provenance": record.get("provenance", {}),
            "trust": record.get("trust", {}),
            "created_at": prev.get("created_at") or record.get("created_at") or now,
            "updated_at": now if existed else (record.get("updated_at") or now),
        }

        # Step 2: Append event
        ev_name = event_type or ("record_updated" if existed else "record_created")
        self._append_event(ev_name, rec_id, ent_type, actor, materialized)

        # Step 3: Materialize record
        self._write_json(rec_path, materialized)

        # Step 4: Update indexes and manifest count
        self._rebuild_indexes()
        return materialized

    def get_record(self, entity_type: str, record_id: str) -> Dict[str, Any]:
        self._require_init()
        rec_path = self.root / "records" / entity_type / f"{record_id}.json"
        if not rec_path.exists():
            raise StorageError(f"Record {entity_type}/{record_id} not found.")
        return self._read_json(rec_path)

    def list_records(self, entity_type: Optional[str] = None) -> List[Dict[str, Any]]:
        self._require_init()
        results: List[Dict[str, Any]] = []
        records_root = self.root / "records"
        dirs = [records_root / entity_type] if entity_type else sorted(records_root.iterdir())
        for d in dirs:
            if d.is_dir():
                for p in sorted(d.glob("*.json")):
                    results.append(self._read_json(p))
        return results

    def import_bundle(self, bundle_path: str | Path, actor: str = "importer") -> Dict[str, int]:
        """Ingest bundled JSON (e.g. specs/v0.1/examples/records.json) in dependency order."""
        self._require_init()
        data = self._read_json(Path(bundle_path))
        counts: Dict[str, int] = {}

        # Order Sources first, then Evidence, then remaining entity groups
        ordered_keys = []
        for preferred in ("sources", "evidence", "resources"):
            if preferred in data:
                ordered_keys.append(preferred)
        for k in data.keys():
            if k not in ordered_keys:
                ordered_keys.append(k)

        for key in ordered_keys:
            items = data[key]
            if not isinstance(items, list):
                continue
            for item in items:
                rec = self.put_record(item, actor=actor, event_type="record_imported")
                t = rec["type"]
                counts[t] = counts.get(t, 0) + 1
        return counts

    def verify_record(
        self,
        entity_type: str,
        record_id: str,
        reviewer: str,
        confidence: float = 0.95,
        note: str = "Verified via CLI",
    ) -> Dict[str, Any]:
        rec = self.get_record(entity_type, record_id)
        now = utc_now_iso()
        trust = dict(rec.get("trust", {}))
        trust["status"] = "verified"
        trust["confidence"] = confidence
        trust["last_verified_at"] = now
        trust["reviewed_by"] = reviewer
        trust["review_note"] = note
        rec["trust"] = trust
        return self.put_record(rec, actor=reviewer, event_type="verified")

    def _rebuild_indexes(self) -> None:
        records = self.list_records()
        by_type: Dict[str, List[str]] = {}
        by_source: Dict[str, List[str]] = {}
        by_trust: List[Dict[str, Any]] = []
        by_updated: List[Dict[str, Any]] = []

        for r in records:
            rid = r["id"]
            rtype = r["type"]
            by_type.setdefault(rtype, []).append(rid)

            src = r.get("provenance", {}).get("source") or r.get("fields", {}).get("source")
            if isinstance(src, str):
                by_source.setdefault(src, []).append(rid)

            score = r.get("fields", {}).get("trust_score", r.get("trust", {}).get("score"))
            status = r.get("trust", {}).get("status", "unverified")
            by_trust.append({"id": rid, "type": rtype, "score": score, "status": status})
            by_updated.append({"id": rid, "type": rtype, "updated_at": r.get("updated_at")})

        by_trust.sort(key=lambda x: (x["score"] is not None, x["score"] or 0), reverse=True)
        by_updated.sort(key=lambda x: x["updated_at"] or "", reverse=True)

        idx_dir = self.root / "indexes"
        self._write_json(idx_dir / "by-type.idx", by_type)
        self._write_json(idx_dir / "by-source.idx", by_source)
        self._write_json(idx_dir / "by-trust.idx", by_trust)
        self._write_json(idx_dir / "by-updated.idx", by_updated)

        manifest = self._read_json(self.manifest_path)
        manifest["record_count"] = len(records)
        self._write_json(self.manifest_path, manifest)

    def create_snapshot(self) -> Path:
        self._require_init()
        manifest = self._read_json(self.manifest_path)
        records = self.list_records()
        now = utc_now_iso()
        date_slug = now[:10]
        snap_path = self.root / "snapshots" / f"snapshot-{date_slug}.json"
        if snap_path.exists():
            snap_path = self.root / "snapshots" / f"snapshot-{now.replace(':', '-')}.json"

        payload = {
            "generated_at": now,
            "format_version": manifest["format_version"],
            "schemas": manifest["schemas"],
            "record_count": len(records),
            "event_log_position": manifest["event_count"],
            "records": records,
        }
        payload["checksum"] = sha256_canonical(payload)
        self._write_json(snap_path, payload)
        return snap_path
