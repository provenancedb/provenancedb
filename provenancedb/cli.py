from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path
from .psl import parse_psl, validate_schema
from .storage import LocalStorageEngine, StorageError
from .trust import evaluate_trust_and_lifecycle


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="provenancedb",
        description="ProvenanceDB CLI — Trust Every Fact. Trace Every Source.",
    )
    parser.add_argument(
        "--db",
        default=".provenancedb",
        help="Path to local .provenancedb directory (default: .provenancedb)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser("init", help="Initialize a local .provenancedb store")
    p_init.add_argument("--name", default="default", help="Database name")

    # schema
    p_schema = sub.add_parser("schema", help="Schema operations")
    schema_sub = p_schema.add_subparsers(dest="schema_cmd", required=True)
    p_val = schema_sub.add_parser("validate", help="Validate a .psl schema file")
    p_val.add_argument("file", help="Path to .psl schema file")
    p_reg = schema_sub.add_parser("apply", help="Validate and register a .psl schema into the store")
    p_reg.add_argument("file", help="Path to .psl schema file")

    # import
    p_imp = sub.add_parser("import", help="Import records from a JSON bundle")
    p_imp.add_argument("file", help="Path to records JSON file")
    p_imp.add_argument("--actor", default="cli_importer", help="Actor attribution ID")

    # record
    p_rec = sub.add_parser("record", help="Inspect or verify stored records")
    rec_sub = p_rec.add_subparsers(dest="record_cmd", required=True)

    p_get = rec_sub.add_parser("get", help="Fetch a record by entity type and ID")
    p_get.add_argument("entity", help="Entity type (e.g. Resource)")
    p_get.add_argument("id", help="Record ID (e.g. res_001)")

    p_exp = rec_sub.add_parser("explain", help="Evaluate trust score and lifecycle freshness")
    p_exp.add_argument("entity", help="Entity type (e.g. Resource)")
    p_exp.add_argument("id", help="Record ID (e.g. res_001)")

    p_ver = rec_sub.add_parser("verify", help="Mark a record as verified with reviewer attribution")
    p_ver.add_argument("entity", help="Entity type")
    p_ver.add_argument("id", help="Record ID")
    p_ver.add_argument("--reviewer", required=True, help="Reviewer actor ID")
    p_ver.add_argument("--confidence", type=float, default=0.95, help="Reviewer confidence (0.0-1.0)")
    p_ver.add_argument("--note", default="Verified via CLI", help="Verification note")

    # snapshot
    p_snap = sub.add_parser("snapshot", help="Snapshot operations")
    snap_sub = p_snap.add_subparsers(dest="snapshot_cmd", required=True)
    snap_sub.add_parser("create", help="Create a point-in-time snapshot")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    engine = LocalStorageEngine(args.db)

    try:
        if args.command == "init":
            path = engine.init(name=args.name)
            print(f"Initialized ProvenanceDB store at {path}")
            return 0

        if args.command == "schema":
            if args.schema_cmd == "validate":
                source = Path(args.file).read_text(encoding="utf-8")
                ast = parse_psl(source)
                issues = validate_schema(ast)
                if issues:
                    print(json.dumps({"valid": False, "issues": [i.to_dict() for i in issues]}, indent=2))
                    return 1
                print(
                    json.dumps(
                        {
                            "valid": True,
                            "namespace": ast.namespace,
                            "entities": [e.name for e in ast.entities],
                        },
                        indent=2,
                    )
                )
                return 0
            if args.schema_cmd == "apply":
                ast = engine.register_schema(args.file)
                print(f"Applied schema '{args.file}' ({len(ast.entities)} entities)")
                return 0

        if args.command == "import":
            counts = engine.import_bundle(args.file, actor=args.actor)
            print(json.dumps({"imported": counts}, indent=2))
            return 0

        if args.command == "record":
            if args.record_cmd == "get":
                rec = engine.get_record(args.entity, args.id)
                print(json.dumps(rec, indent=2))
                return 0
            if args.record_cmd == "explain":
                rec = engine.get_record(args.entity, args.id)
                schema = engine.load_combined_schema()
                ent_decl = next((e for e in schema.entities if e.name == args.entity), None)
                rev_after = ent_decl.lifecycle.review_after if (ent_decl and ent_decl.lifecycle) else None
                stale_after = ent_decl.lifecycle.stale_after if (ent_decl and ent_decl.lifecycle) else None
                ev = evaluate_trust_and_lifecycle(rec, review_after=rev_after, stale_after=stale_after)
                print(json.dumps(ev.to_dict(), indent=2))
                return 0
            if args.record_cmd == "verify":
                rec = engine.verify_record(
                    args.entity,
                    args.id,
                    reviewer=args.reviewer,
                    confidence=args.confidence,
                    note=args.note,
                )
                print(json.dumps(rec, indent=2))
                return 0

        if args.command == "snapshot" and args.snapshot_cmd == "create":
            snap = engine.create_snapshot()
            print(f"Created snapshot at {snap}")
            return 0

    except (StorageError, Exception) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
