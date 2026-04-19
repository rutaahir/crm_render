import ast, os, re
from pathlib import Path

repo = Path('flyoci-backend')
models_path = repo / 'core' / 'models.py'
source = models_path.read_text(encoding='utf-8')
tree = ast.parse(source)
models = []
for node in tree.body:
    if isinstance(node, ast.ClassDef):
        is_model = any((isinstance(b, ast.Attribute) and isinstance(b.value, ast.Name) and b.value.id=='models' and b.attr=='Model') or (isinstance(b, ast.Name) and b.id=='Model') for b in node.bases)
        if not is_model:
            continue
        db_table = None
        for child in node.body:
            if isinstance(child, ast.ClassDef) and child.name=='Meta':
                for stmt in child.body:
                    if isinstance(stmt, ast.Assign):
                        for t in stmt.targets:
                            if isinstance(t, ast.Name) and t.id=='db_table' and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                                db_table = stmt.value.value
        models.append((node.name, db_table))

exclude_dirs = {'migrations', '.venv', '__pycache__', '.git', 'node_modules'}
rows = []
for name, dbt in models:
    pat = re.compile(rf'\b{re.escape(name)}\b')
    count = 0
    files = []
    for root, dirs, fs in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in exclude_dirs]
        for fn in fs:
            p = Path(root)/fn
            rel = p.relative_to(repo).as_posix()
            if rel == 'core/models.py':
                continue
            txt = p.read_text(encoding='utf-8', errors='ignore')
            m = pat.findall(txt)
            if m:
                count += len(m)
                if len(files) < 3:
                    files.append(rel)
    rows.append((name, dbt, count, files))

print('LIKELY_USED')
for r in sorted([x for x in rows if x[2] >= 10], key=lambda x: -x[2]):
    print(f'- model={r[0]}; db_table={r[1]}; reference_count={r[2]}; sample_paths={r[3]}')
print('LIGHTLY_USED')
for r in sorted([x for x in rows if 3 <= x[2] <= 9], key=lambda x: -x[2]):
    print(f'- model={r[0]}; db_table={r[1]}; reference_count={r[2]}; sample_paths={r[3]}')
print('POTENTIALLY_UNUSED')
for r in sorted([x for x in rows if x[2] <= 2], key=lambda x: x[0]):
    print(f'- model={r[0]}; db_table={r[1]}; reference_count={r[2]}; sample_paths={r[3]}')
