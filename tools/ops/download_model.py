"""Start revision-pinned model download; no model code is executed."""

import subprocess
from pathlib import Path

script = r"""
import hashlib,json,time,urllib.request
from pathlib import Path
revision='5617a9f61b028005a4858fdac845db406aefb181'
root=Path('/srv/knowledgecenter/model')
files=['config.json','tokenizer_config.json','special_tokens_map.json','tokenizer.json','sentencepiece.bpe.model','sparse_linear.pt','pytorch_model.bin']
hashes={}
for name in files:
    target=root/name
    if not target.exists():
        url='https://huggingface.co/BAAI/bge-m3/resolve/'+revision+'/'+name
        temporary=root/(name+'.partial')
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url,timeout=60) as response,temporary.open('wb') as stream:
                    while block:=response.read(1024*1024):stream.write(block)
                temporary.replace(target)
                break
            except Exception as error:
                print(name,type(error).__name__,flush=True)
                if attempt==2:raise
                time.sleep(5)
    checksum=hashlib.sha256()
    with target.open('rb') as stream:
        while block:=stream.read(1024*1024):checksum.update(block)
    hashes[name]=checksum.hexdigest()
    target.chmod(0o644)
    print(name,target.stat().st_size,flush=True)
(root/'manifest.json').write_text(json.dumps({'model':'BAAI/bge-m3','revision':revision,'sha256':hashes},indent=2))
root.chmod(0o755)
print('MODEL_DOWNLOAD_COMPLETE',flush=True)
"""
path = Path("/srv/knowledgecenter/download_model.py")
path.write_text(script)
with open("/srv/knowledgecenter/reports/model-download.log", "a") as log:
    process = subprocess.Popen(["python3", str(path)], stdout=log, stderr=log, start_new_session=True)
print("Model download PID:", process.pid)
