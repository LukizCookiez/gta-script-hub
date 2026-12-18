from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--source", type=Path, default=Path(r"D:\opencode\macro-sanandreas")
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    artifacts = root / "artifacts" / "migration"
    before = json.loads((artifacts / "source-before.json").read_text(encoding="utf-8"))
    after = {
        str(p.relative_to(args.source)).replace("\\", "/"): digest(p)
        for p in args.source.rglob("*")
        if p.is_file()
        and not any(
            part in {"build", "dist", "__pycache__", ".git"}
            for part in p.relative_to(args.source).parts
        )
    }
    changed = [
        name
        for name in before.keys() | after.keys()
        if before.get(name) != after.get(name)
    ]
    copied = {
        f"assets/{p.name}": digest(p) == digest(args.source / "assets" / p.name)
        for p in (root / "assets" / "autofish").glob("*.png")
    }
    copied["config.json"] = (
        digest(root / "data" / "autofish-config.json") == before["config.json"]
    )
    source_ast = ast.parse(
        (args.source / "autofish" / "bot.py").read_text(encoding="utf-8")
    )
    migrated_ast = ast.parse((root / "autofish" / "bot.py").read_text(encoding="utf-8"))

    def logic(tree):
        return [
            ast.dump(node, include_attributes=False)
            for node in tree.body
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        ]

    unchanged_logic = logic(source_ast) == logic(migrated_ast)
    report = {
        "ok": not changed and all(copied.values()) and unchanged_logic,
        "source_files_checked": len(before),
        "source_changed": changed,
        "copied_hashes_match": copied,
        "bot_classes_and_functions_unchanged": unchanged_logic,
        "excluded": [
            "build/",
            "dist/",
            "AutoFishing.spec",
            "selftest.log",
            "autofish/gui.py",
            "autofish/runner.py",
            "autofish/cli.py",
        ],
    }
    (artifacts / "source-after.json").write_text(
        json.dumps(after, indent=2), encoding="utf-8"
    )
    (artifacts / "verification.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))
    if not report["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
