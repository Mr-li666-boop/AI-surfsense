import logging
import asyncio
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

logger = logging.getLogger(__name__)

CHECKPOINT_FILE = (
    Path(__file__).parent.parent
    / ".data"
    / "checkpoints.db"
)

# 全局 Checkpointer
_checkpointer: AsyncSqliteSaver | None = None

# 保存创建 Checkpointer 时使用的事件循环
_checkpointer_loop: asyncio.AbstractEventLoop | None = None

_checkpointer_initialized = False


async def get_checkpointer() -> AsyncSqliteSaver:
    """获取或创建全局 SQLite Checkpointer。"""
    global _checkpointer
    global _checkpointer_loop
    global _checkpointer_initialized

    current_loop = asyncio.get_running_loop()

    # 防止跨事件循环复用异步资源
    if _checkpointer is not None and _checkpointer_loop is not current_loop:
        raise RuntimeError(
            "Checkpointer 不能跨事件循环复用，请检查调用方式。"
        )

    if _checkpointer is None:
        CHECKPOINT_FILE.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        # from_conn_string 返回异步上下文管理器，
        # 不能直接在这里进入上下文后又立即退出。
        manager = AsyncSqliteSaver.from_conn_string(
            str(CHECKPOINT_FILE)
        )

        _checkpointer = await manager.__aenter__()
        _checkpointer_manager = manager
        _checkpointer_loop = current_loop
        _checkpointer_initialized = False

        logger.info(
            "[Checkpointer] SQLite Checkpointer created"
        )

    if not _checkpointer_initialized:
        await _checkpointer.setup()
        _checkpointer_initialized = True
        logger.info(
            "[Checkpointer] SQLite checkpoint tables ready"
        )

    return _checkpointer


async def close_checkpointer() -> None:
    """关闭 SQLite Checkpointer，释放连接资源。"""
    global _checkpointer
    global _checkpointer_loop
    global _checkpointer_initialized
    global _checkpointer_manager

    if _checkpointer_manager is not None:
        await _checkpointer_manager.__aexit__(None, None, None)
        logger.info(
            "[Checkpointer] SQLite connection closed"
        )

    _checkpointer = None
    _checkpointer_loop = None
    _checkpointer_initialized = False
    _checkpointer_manager = None