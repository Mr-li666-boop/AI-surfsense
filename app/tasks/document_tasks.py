import logging
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import parse_document, chunk, embed_texts, get_milvus

logger = logging.getLogger(__name__)

# 用 Docling 提取文件内容，返回 Markdown、解析引擎名称和页数
async def _extract_file_content(
    file_path: str,
    filename: str,
    workspace_id: int,
    session: AsyncSession,
    use_vision_llm: bool = False,
    processing_mode: str = "basic",
) -> tuple[str, str, int]:
    """使用 Docling 提取文件内容，返回 Markdown、解析引擎名称和页数。"""

    path = Path(file_path)

    # 1. 使用 Docling 将文件解析为 Markdown
    markdown_content = await parse_document(path)

    # 2. 校验解析结果
    if not markdown_content or not markdown_content.strip():
        raise RuntimeError(f"文件内容提取失败：{filename}")

    # 3. 统计文件页数
    estimated_pages = 0

    if path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            estimated_pages = len(reader.pages)
        except Exception:
            # 页数统计失败不影响 Markdown 解析结果
            estimated_pages = 0

    elif path.suffix.lower() == ".pptx":
        try:
            from pptx import Presentation

            presentation = Presentation(str(path))
            estimated_pages = len(presentation.slides)
        except Exception:
            estimated_pages = 0

    # 4. 返回解析结果
    etl_service = "docling"

    return markdown_content, etl_service, estimated_pages

# 文档向量化
async def document_embedding(
    markdown_content: str,
    filename: str,
    workspace_id: int,
    document_id: int,
) -> int:
    """将文档内容切分、向量化并建立 Milvus 索引。"""

    # 1. 文档切分
    chunks = chunk(markdown_content)

    if not chunks:
        raise ValueError(f"文档切分结果为空：{filename}")

    # 2. 文本向量化
    vectors = await embed_texts(chunks)

    if len(chunks) != len(vectors):
        raise ValueError("分块数量与向量数量不一致")

    # 3. 写入 Milvus，建立向量索引数据
    milvus = get_milvus()

    for chunk_text, vector in zip(chunks, vectors):
        milvus.upsert(
            document_id=document_id,
            chunk_text=chunk_text,
            vector=vector,
            workspace_id=workspace_id
        )

    return len(chunks)