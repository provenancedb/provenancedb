from __future__ import annotations
import json
import tempfile
import unittest
from pathlib import Path
from provenancedb.cli import main as cli_main
from provenancedb.psl import parse_psl, validate_schema
from provenancedb.storage import LocalStorageEngine, StorageError
from provenancedb.trust import evaluate_trust_and_lifecycle

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_PSL = REPO_ROOT / "specs" / "v0.1" / "examples" / "resources.psl"
EXAMPLE_RECORDS = REPO_ROOT / "specs" / "v0.1" / "examples" / "records.json"


class TestProvenanceDBCore(unittest.TestCase):
    def test_parse_and_validate_example_psl(self) -> None:
        ast = parse_psl(EXAMPLE_PSL.read_text(encoding="utf-8"))
        self.assertEqual(ast.namespace, "org.provenancedb.examples.resources")
        self.assertEqual([e.name for e in ast.entities], ["Source", "Evidence", "Resource"])

        issues = validate_schema(ast)
        self.assertEqual(issues, [])

        res_entity = ast.entities[2]
        self.assertIsNotNone(res_entity.lifecycle)
        self.assertEqual(res_entity.lifecycle.review_after, "180d")
        self.assertEqual(res_entity.lifecycle.stale_after, "365d")

    def test_schema_validation_catches_errors(self) -> None:
        bad_psl = """
        entity Resource {
          title: text required;
          title: text;
          source: ref MissingEntity;
          trust_score: decimal range(0, 500);
          lifecycle {
            stale_after: 0d;
          }
        }
        """
        ast = parse_psl(bad_psl)
        codes = {i.code for i in validate_schema(ast)}
        self.assertIn("DUPLICATE_FIELD", codes)
        self.assertIn("UNRESOLVED_REFERENCE", codes)
        self.assertIn("TRUST_SCORE_RANGE", codes)
        self.assertIn("INVALID_DURATION", codes)

    def test_storage_import_verify_and_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_dir = Path(tmp) / ".provenancedb"
            engine = LocalStorageEngine(db_dir)
            engine.init("testdb")
            engine.register_schema(EXAMPLE_PSL)

            counts = engine.import_bundle(EXAMPLE_RECORDS, actor="test_suite")
            self.assertEqual(counts, {"Source": 1, "Evidence": 1, "Resource": 1})

            res = engine.get_record("Resource", "res_001")
            self.assertEqual(res["version"], "v1")
            self.assertEqual(res["fields"]["title"], "ExampleDB")

            # Verify bumps version to v2 and appends verified event
            verified = engine.verify_record("Resource", "res_001", reviewer="user_001", confidence=0.96)
            self.assertEqual(verified["version"], "v2")
            self.assertEqual(verified["trust"]["status"], "verified")

            # Check trust explanation
            ev = evaluate_trust_and_lifecycle(verified, review_after="180d", stale_after="365d")
            self.assertEqual(ev.score, 86.5)
            self.assertEqual(ev.level, "trusted")
            self.assertFalse(ev.stale)

            # Create snapshot
            snap = engine.create_snapshot()
            snap_data = json.loads(snap.read_text(encoding="utf-8"))
            self.assertEqual(snap_data["record_count"], 3)
            self.assertEqual(snap_data["event_log_position"], 4)
            self.assertTrue(snap_data["checksum"].startswith("sha256:"))

    def test_broken_reference_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_dir = Path(tmp) / ".provenancedb"
            engine = LocalStorageEngine(db_dir)
            engine.init()
            engine.register_schema(EXAMPLE_PSL)

            with self.assertRaisesRegex(StorageError, "BROKEN_REFERENCE"):
                engine.put_record(
                    {
                        "id": "ev_bad",
                        "type": "Evidence",
                        "fields": {
                            "source": "src_nonexistent",
                            "evidence_type": "documentation",
                        },
                    }
                )

    def test_cli_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_dir = Path(tmp) / ".provenancedb"
            self.assertEqual(cli_main(["--db", str(db_dir), "init"]), 0)
            self.assertEqual(cli_main(["--db", str(db_dir), "schema", "validate", str(EXAMPLE_PSL)]), 0)
            self.assertEqual(cli_main(["--db", str(db_dir), "schema", "apply", str(EXAMPLE_PSL)]), 0)
            self.assertEqual(cli_main(["--db", str(db_dir), "import", str(EXAMPLE_RECORDS)]), 0)
            self.assertEqual(cli_main(["--db", str(db_dir), "record", "explain", "Resource", "res_001"]), 0)


if __name__ == "__main__":
    unittest.main()
