# core/services/meme.py
import aiosqlite
import random
from pathlib import Path
from typing import List, Optional, Tuple
from utils.media import download_image
from utils.text.meme_utils import calculate_file_hash
from utils.infra.logger import logger

class MemeService:
    def __init__(self, db_path: Path, storage_path: Path):
        self.db_path = db_path
        self.storage_path = storage_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        self._init_db_sync()  # 同步初始化表

    def _init_db_sync(self):
        """同步初始化数据库表（只在启动时调用一次）"""
        import sqlite3
        from core.config_view import MemoryServiceConfig
        _cfg = MemoryServiceConfig.from_global()
        conn = sqlite3.connect(self.db_path)
        conn.execute(f"PRAGMA cache_size = -{_cfg.sqlite_cache_size_kb}")
        conn.execute(f"PRAGMA temp_store = {_cfg.sqlite_temp_store}")
        try:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS memes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_hash TEXT UNIQUE NOT NULL,
                    file_path TEXT NOT NULL,
                    source TEXT,
                    group_id INTEGER,
                    user_id INTEGER,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    usage_count INTEGER DEFAULT 0,
                    last_used TIMESTAMP
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL
                )
            """)
            cursor.execute("""
               CREATE TABLE IF NOT EXISTS meme_tags (
                    meme_id INTEGER,
                    tag_id INTEGER,
                    confidence REAL DEFAULT 1.0,
                    FOREIGN KEY (meme_id) REFERENCES memes(id) ON DELETE CASCADE,
                    FOREIGN KEY (tag_id) REFERENCES tags(id) ON DELETE CASCADE,
                    PRIMARY KEY (meme_id, tag_id)
                )
            """)
            conn.commit()
        finally:
            conn.close()

    async def add_meme(self, file_hash: str, file_path: str, source: str,
                    group_id: Optional[int] = None, user_id: Optional[int] = None,
                    tags: Optional[List[str]] = None) -> int:
        async with aiosqlite.connect(self.db_path) as conn:
            try:
                await conn.execute("BEGIN")
                cursor = await conn.execute("""
                    INSERT INTO memes (file_hash, file_path, source, group_id, user_id)
                    VALUES (?, ?, ?, ?, ?)
                """, (file_hash, file_path, source, group_id, user_id))
                meme_id = cursor.lastrowid
                if meme_id is None:
                    await conn.rollback()
                    return -1
                if tags:
                    for tag_name in tags:
                        await conn.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (tag_name,))
                        cursor = await conn.execute("SELECT id FROM tags WHERE name = ?", (tag_name,))
                        row = await cursor.fetchone()
                        if row:
                            tag_id = row[0]
                            await conn.execute("INSERT INTO meme_tags (meme_id, tag_id) VALUES (?, ?)",
                                            (meme_id, tag_id))
                await conn.commit()
                return meme_id
            except aiosqlite.IntegrityError:
                await conn.rollback()
                return -1
            except Exception:
                await conn.rollback()
                raise

    async def add_meme_from_url(self, url: str, source: str, user_id: Optional[int] = None,
                                    group_id: Optional[int] = None, tags: Optional[List[str]] = None) -> int:
            # 下载图片数据
            img_data = await download_image(url, timeout=10.0)
            if not img_data:
                logger.error("添加表情包：图片下载失败")
                return -1

            # 保存到临时文件
            temp_path = self.storage_path / f"temp_{user_id or group_id or 'unknown'}.jpg"
            try:
                temp_path.write_bytes(img_data)  # 直接写入二进制数据

                file_hash = calculate_file_hash(temp_path)
                if not file_hash:
                    return -1

                if await self.check_hash_exists(file_hash):
                    logger.debug(f"图片哈希重复：{file_hash}")
                    return -1

                # 确定文件扩展名并移动文件
                ext = Path(url).suffix or ".jpg"
                new_path = self.storage_path / f"{file_hash}{ext}"
                temp_path.rename(new_path)

                # 添加记录到数据库
                meme_id = await self.add_meme(
                    file_hash=file_hash,
                    file_path=str(new_path),
                    source=source,
                    group_id=group_id,
                    user_id=user_id,
                    tags=tags
                )
                return meme_id
            finally:
                # 确保临时文件被清理
                if temp_path.exists():
                    temp_path.unlink(missing_ok=True)
            return -1

    async def check_hash_exists(self, file_hash: str) -> bool:
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute("SELECT id FROM memes WHERE file_hash = ?", (file_hash,))
            exists = await cursor.fetchone() is not None
            return exists

    async def get_meme_by_tag(self, tag: str) -> Optional[str]:
        """
        根据标签获取一个随机表情包的文件路径。
        若 tag 为 "随机"，则从全部表情包中随机返回一个；
        否则，查找具有该标签的表情包（支持多个标签同时匹配，用逗号分隔），返回随机一个。
        若未找到，返回 None。
        """
        async with aiosqlite.connect(self.db_path) as conn:
            if tag == "随机":
                # 优化性能：使用随机偏移代替 ORDER BY RANDOM()
                cursor = await conn.execute("SELECT COUNT(*) FROM memes")
                row = await cursor.fetchone()
                count = row[0] if row else 0
                if count == 0:
                    return None
                random_offset = random.randint(0, count - 1)
                cursor = await conn.execute("SELECT file_path FROM memes LIMIT 1 OFFSET ?", (random_offset,))
                row = await cursor.fetchone()
                return row[0] if row else None

            # 标签处理：支持多个标签（逗号分隔）
            tag_list = [t.strip().lower() for t in tag.split(',') if t.strip()]
            tag_list = list(set(tag_list))  # 去重

            if len(tag_list) == 1:
                # 单个标签
                cursor = await conn.execute("""
                    SELECT m.file_path
                    FROM memes m
                    JOIN meme_tags mt ON m.id = mt.meme_id
                    JOIN tags t ON mt.tag_id = t.id
                    WHERE t.name = ?
                    ORDER BY RANDOM()
                    LIMIT 1
                """, (tag_list[0],))
            else:
                # 多个标签：优先找同时包含所有标签的，否则降级为任意一个标签
                placeholders = ','.join(['?'] * len(tag_list))
                # 先尝试精确匹配所有标签
                cursor = await conn.execute(f"""
                    SELECT m.file_path, COUNT(mt.tag_id) as cnt
                    FROM memes m
                    JOIN meme_tags mt ON m.id = mt.meme_id
                    JOIN tags t ON mt.tag_id = t.id
                    WHERE t.name IN ({placeholders})
                    GROUP BY m.id
                    HAVING COUNT(DISTINCT t.name) = ?
                    ORDER BY RANDOM()
                    LIMIT 1
                """, (*tag_list, len(tag_list)))
                row = await cursor.fetchone()
                if row:
                    return row[0]
                # 降级：返回包含任意一个标签的
                cursor = await conn.execute(f"""
                    SELECT m.file_path
                    FROM memes m
                    JOIN meme_tags mt ON m.id = mt.meme_id
                    JOIN tags t ON mt.tag_id = t.id
                    WHERE t.name IN ({placeholders})
                    ORDER BY RANDOM()
                    LIMIT 1
                """, (*tag_list,))
            row = await cursor.fetchone()
            return row[0] if row else None

    async def get_meme_by_tag_fuzzy(self, tag: str) -> Optional[str]:
        result = await self.get_meme_by_tag(tag)
        if result is not None:
            return result

        tag_list = [t.strip().lower() for t in tag.split(',') if t.strip()]
        tag_list = list(set(tag_list))

        async with aiosqlite.connect(self.db_path) as conn:
            for single_tag in tag_list:
                cursor = await conn.execute("""
                    SELECT m.file_path
                    FROM memes m
                    JOIN meme_tags mt ON m.id = mt.meme_id
                    JOIN tags t ON mt.tag_id = t.id
                    WHERE t.name LIKE ?
                    ORDER BY RANDOM()
                    LIMIT 1
                """, (f"%{single_tag}%",))
                row = await cursor.fetchone()
                if row:
                    return row[0]

        return None

    async def get_meme_info(self, meme_id: int) -> Optional[dict]:
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute("""
                SELECT id, file_hash, file_path, source, group_id, user_id,
                       created_at, usage_count, last_used
                FROM memes WHERE id = ?
            """, (meme_id,))
            row = await cursor.fetchone()
            if not row:
                return None
            cursor = await conn.execute("""
                SELECT t.name
                FROM tags t
                JOIN meme_tags mt ON t.id = mt.tag_id
                WHERE mt.meme_id = ?
            """, (meme_id,))
            tags = [r[0] for r in await cursor.fetchall()]
            return {
                "id": row[0],
                "file_hash": row[1],
                "file_path": row[2],
                "source": row[3],
                "group_id": row[4],
                "user_id": row[5],
                "created_at": row[6],
                "usage_count": row[7],
                "last_used": row[8],
                "tags": tags
            }

    async def update_tags(self, meme_id: int, new_tags: List[str]):
        # 去重（保持顺序）
        new_tags = list(dict.fromkeys([t.strip().lower() for t in new_tags if t.strip()]))
        if not new_tags:
            # 如果标签为空，只删除旧关联，不插入新标签
            async with aiosqlite.connect(self.db_path) as conn:
                await conn.execute("DELETE FROM meme_tags WHERE meme_id = ?", (meme_id,))
                await conn.commit()
            return

        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("BEGIN")
            try:
                # 删除旧关联
                await conn.execute("DELETE FROM meme_tags WHERE meme_id = ?", (meme_id,))
                # 插入新标签
                for tag_name in new_tags:
                    await conn.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (tag_name,))
                    cursor = await conn.execute("SELECT id FROM tags WHERE name = ?", (tag_name,))
                    row = await cursor.fetchone()
                    tag_id = row[0] if row else None
                    await conn.execute(
                        "INSERT INTO meme_tags (meme_id, tag_id) VALUES (?, ?)",
                        (meme_id, tag_id)
                    )
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

    async def increment_usage(self, file_path: str):
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("""
                UPDATE memes
                SET usage_count = usage_count + 1, last_used = CURRENT_TIMESTAMP
                WHERE file_path = ?
            """, (file_path,))
            await conn.commit()  # 可选，因为自动提交模式下也会提交

    async def random_meme(self) -> Optional[str]:
        return await self.get_meme_by_tag("随机")

    async def delete_meme(self, meme_id: int, delete_file: bool = False) -> bool:
        async with aiosqlite.connect(self.db_path) as conn:
            try:
                await conn.execute("BEGIN")
                file_path: Optional[str] = None
                if delete_file:
                    cursor = await conn.execute("SELECT file_path FROM memes WHERE id = ?", (meme_id,))
                    row = await cursor.fetchone()
                    if row:
                        file_path = row[0]

                await conn.execute("DELETE FROM memes WHERE id = ?", (meme_id,))
                await conn.commit()

                if delete_file and file_path and Path(file_path).exists():
                    Path(file_path).unlink()
                return True
            except Exception as e:
                await conn.rollback()
                logger.error(f"数据库 删除表情包失败: {e}")
                return False

    async def list_memes(self, page: int = 1, page_size: int = 10, tag_filter: Optional[str] = None) -> Tuple[List[dict], int]:
        offset = (page - 1) * page_size
        async with aiosqlite.connect(self.db_path) as conn:
            if tag_filter:
                cursor = await conn.execute("""
                    SELECT COUNT(DISTINCT m.id)
                    FROM memes m
                    JOIN meme_tags mt ON m.id = mt.meme_id
                    JOIN tags t ON mt.tag_id = t.id
                    WHERE t.name = ?
                """, (tag_filter,))
                row = await cursor.fetchone()
                total = row[0] if row else 0

                cursor = await conn.execute("""
                    SELECT m.id, m.file_path, GROUP_CONCAT(t.name), m.usage_count
                    FROM memes m
                    LEFT JOIN meme_tags mt ON m.id = mt.meme_id
                    LEFT JOIN tags t ON mt.tag_id = t.id
                    WHERE t.name = ?
                    GROUP BY m.id
                    ORDER BY m.id
                    LIMIT ? OFFSET ?
                """, (tag_filter, page_size, offset))
            else:
                cursor = await conn.execute("SELECT COUNT(*) FROM memes")
                row = await cursor.fetchone()
                total = row[0] if row else 0

                cursor = await conn.execute("""
                    SELECT m.id, m.file_path, GROUP_CONCAT(t.name), m.usage_count
                    FROM memes m
                    LEFT JOIN meme_tags mt ON m.id = mt.meme_id
                    LEFT JOIN tags t ON mt.tag_id = t.id
                    GROUP BY m.id
                    ORDER BY m.id
                    LIMIT ? OFFSET ?
                """, (page_size, offset))

            rows = await cursor.fetchall()
            memes = []
            for row in rows:
                meme_id, file_path, tags_str, usage_count = row
                tags = tags_str.split(',') if tags_str else []
                memes.append({
                    "id": meme_id,
                    "file_path": file_path,
                    "tags": tags,
                    "usage_count": usage_count if usage_count is not None else 0
                })
            return memes, total

    async def export_all(self) -> dict:
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute("SELECT id, file_hash, file_path, source, group_id, user_id, created_at, usage_count, last_used FROM memes")
            rows = await cursor.fetchall()
            return {"memes": rows}