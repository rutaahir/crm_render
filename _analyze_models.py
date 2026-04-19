import ast, os, re, json
from pathlib import Path

repo = Path('flyoci-backend')
models_path = repo / 'core' / 'models.py'
source = models_path.read_text(encoding='utf-8')
tree = ast.parse(source)

models = []
for node in tree.body:
    if isinstance(node, ast.ClassDef):
        is_model = False
        for b in node.bases:
            if isinstance(b, ast.Attribute) and isinstance(b.value, ast.Name) and b.value.id == 'models' and b.attr == 'Model':
                is_model = True
            elif isinstance(b, ast.Name) and b.id == 'Model':
                is_model = True
        if is_model:
            db_table = None
            for child in node.body:
                if isinstance(child, ast.ClassDef) and child.name == 'Meta':
                    for stmt in child.body:
                        if isinstance(stmt, ast.Assign):
                            for t in stmt.targets:
                                if isinstance(t, ast.Name) and t.id == 'db_table':
                                    v = stmt.value
                                    if isinstance(v, ast.Constant) and isinstance(v.value, str):
                                        db_table = v.value
                                    elif isinstance(v, ast.Str):
                                        db_table = v.s
            models.append({'model': node.name, 'db_table': db_table})

exclude_dirs = {'migrations', '.venv', '__pycache__', '.git', 'node_modules'}
results = []
for m in models:
    pat = re.compile(rf'\b{re.escape(m["model"])}\b')
    count = 0
    paths = []
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in exclude_dirs]
        for fn in files:
            p = Path(root) / fn
            rel = p.relative_to(repo).as_posix()
            if rel == 'core/models.py':
                continue
            try:
                text = p.read_text(encoding='utf-8', errors='ignore')
            except Exception:
                continue
            matches = pat.findall(text)
            if matches:
                count += len(matches)
                if len(paths) < 5:
                    paths.append(rel)
    results.append({'model': m['model'], 'db_table': m['db_table'], 'reference_count': count, 'sample_paths': paths})

print(json.dumps(results, indent=2))
