import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import NullPool
from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncEngine, create_async_engine

from app.config import config

logger = logging.getLogger(__name__)

# 释放共享 SQLAlchemy AsyncEngine 的连接池
def _dispose_shared_db_engine(
    loop: asyncio.AbstractEventLoop,
) -> None:
    """释放共享 SQLAlchemy AsyncEngine 的连接池。"""
    try:
        from app.db import engine

        loop.run_until_complete(engine.dispose())
    except Exception:
        logger.warning(
            "数据库连接池释放失败",
            exc_info=True,
        )

# 自定义异步事件循环
def run_async_celery_task[T](
    coro_factory: Callable[[], Awaitable[T]],
) -> T:
    """在独立事件循环中执行 Celery 异步任务。"""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    try:
        # 清理上一个任务可能遗留的连接池资源
        _dispose_shared_db_engine(loop)

        # 执行异步任务，并返回任务结果
        return loop.run_until_complete(coro_factory())

    finally:
        # 在关闭事件循环前释放当前任务的连接池资源
        _dispose_shared_db_engine(loop)

        with contextlib.suppress(Exception):
            loop.run_until_complete(loop.shutdown_asyncgens())

        with contextlib.suppress(Exception):
            loop.run_until_complete(
                loop.shutdown_default_executor()
            )

        with contextlib.suppress(Exception):
            asyncio.set_event_loop(None)

        loop.close()

# 返回供 Celery 任务使用的共享异步会话工厂
_celery_engine: AsyncEngine | None = None
_celery_session_maker: async_sessionmaker | None = None


def get_celery_session_maker() -> async_sessionmaker:
    """获取 Celery 专用的异步数据库 Session 工厂。"""
    global _celery_engine, _celery_session_maker

    if _celery_session_maker is None:
        database_url = (
            f"mysql+aiomysql://{config.MYSQL_USER}:{config.MYSQL_PASSWORD}"
            f"@{config.MYSQL_HOST}:{config.MYSQL_PORT}/{config.MYSQL_DB}"
            "?charset=utf8mb4"
        )

        _celery_engine = create_async_engine(
            database_url,
            poolclass=NullPool,
            echo=False,
        )

        _celery_session_maker = async_sessionmaker(
            _celery_engine,
            expire_on_commit=False,
        )

    return _celery_session_maker



__all__ = ["run_async_celery_task"]