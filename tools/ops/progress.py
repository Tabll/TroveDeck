from pathlib import Path

for name in ["model-download.log", "build.log"]:
    path = Path("/srv/knowledgecenter/reports") / name
    if path.exists():
        print(name, "\n".join(path.read_text(errors="replace").splitlines()[-6:]))
model = Path("/srv/knowledgecenter/model")
print("model_bytes", sum(f.stat().st_size for f in model.glob("*") if f.is_file()))
