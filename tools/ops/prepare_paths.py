from pathlib import Path

root = Path("/srv/knowledgecenter")
root.mkdir(mode=0o750, exist_ok=True)
for name in [
    "app",
    "source",
    "backups",
    "model",
    "private",
    "data",
    "data/postgres18",
    "data/qdrant",
    "reports",
]:
    path = root / name
    path.mkdir(parents=True, mode=0o700 if name == "private" else 0o750, exist_ok=True)
print("Created KnowledgeCenter directories under /srv/knowledgecenter")
