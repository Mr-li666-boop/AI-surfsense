
import hashlib

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document


# 使用文档内容和工作空间生成唯一SHA-256
def generate_content_hash(content: str, workspace_id: int) -> str:
    """为给定内容与工作区 ID 组合生成 SHA-256 哈希值。"""
    combined_data = f"{workspace_id}:{content}"
    return hashlib.sha256(combined_data.encode("utf-8")).hexdigest()

# 检查是否已存在具有给定内容哈希值的文档。
async def check_duplicate_document(
    session: AsyncSession, content_hash: str
) -> Document | None:
    """
    检查是否已存在具有给定内容哈希值的文档。
    参数：
    session：数据库会话
    content_hash：文档内容的哈希值
    返回：
    找到则返回已存在的文档，否则返回 None
    """
    existing_doc_result = await session.execute(
        select(Document).where(Document.content_hash == content_hash)
    )
    return existing_doc_result.scalars().first()