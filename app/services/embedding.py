"""Embedding 服务：固定调用阿里云 DashScope，与 LLM 切换无关。"""
from __future__ import annotations

import logging
from openai import AsyncOpenAI
from app.config import config

logger = logging.getLogger(__name__)

DEFAULT_SIZE = 10


async def embed_texts(texts: list[str], *, model: str | None = None) -> list[list[float]]:
    """批量将文本转为向量，始终走阿里云 Embedding。"""
    # 一次向量化文本的数量
    batch_size = DEFAULT_SIZE

    # 每段文本的向量
    vectors: list[list[float]] = []

    if texts is None:
        return []


    async with _get_client() as client:
        for start in range(0, len(texts), batch_size):
            batch = texts[start: start + batch_size]
            response = await client.embeddings.create(
                input=batch,
                model=model or config.ALIYUN_EMBEDDING_MODEL,
            )

            # index 对应文本在本批中的位置。排序后检查是否有漏项或重复。
            items = sorted(response.data, key=lambda item: item.index)
            if [item.index for item in items] != list(range(len(batch))):
                raise ValueError(
                    f"Embedding 返回的向量索引不完整或重复，批次起始位置：{start}"
                )

            # extend 会把本批的每个向量依次加入结果，保持原有返回结构。
            vectors.extend(item.embedding for item in items)

    return vectors



async def embed_single(text: str, *, model: str | None = None) -> list[float]:
    """单文本转向量。"""
    result = await embed_texts([text], model=model)
    return result[0]


def _get_client() -> AsyncOpenAI:
    """固定使用阿里云 Embedding 配置，不走 LLM provider 切换逻辑。"""
    emb = config.embedding_config()
    return AsyncOpenAI(api_key=emb["api_key"], base_url=emb["base_url"])