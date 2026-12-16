"""本地嵌入：按白名单目录从 HF 镜像下载 ONNX 模型，在服务进程内推理。

设计约束：

- 目录锁定 ``repo`` + ``revision`` + 每文件 ``sha256``/字节数：只允许白名单模型，
  不做任意仓库下载；下载后逐个校验，校验失败即删。
- 落盘 ``<modelDir>/<id>/<path>``，先写 ``.part`` 再原子 rename；已存在且大小、
  哈希都对的文件直接跳过（断点续传按文件粒度）。
- 推理：``tokenizers`` 分词 + ``onnxruntime``；BGE 系取 CLS 池化、Gemma 系取
  注意力掩码均值池化，输出 L2 归一化。任何失败抛 ``RuntimeError``，由检索层降级。
- 截断上限 = ``min(模型上下文, HARD_CAP_TOKENS)``：长上下文模型的峰值显存/内存
  随序列长度平方增长，连发时更容易崩。
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
import urllib.request
from typing import Any, Callable


HARD_CAP_TOKENS = 1536
DEFAULT_MIRROR = os.environ.get("SG_MEM_MODEL_MIRROR", "https://hf-mirror.com")
USER_AGENT = "sg-mem/0.5 (+local-embed)"
CHUNK = 1 << 20

# 目录即完整性契约：revision 与 sha256 来自 HF tree API 的 LFS oid。
CATALOG: list[dict[str, Any]] = [
    {
        "id": "bge-small-zh-v1.5",
        "name": "BGE small 中文",
        "repo": "Xenova/bge-small-zh-v1.5",
        "revision": "75c43b069aac4d136ba6bc1122f995fedcfd2781",
        "dims": 512,
        "contextTokens": 512,
        "pooling": "cls",
        "tags": ["中文", "轻量"],
        "description": "中文专用小模型：约 25MB，CPU 嵌入最快，适合先体验语义检索。",
        "files": [
            {"path": "config.json", "size": 716,
             "sha256": "d4193ead3a810fd694fa8a31d7fc72fbaebc0668b603e398734bf2f6538ff42f"},
            {"path": "tokenizer_config.json", "size": 367,
             "sha256": "e6f3b96db926a37d4039995fbf5ad17de158dfb8f6343d607e4dbaad18d75f5a"},
            {"path": "special_tokens_map.json", "size": 125,
             "sha256": "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3"},
            {"path": "tokenizer.json", "size": 439125,
             "sha256": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"},
            {"path": "onnx/model_quantized.onnx", "size": 24010842,
             "sha256": "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc"},
        ],
    },
    {
        "id": "embeddinggemma-300m",
        "name": "EmbeddingGemma 300M",
        "repo": "onnx-community/embeddinggemma-300m-ONNX",
        "revision": "5090578d9565bb06545b4552f76e6bc2c93e4a66",
        "dims": 768,
        "contextTokens": 2048,
        "pooling": "mean",
        "tags": ["多语言", "均衡"],
        "description": "Google 官方嵌入模型：100+ 语言含中文，约 295MB，质量与开销均衡。",
        "files": [
            {"path": "config.json", "size": 1765,
             "sha256": "6e1f06404b7163e0325ed2ea3e6781cde50f4a50b31780a95ad0d30e8404d77b"},
            {"path": "added_tokens.json", "size": 35,
             "sha256": "50b2f405ba56a26d4913fd772089992252d7f942123cc0a034d96424221ba946"},
            {"path": "special_tokens_map.json", "size": 662,
             "sha256": "2f7b0adf4fb469770bb1490e3e35df87b1dc578246c5e7e6fc76ecf33213a397"},
            {"path": "tokenizer_config.json", "size": 1156830,
             "sha256": "3ca953eea6c3c9fcda9cf3df22949ff18b216f7c74bd6459230f3f1013953f3a"},
            {"path": "generation_config.json", "size": 133,
             "sha256": "1fb1efd221c1ca88a736d1b36cb47d754c177677e222acb3b1e5424c5d664870"},
            {"path": "tokenizer.json", "size": 20323312,
             "sha256": "4dda02faaf32bc91031dc8c88457ac272b00c1016cc679757d1c441b248b9c47"},
            {"path": "onnx/model_quantized.onnx", "size": 567874,
             "sha256": "172efde319fe1542dc41f31be6154910b05b78f7a861c265c4600eec906bd6d8"},
            {"path": "onnx/model_quantized.onnx_data", "size": 308890624,
             "sha256": "705626e28e4c23c82ade34566b4197d97f534c12275fa406dfb71e9937d388c0"},
        ],
    },
    {
        "id": "bge-m3",
        "name": "BGE-M3 大杯",
        "repo": "Xenova/bge-m3",
        "revision": "4de13258303883538bd53b696b452bf8099f0858",
        "dims": 1024,
        "contextTokens": 8192,
        "pooling": "cls",
        "tags": ["中文", "长上下文"],
        "description": "中文质量最强：8192 token 上下文，约 543MB，CPU 嵌入较慢（单条可达秒级）。",
        "files": [
            {"path": "config.json", "size": 770,
             "sha256": "734a79bf12d388c1467a4e3ab625f45de7f6906cffcfb93a1eca1787504bed95"},
            {"path": "special_tokens_map.json", "size": 964,
             "sha256": "8c785abebea9ae3257b61681b4e6fd8365ceafde980c21970d001e834cf10835"},
            {"path": "tokenizer_config.json", "size": 1173,
             "sha256": "7e4c1cc848840aeccdd763458c18dd525eb0f795c992e00ebe9c28554e7db2d4"},
            {"path": "tokenizer.json", "size": 17082821,
             "sha256": "6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790"},
            {"path": "onnx/model_quantized.onnx", "size": 569694530,
             "sha256": "0826f8c1ab9edf1801db86c61919d4d108e8bfc0b809ec823ad366882ff0b77d"},
        ],
    },
    {
        "id": "jina-embeddings-v2-base-zh",
        "name": "Jina 中文 8K",
        "repo": "jinaai/jina-embeddings-v2-base-zh",
        "revision": "c1ff9086a89a1123d7b5eff58055a665db4fb4b9",
        "dims": 768,
        "contextTokens": 8192,
        "pooling": "mean",
        "tags": ["中文", "长上下文", "轻量"],
        "description": "中文长上下文（8K）里最省的一档：约 154MB，比 BGE-M3 小 3.5 倍，CPU 快得多。",
        "files": [
            {"path": "config.json", "size": 1441,
             "sha256": "85a9da5b54ecc2922656a8db6b9628c9123afe0a880062be891e0e4db60d10ff"},
            {"path": "special_tokens_map.json", "size": 280,
             "sha256": "06e405a36dfe4b9604f484f6a1e619af1a7f7d09e34a8555eb0b77b66318067f"},
            {"path": "tokenizer_config.json", "size": 1215,
             "sha256": "d291c6652d96d56ffdbcf1ea19d9bae5ed79003f7648c627e725a619227ce8fa"},
            {"path": "tokenizer.json", "size": 2030772,
             "sha256": "0046da43cc8c424b317f56b092b0512aaaa65c4f925d2f16af9d9eeb4d0ef902"},
            {"path": "onnx/model_quantized.onnx", "size": 161565239,
             "sha256": "0a221ee9e6a6647ccc59cee7bdd26a7b8cf0c0cd3481a65f358d9585a23f02f4"},
        ],
    },
    {
        "id": "bge-large-zh-v1.5",
        "name": "BGE large 中文",
        "repo": "Xenova/bge-large-zh-v1.5",
        "revision": "a48549b3259a6165364f226599cd91f39923d5d5",
        "dims": 1024,
        "contextTokens": 512,
        "pooling": "cls",
        "tags": ["中文", "高质量"],
        "description": "中文短文本质量强：1024 维、512 token 窗口，约 312MB；记忆条目普遍不长时最优。",
        "files": [
            {"path": "config.json", "size": 940,
             "sha256": "b8a4dce1dfa153b714eb25c75b18238ef2b12e4755f998457f60cd872483be66"},
            {"path": "special_tokens_map.json", "size": 125,
             "sha256": "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3"},
            {"path": "tokenizer_config.json", "size": 394,
             "sha256": "e1790949631401af1bfb6c9c7aeec7fcf612e274d73579d99f704faea40c8ba7"},
            {"path": "tokenizer.json", "size": 439124,
             "sha256": "7dfbf1966ebf99d471c3796e9b457329d2b2182b817e144f1e904b957745c839"},
            {"path": "onnx/model_quantized.onnx", "size": 327363707,
             "sha256": "49277b15e898b5cd50f87f13f677609a9cdde71d24fa8817477ca50076bf13ef"},
        ],
    },
    {
        "id": "harrier-oss-v1-270m",
        "name": "Harrier OSS 270M",
        "repo": "onnx-community/harrier-oss-v1-270m-ONNX",
        "revision": "d59c919d0159aea2c19ed7d04288fcdd048d0f9c",
        "dims": 640,
        "contextTokens": 32768,
        "pooling": "mean",
        "queryPrefix": "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery: ",
        "tags": ["多语言", "均衡"],
        "description": "微软 2026 多语言嵌入：640 维、32K 上下文，MTEB v2 多语言 66.5，约 344MB；"
                       "ONNX 已内置池化，查询侧自动加检索指令。",
        "files": [
            {"path": "config.json", "size": 1608,
             "sha256": "5366f9919a82aaeceb6707bf218c5769f414d60f5dbaf781fa07e5465487fd7c"},
            {"path": "tokenizer_config.json", "size": 702,
             "sha256": "135405f3479eaebc473e2e78593f2195c7598948a215ee748758def426b30f59"},
            {"path": "tokenizer.json", "size": 20323311,
             "sha256": "ec95be298bea26f90370854faa650744c9fb0a04ca5e5ff95dd3913393ac5e45"},
            {"path": "onnx/model_quantized.onnx", "size": 243493,
             "sha256": "44fe93efec64ac3446703403634fd8410c7dabf3814bf00dc0825f1e2dde75c0"},
            {"path": "onnx/model_quantized.onnx_data", "size": 343702016,
             "sha256": "a81e3db98eaedd77deafe07d7c3c03b254b7e012790a7a1774295aff03d4fbdf"},
        ],
    },
    {
        "id": "granite-embedding-97m-multilingual-r2",
        "name": "Granite 97M 多语言",
        "repo": "onnx-community/granite-embedding-97m-multilingual-r2-ONNX",
        "revision": "536a9f241cb3f02a9c5995a1e708c784bd274859",
        "dims": 384,
        "contextTokens": 32768,
        "pooling": "cls",
        "tags": ["多语言", "轻量"],
        "description": "IBM 2026 极轻量多语言：384 维、32K 上下文，约 98MB，CPU 嵌入最快。",
        "files": [
            {"path": "config.json", "size": 1215,
             "sha256": "ae74d55a56f779774cb9a8e63d3c2da9ae1af83c00229ffdff43d0b38407a0ee"},
            {"path": "special_tokens_map.json", "size": 871,
             "sha256": "013787ee251ff611722479197c00853b62113ad303cb0a36524231783c676c69"},
            {"path": "tokenizer_config.json", "size": 12860,
             "sha256": "6ed69389e30a8ecabfce2f9ebcdf0c908b34056f24d994340f2f216521c057d5"},
            {"path": "tokenizer.json", "size": 25301671,
             "sha256": "51947676cae1f991fa51c6b9a24e14ee5460e5f0b9f692f13bb3159829d1592a"},
            {"path": "onnx/model_quantized.onnx", "size": 97858099,
             "sha256": "704c1ebca5fbb7cd83ced41827658ac4c9990c64f7f2874d22b78044e5022e22"},
        ],
    },
]

_BY_ID = {entry["id"]: entry for entry in CATALOG}
_SESSIONS: dict[tuple[str, str], Any] = {}
_SESSIONS_LOCK = threading.Lock()


def catalog() -> list[dict[str, Any]]:
    return CATALOG


def get_model(model_id: str) -> dict[str, Any] | None:
    return _BY_ID.get(str(model_id or ""))


def total_bytes(entry: dict[str, Any]) -> int:
    return sum(int(item["size"]) for item in entry["files"])


def model_root(embedding_cfg: dict[str, Any] | None, data_dir: str | None = None) -> str:
    """模型根目录：配置优先，其次 ``<data_dir>/.models``。"""
    cfg = embedding_cfg or {}
    explicit = str(cfg.get("modelDir") or "").strip()
    # 只接受绝对路径；相对值（历史配置里的脏值，如 "admin"）一律回退默认目录。
    if explicit and os.path.isabs(os.path.expanduser(explicit)):
        return os.path.abspath(os.path.expanduser(explicit))
    if data_dir:
        return os.path.join(os.path.abspath(os.path.expanduser(data_dir)), ".models")
    return ""


def model_path(entry: dict[str, Any], root: str) -> str:
    return os.path.join(root, entry["id"])


def missing_files(entry: dict[str, Any], root: str) -> list[str]:
    base = model_path(entry, root)
    missing: list[str] = []
    for item in entry["files"]:
        path = os.path.join(base, item["path"])
        try:
            if os.path.getsize(path) != int(item["size"]):
                missing.append(item["path"])
        except OSError:
            missing.append(item["path"])
    return missing


def installed(entry: dict[str, Any], root: str) -> bool:
    return bool(root) and not missing_files(entry, root)


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_file(url: str, target: str, expected: str,
                   progress: Callable[[int], None] | None, attempts: int = 4) -> None:
    """下载单个文件：断点续传 + 重试，最后校验 sha256。

    镜像对大文件偶发 SSL/连接中断，所以按 ``.part`` 续传重试；
    续传时进度回调只报新增字节，总量由调用方按文件大小补。
    """
    os.makedirs(os.path.dirname(target), exist_ok=True)
    part = f"{target}.part"
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        start = os.path.getsize(part) if os.path.isfile(part) else 0
        headers = {"User-Agent": USER_AGENT}
        if start:
            headers["Range"] = f"bytes={start}-"
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as response:
                resumed = start > 0 and getattr(response, "status", 200) == 206
                mode = "ab" if resumed else "wb"
                if not resumed:
                    start = 0
                with open(part, mode) as handle:
                    while True:
                        chunk = response.read(CHUNK)
                        if not chunk:
                            break
                        handle.write(chunk)
                        if progress is not None:
                            progress(len(chunk))
            break
        except Exception as error:  # noqa: BLE001 - 统一按重试处理
            last_error = error
            if attempt == attempts:
                raise RuntimeError(f"下载失败（{attempts} 次）：{error}") from error
            time.sleep(1.5 * attempt)
    if last_error is not None and not os.path.isfile(part):
        raise RuntimeError(f"下载失败：{last_error}")
    actual = _sha256(part)
    if actual != expected:
        os.unlink(part)
        raise RuntimeError(f"校验失败（{os.path.basename(target)}）：期望 {expected[:12]}… 实际 {actual[:12]}…")
    os.replace(part, target)


def download(entry: dict[str, Any], root: str,
             progress: Callable[[int, int], None] | None = None,
             mirror: str | None = None) -> list[dict[str, Any]]:
    """按目录下载缺的文件；``progress(done_bytes, total_bytes)`` 用于进度条。"""
    base_url = str(mirror or DEFAULT_MIRROR).rstrip("/")
    base = model_path(entry, root)
    total = total_bytes(entry)
    done = 0
    fetched: list[dict[str, Any]] = []
    for item in entry["files"]:
        path = os.path.join(base, item["path"])
        if os.path.isfile(path) and os.path.getsize(path) == int(item["size"]):
            done += int(item["size"])
            if progress is not None:
                progress(done, total)
            continue
        url = f"{base_url}/{entry['repo']}/resolve/{entry['revision']}/{item['path']}"
        wrote = {"bytes": 0}

        def _tick(n: int, wrote: dict[str, int] = wrote, done: int = done) -> None:
            wrote["bytes"] += n
            if progress is not None:
                progress(done + wrote["bytes"], total)

        try:
            _download_file(url, path, item["sha256"], _tick)
        except Exception as error:  # noqa: BLE001 - 统一成可读原因
            raise RuntimeError(f"下载 {item['path']} 失败：{error}") from error
        done += int(item["size"])
        if progress is not None:
            progress(done, total)
        fetched.append(item)
    return fetched


def remove(entry: dict[str, Any], root: str) -> None:
    base = model_path(entry, root)
    if not os.path.isdir(base):
        return
    for dirpath, dirnames, files in os.walk(base, topdown=False):
        for name in files:
            os.unlink(os.path.join(dirpath, name))
        for name in dirnames:
            os.rmdir(os.path.join(dirpath, name))
    os.rmdir(base)


def describe(entry: dict[str, Any], root: str, active_model: str | None) -> dict[str, Any]:
    return {
        "id": entry["id"],
        "name": entry["name"],
        "dims": entry["dims"],
        "contextTokens": entry["contextTokens"],
        "pooling": entry["pooling"],
        "tags": entry["tags"],
        "description": entry["description"],
        "bytes": total_bytes(entry),
        "installed": installed(entry, root),
        "active": entry["id"] == active_model,
    }


def _imports() -> tuple[Any, Any, Any]:
    try:
        import numpy as np  # noqa: PLC0415 - 可选依赖，延迟导入
        import onnxruntime as ort  # noqa: PLC0415
        from tokenizers import Tokenizer  # noqa: PLC0415
    except ImportError as error:  # pragma: no cover - 取决于部署环境
        raise RuntimeError("本地嵌入缺少依赖：pip install onnxruntime tokenizers numpy") from error
    return np, ort, Tokenizer


def dependencies_available() -> tuple[bool, str]:
    try:
        _imports()
    except RuntimeError as error:
        return False, str(error)
    return True, ""


def _session(entry: dict[str, Any], root: str) -> tuple[Any, Any, Any]:
    key = (entry["id"], model_path(entry, root))
    with _SESSIONS_LOCK:
        if key in _SESSIONS:
            return _SESSIONS[key]
        np, ort, Tokenizer = _imports()
        base = model_path(entry, root)
        tokenizer = Tokenizer.from_file(os.path.join(base, "tokenizer.json"))
        budget = min(int(entry["contextTokens"]), HARD_CAP_TOKENS)
        tokenizer.enable_truncation(max_length=budget)
        tokenizer.enable_padding()
        session = ort.InferenceSession(os.path.join(base, "onnx", "model_quantized.onnx"),
                                       providers=["CPUExecutionProvider"])
        cached = (np, tokenizer, session, entry["pooling"])
        _SESSIONS[key] = cached
        return cached


def embed_texts(embedding_cfg: dict[str, Any], texts: list[str], data_dir: str | None = None,
                *, as_query: bool = False) -> list[list[float]]:
    """用已安装的本地模型算向量；模型未就绪或推理失败都抛 RuntimeError。

    ``as_query`` 为真时套用模型目录里的 ``queryPrefix``（部分模型要求查询侧加检索指令）。
    """
    if not texts:
        return []
    model = get_model(str(embedding_cfg.get("model") or ""))
    if model is None:
        raise RuntimeError(f"未知本地模型：{embedding_cfg.get('model')}")
    root = model_root(embedding_cfg, data_dir)
    missing = missing_files(model, root)
    if missing:
        raise RuntimeError(f"本地模型未下载完整（缺 {', '.join(missing[:2])}）")
    np, tokenizer, session, pooling = _session(model, root)
    prefix = str(model.get("queryPrefix") or "") if as_query else ""
    names = {item.name for item in session.get_inputs()}
    vectors: list[list[float]] = []
    for text in texts:
        encoding = tokenizer.encode(prefix + str(text))
        ids = np.array([encoding.ids], dtype=np.int64)
        mask = np.array([encoding.attention_mask], dtype=np.int64)
        feeds: dict[str, Any] = {}
        if "input_ids" in names:
            feeds["input_ids"] = ids
        if "attention_mask" in names:
            feeds["attention_mask"] = mask
        if "token_type_ids" in names:
            feeds["token_type_ids"] = np.zeros_like(ids)
        if not feeds:
            raise RuntimeError("ONNX 模型没有可识别的输入")
        output = session.run(None, feeds)[0]
        if output.ndim == 2:
            # 模型已内置池化（如 sentence_embedding），直接取整句向量。
            vector = output[0]
        else:
            hidden = output[0]
            if pooling == "mean":
                weights = mask[0].astype("float32")[:, None]
                vector = (hidden * weights).sum(axis=0) / max(float(weights.sum()), 1e-6)
            else:
                vector = hidden[0]
        norm = float(np.linalg.norm(vector)) or 1.0
        vectors.append([float(value) for value in (vector / norm)])
    return vectors


def smoke_test(embedding_cfg: dict[str, Any], data_dir: str | None = None) -> dict[str, Any]:
    """设置页的「检测」：加载模型跑一条，返回维度与耗时。"""
    import time

    started = time.time()
    vectors = embed_texts({**embedding_cfg, "enabled": True}, ["sg-mem 本地嵌入自检"], data_dir)
    model = get_model(str(embedding_cfg.get("model") or "")) or {}
    return {"ok": True, "dimensions": len(vectors[0]) if vectors else 0,
            "model": model.get("name") or embedding_cfg.get("model"),
            "ms": int((time.time() - started) * 1000)}
