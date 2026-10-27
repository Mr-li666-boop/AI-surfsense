import hashlib
import logging
import os
import uuid
from datetime import datetime, UTC
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models import Document
from app.models.doument_file import DocumentFile
from app.tasks import get_celery_session_maker
from app.tasks.document_tasks import _extract_file_content, document_embedding
from app.utils.storagebackend import StorageBackend, get_storage_backend
from app.utils.utils import generate_content_hash, check_duplicate_document

logger = logging.getLogger(__name__)



# 根据文件名和工作空间获取唯一hash
def get_hash_filename_workspace(
        filename: str | int | float,
        workspace_id: int
) -> str:

    # 转换为字符串，以处理不同类型的数据
    identifier_str = str(filename)

    # 唯一标识符以及工作区 ID
    combined_data = f"{identifier_str}:{workspace_id}"

    return hashlib.sha256(combined_data.encode("utf-8")).hexdigest()


# 去数据库查找有没有相同hash
async def get_hash_in_sql(
        session: AsyncSession,
        unique_hash : str
)-> Document | None:
    existing_doc_result = await session.execute(
        select(Document)
        .where(Document.unique_identifier_hash == unique_hash)
    )

    return existing_doc_result.scalars().first()


# 生成单个文档文件的存储键
def build_document_file_key(
    *,
    workspace_id: int,
    document_id: int,
    kind: str,
    filename: str,
) -> str:
    """生成单个文档文件的存储键.

    格式：documents/{workspace_id}/{document_id}/{kind}/{uuid}{ext}。
    """
    extension = os.path.splitext(filename)[1].lower()
    unique = uuid.uuid4().hex
    return (
        f"documents/{workspace_id}/{document_id}/"
        f"{kind.lower()}/{unique}{extension}"
    )

# 持久化保存文档到MySQL
async def store_document_file(
        session: AsyncSession,
        *,
        document_id: int,
        workspace_id: int,
        data: bytes,
        filename: str,
        mime_type: str | None = None,
        kind: str = "ORIGINAL",
        created_by_id: int | UUID | None = None,
        backend: StorageBackend | None = None,
) -> DocumentFile:

    """向存储写入字节，并向会话中添加一条DocumentFile记录"""

    backend = backend or get_storage_backend()

    # 生成单个文档文件的存储键

    key = build_document_file_key(
        workspace_id=workspace_id,
        document_id=document_id,
        kind=kind,
        filename=filename,
    )

    # 将文件保存到文件夹
    await backend.put(key, data, content_type=mime_type)

    record = DocumentFile(
        document_id=document_id,
        workspace_id=workspace_id,
        kind=kind,
        storage_backend=backend.backend_name,
        storage_key=key,
        original_filename=filename,
        mime_type=mime_type,
        size_bytes=len(data),
        checksum_sha256=hashlib.sha256(data).hexdigest(),
        created_by_id=created_by_id,
    )
    session.add(record)
    return record


# 当任务无法继续执行时，将文档标记为失败
async def _mark_document_failed(document_id: int, reason: str):
    """当任务无法继续执行时，将文档标记为失败"""

    async with get_celery_session_maker()() as session:
        document = await session.get(Document, document_id)
        if document:
            document.status = "failed"
            document.updated_at = datetime.now(UTC)
            await session.commit()
            logger.info(f"将文档 {document_id} 标记为失败：{reason}")


# 解析文件、切分文本、生成向量等
async def process_file_in_background_with_document(
    document:Document,
    file_path: str,
    filename: str,
    workspace_id: int,
    user_id: int,
    session: AsyncSession,
    use_vision_llm: bool = False,
    processing_mode: str = "basic",

) -> Document | None:
    """处理文件：提取内容、检查重复、建立索引。"""


    try:
        # 1. 提取文件内容，返回 Markdown、ETL 类型
        markdown_content, etl_service, billable_pages = await _extract_file_content(
            file_path=file_path,
            filename=filename,
            workspace_id=workspace_id,
            session=session,
            use_vision_llm=use_vision_llm,
            processing_mode=processing_mode,
        )

        if not markdown_content:
            raise RuntimeError(f"文件内容提取失败：{filename}")

        # 2. 生成内容哈希，检查当前工作区是否已有相同文档
        content_hash = generate_content_hash(markdown_content, workspace_id)
        existing = await check_duplicate_document(session, content_hash)

        if existing and existing.id != document.id:
            logger.info(
                "检测到重复文档：%s，已有 document_id=%s",
                filename,
                existing.id,
            )
            return None

        # 3. 将文档内容切分、向量化并建立索引
        await document_embedding(
            markdown_content=markdown_content,
            filename=filename,
            workspace_id=workspace_id,
            document_id=document.id
        )


        # 4. 返回处理成功的文档，由上层负责更新最终状态
        return document

    except Exception:
        # 出错时回滚当前数据库事务，再交给上层统一更新 failed 状态
        await session.rollback()
        logger.exception("文件处理失败：%s", filename)
        raise


# 处理文件并更新文档状态
async def _process_file_with_document(
    document_id: int,
    temp_path: str,
    filename: str,
    workspace_id: int,
    user_id: int,
    use_vision_llm: bool = False,
    processing_mode: str = "basic",
):
    """处理文件并更新文档状态，供前端轮询查询。"""

    logger.info("开始处理文件：%s，document_id=%s", filename, document_id)

    async with get_celery_session_maker()() as session:
        document = await session.get(Document, document_id)

        if not document:
            logger.error("文档不存在：%s", document_id)
            return

        try:
            # 更新状态，前端轮询时显示正在处理
            document.status = "processing"
            await session.commit()

            # 解析文件、切分文本、生成向量等
            result = await process_file_in_background_with_document(
                document=document,
                file_path=temp_path,
                filename=filename,
                workspace_id=workspace_id,
                user_id=user_id,
                session=session,
                use_vision_llm=use_vision_llm,
                processing_mode=processing_mode,
            )

            if result:
                logger.info("文档处理成功：%s", document_id)
                document.status = "ready"
                document.updated_at = datetime.now(UTC)
                await session.commit()
            else:
                # 检测到重复内容，标记失败
                document.status = "failed"
                document.updated_at = datetime.now(UTC)
                await session.commit()

        except Exception as e:
            # 统一记录失败状态，供前端轮询
            document.status = "failed"
            document.updated_at = datetime.now(UTC)
            await session.commit()

            logger.exception("文件处理失败：%s", filename)
            raise

        finally:
            # 无论成功还是失败，都清理临时文件
            if os.path.exists(temp_path):
                try:
                    os.unlink(temp_path)
                    logger.info("临时文件已清理：%s", temp_path)
                except OSError:
                    logger.warning(
                        "临时文件清理失败：%s",
                        temp_path,
                        exc_info=True,
                    )