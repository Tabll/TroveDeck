"""Pinned BGE-M3 dense + learned lexical weights, CPU, one priority queue."""

import asyncio
import hashlib
import itertools
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

ROOT = Path(os.environ.get("MODEL_ROOT", "/model"))
REVISION = os.environ["KB_EMBEDDING_REVISION"]
queue = asyncio.PriorityQueue(maxsize=16)
sequence = itertools.count()
ready = False


def load():
    global tokenizer, encoder, sparse, torch
    import torch
    from transformers import AutoModel, AutoTokenizer

    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    manifest = json.loads((ROOT / "manifest.json").read_text())
    if manifest["revision"] != REVISION:
        raise RuntimeError("model_revision_mismatch")
    required = {
        "config.json",
        "tokenizer_config.json",
        "special_tokens_map.json",
        "tokenizer.json",
        "sentencepiece.bpe.model",
        "sparse_linear.pt",
        "pytorch_model.bin",
    }
    if set(manifest["sha256"]) != required:
        raise RuntimeError("model_manifest_incomplete")
    for name in required:
        checksum = hashlib.sha256()
        with (ROOT / name).open("rb") as stream:
            while block := stream.read(1024 * 1024):
                checksum.update(block)
        if checksum.hexdigest() != manifest["sha256"][name]:
            raise RuntimeError("model_file_integrity_error")
    tokenizer = AutoTokenizer.from_pretrained(ROOT, local_files_only=True, trust_remote_code=False)
    encoder = AutoModel.from_pretrained(ROOT, local_files_only=True, trust_remote_code=False).eval()
    sparse = torch.nn.Linear(encoder.config.hidden_size, 1)
    sparse.load_state_dict(torch.load(ROOT / "sparse_linear.pt", map_location="cpu", weights_only=True))
    sparse.eval()


def encode(texts):
    inputs = tokenizer(texts, padding=True, truncation=False, return_tensors="pt")
    if inputs.input_ids.shape[1] > 2048:
        raise ValueError("input_token_limit")
    with torch.inference_mode():
        hidden = encoder(**inputs).last_hidden_state
        dense = torch.nn.functional.normalize(hidden[:, 0], p=2, dim=-1)
        lexical = torch.relu(sparse(hidden)).squeeze(-1)
    blocked = {tokenizer.cls_token_id, tokenizer.eos_token_id, tokenizer.pad_token_id, tokenizer.unk_token_id}
    result = []
    for i in range(len(texts)):
        weights = {}
        for token, weight, mask in zip(
            inputs.input_ids[i].tolist(), lexical[i].tolist(), inputs.attention_mask[i].tolist(), strict=True
        ):
            if mask and token not in blocked and weight > 0:
                weights[str(token)] = max(weights.get(str(token), 0), weight)
        result.append({"dense": dense[i].tolist(), "sparse": weights})
    return {"revision": REVISION, "items": result}


async def process():
    while True:
        _, _, texts, future = await queue.get()
        try:
            if not future.cancelled():
                result = await asyncio.to_thread(encode, texts)
                if not future.done():
                    future.set_result(result)
        except Exception as error:
            if not future.done():
                future.set_exception(error)
        finally:
            queue.task_done()


@asynccontextmanager
async def lifespan(app):
    global ready
    await asyncio.to_thread(load)
    ready = True
    task = asyncio.create_task(process())
    yield
    task.cancel()
    ready = False


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class Request(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=4)
    priority: str = "query"


@app.get("/healthz")
def health():
    if not ready:
        raise HTTPException(503, "loading")
    return {"status": "ready", "revision": REVISION, "queue": queue.qsize(), "device": "cpu"}


@app.post("/embed")
async def embed(data: Request):
    if any(not s or len(s) > 6000 for s in data.texts):
        raise HTTPException(422, "text_length_limit")
    future = asyncio.get_running_loop().create_future()
    try:
        queue.put_nowait((0 if data.priority == "query" else 1, next(sequence), data.texts, future))
    except asyncio.QueueFull:
        raise HTTPException(429, "queue_full") from None
    try:
        return await asyncio.wait_for(future, timeout=150)
    except TimeoutError:
        raise HTTPException(503, "model_busy") from None
    except ValueError:
        raise HTTPException(422, "input_token_limit") from None
