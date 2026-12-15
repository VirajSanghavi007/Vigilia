import ast
import re
import sys
from collections import defaultdict
from pathlib import Path

root = Path(sys.argv[1]).resolve()
purposes = {}
if len(sys.argv) > 2 and Path(sys.argv[2]).exists():
    for line in Path(sys.argv[2]).read_text(encoding="utf-8").splitlines():
        if "\t" in line:
            k, v = line.split("\t", 1)
            purposes[k.strip()] = v.strip()

py_files = sorted(p for p in (root / "src").rglob("*.py") if "__pycache__" not in p.parts)
py_files += sorted(p for p in (root / "scripts").glob("*.py") if p.name in {"create_user.py", "load_bank_data_postgres.py", "run_detector.py", "generate_bank_data.py", "load_elliptic_memgraph.py"})
py_files = sorted(set(py_files) | {
    root / path for path in purposes
    if path.startswith(("scripts/", "tests/")) and path.endswith(".py") and (root / path).is_file()
})
py_files += sorted((root / "scripts").glob("vigilia_desktop.pyw"))
ts_files = sorted(p for p in (root / "frontend" / "src").rglob("*") if p.suffix in {".ts", ".tsx"})
deploy_files = sorted(root / path for path in purposes if (path.startswith("deploy/") or "/" not in path) and (root / path).is_file())
mods = {}
for p in py_files:
    rel = p.relative_to(root).as_posix()
    if rel.startswith("src/"):
        name = rel[4:-3].replace("/", ".")
        if name.endswith(".__init__"):
            name = name[: -len(".__init__")]
        mods[name] = rel


def first_line(doc):
    if not doc:
        return ""
    for line in doc.strip().splitlines():
        line = line.strip()
        if line:
            return line.rstrip(".") + "."
    return ""


uses = defaultdict(set)
desc = {}
for p in py_files:
    rel = p.relative_to(root).as_posix()
    try:
        tree = ast.parse(p.read_text(encoding="utf-8"))
    except SyntaxError:
        continue
    desc[rel] = first_line(ast.get_docstring(tree))
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.ImportFrom) and node.module:
            base = node.module
            if node.level:
                pkg = rel[4:-3].replace("/", ".").split(".")
                pkg = pkg[: len(pkg) - node.level] if not rel.endswith("__init__.py") else pkg[: len(pkg) - node.level]
                base = ".".join(pkg + [node.module])
            names = [base] + [f"{base}.{a.name}" for a in node.names]
        elif isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        for n in names:
            while n and n not in mods:
                n = n.rpartition(".")[0]
            if n and mods[n] != rel:
                uses[rel].add(mods[n])

imp_re = re.compile(r"""from\s+["'](\.{1,2}/[^"']+)["']""")
for p in ts_files:
    rel = p.relative_to(root).as_posix()
    text = p.read_text(encoding="utf-8")
    m = re.search(r"^\s*/\*\*?\s*\n?\s*\*?\s*(.+)", text)
    desc[rel] = ""
    for spec in imp_re.findall(text):
        target = (p.parent / spec).resolve()
        for cand in [target.with_suffix(".ts"), target.with_suffix(".tsx"), target / "index.ts"]:
            if cand.exists():
                uses[rel].add(cand.relative_to(root).as_posix())
                break

used_by = defaultdict(set)
for a, bs in uses.items():
    for b in bs:
        used_by[b].add(a)

layer_edges = defaultdict(int)
for a, bs in uses.items():
    for b in bs:
        la = a.split("/")[2] if a.startswith("src/vigilia/") and a.count("/") > 2 else a.split("/")[0]
        lb = b.split("/")[2] if b.startswith("src/vigilia/") and b.count("/") > 2 else b.split("/")[0]
        if la != lb:
            layer_edges[(la, lb)] += 1

out = ["# INDEX", "", "Map of the code for people and agents: read this first, then open only the files you need.",
       "Regenerate after adding, removing or renaming files: `python scripts/make_index.py . docs/index_purposes.tsv`; keep one-line purposes current.", "",
       "## Layer graph (arrow = imports, count = file-level imports)", "", "```"]
for (a, b), n in sorted(layer_edges.items()):
    out.append(f"{a} -> {b}  ({n})")
out += ["```", "", "## Files", ""]
groups = defaultdict(list)
for rel in [p.relative_to(root).as_posix() for p in py_files + ts_files + deploy_files]:
    parts = rel.split("/")
    g = "/".join(parts[:3]) if rel.startswith("src/vigilia/") and len(parts) > 3 else "/".join(parts[:-1]) or "repository root"
    groups[g].append(rel)
for g in sorted(groups):
    out += [f"### {g}", ""]
    for rel in groups[g]:
        d = purposes.get(rel) or desc.get(rel) or ""
        line = f"- `{rel}`" + (f": {d}" if d else "")
        out.append(line)
        if uses.get(rel):
            out.append("  - uses: " + ", ".join(f"`{u}`" for u in sorted(uses[rel])))
        if used_by.get(rel):
            out.append("  - used by: " + ", ".join(f"`{u}`" for u in sorted(used_by[rel])))
    out.append("")
(root / "INDEX.md").write_text("\n".join(out).replace("—", ","), encoding="utf-8", newline="\n")
missing = [r for r in desc if not (purposes.get(r) or desc.get(r))]
print(f"{len(py_files)} py, {len(ts_files)} ts, {len(missing)} without a purpose line")
Path(root / ".index_missing.txt").write_text("\n".join(missing), encoding="utf-8")
