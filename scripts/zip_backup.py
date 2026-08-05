"""Create a clean zip backup excluding pycache, .env, .pyc."""
import zipfile, os

root = r"F:\yuri_game"
out = r"F:\yuri_game_v3.zip"
exclude_dirs = {"__pycache__"}

with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in exclude_dirs]
        for fn in filenames:
            if fn.endswith(".pyc") or fn == ".env":
                continue
            full = os.path.join(dirpath, fn)
            arc = os.path.relpath(full, os.path.dirname(root))
            zf.write(full, arc)

size_kb = os.path.getsize(out) / 1024
print(f"Created {out} ({size_kb:.1f} KB)")
