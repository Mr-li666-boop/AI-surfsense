import logging
import os
import time

from app.tasks import run_async_celery_task
from app.tasks.celery_app import celery_app
from app.utils.doucment_utils import _mark_document_failed, _process_file_with_document

logger = logging.getLogger(__name__)


# 接收文档向量化任务到Redis队列
@celery_app.task(
    name="process_file_upload_with_document",
    bind=True,
)

def process_file_upload_with_document_task(
    self,
    document_id: int,
    temp_path: str,
    filename: str,
    workspace_id: int,
    user_id: int,
    use_vision_llm: bool = False,
    processing_mode: str = "basic",
):

    """
    Celery 任务，用于处理已存在待处理文档的上传文件。
    该任务用于两阶段文档上传流程：
    阶段 1（接口）：创建待处理文档（前端页面可立即看到）
    阶段 2（本任务）：更新文档状态：待处理 → 处理中 → 已就绪 / 失败
    参数：
    document_id：阶段 1 创建的待处理文档 ID
    temp_path：上传文件的临时路径
    filename：原始文件名
    workspace_id：工作空间 ID
    user_id：用户 ID
    """

    logger.info(
        f"[process_file_upload_with_document] 任务已启动 - document_id: {document_id}, "
        f"file: {filename}, workspace_id: {workspace_id}"
    )

    # 检查文件是否存在且可访问
    if not os.path.exists(temp_path):
        logger.error(
            f"[process_file_upload_with_document] 文件没有找到: {temp_path}. "
            "文件可能在同步开始前就已被移除"
        )

        # 将文档标记为失败，原因是文件缺失
        run_async_celery_task(
            lambda: _mark_document_failed(
                document_id,
                "未找到文件，请重新上传文件",
            )
        )
        return

    _t0 = time.perf_counter()
    try:
        # 将文档标记为正在处理中
        run_async_celery_task(
            lambda: _process_file_with_document(
                document_id,
                temp_path,
                filename,
                workspace_id,
                user_id,
                use_vision_llm=use_vision_llm,
                processing_mode=processing_mode,
            )
        )
        logger.info(
            f"[process_file_upload_with_document] Task completed successfully for: {filename}"
        )
    except Exception as e:
        logger.error(
            f"[process_file_upload_with_document] Task failed for {filename}: {e}\n"
            f"Traceback:\n{traceback.format_exc()}"
        )
        _capture_doc_processing(
            "failed",
            user_id=user_id,
            workspace_id=workspace_id,
            doc_type="file_upload_2phase",
            duration_ms=int((time.perf_counter() - _t0) * 1000),
        )
        raise
    _capture_doc_processing(
        "success",
        user_id=user_id,
        workspace_id=workspace_id,
        doc_type="file_upload_2phase",
        duration_ms=int((time.perf_counter() - _t0) * 1000),
    )
