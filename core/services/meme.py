# core/services/meme.py
"""
表情包管理服务实现 — MemeService。

职责：
  管理机器人表情包的完整生命周期，包括存储、检索、标签管理和使用统计。
  所有表情包数据存储在 SQLite 数据库中，图片文件存储在本地磁盘。

核心能力：
  1. 增删查改 — 完整的表情包 CRUD 操作
  2. 标签系统 — 多标签关联、模糊匹配、多标签交集查询
  3. 自动收集 — 监听群消息中的图片，自动去重入库
  4. 随机抽取 — 使用随机偏移优化代替 ORDER BY RANDOM()，提高查询性能
  5. 使用统计 — 记录每个表情包的使用次数和最后使用时间

设计原则：
  - SQLite 本地存储：零外部依赖，启动即用
  - 标签去重：添加和更新标签时自动去重（区分大小写，统一转小写）
  - 事务保护：所有写操作在事务内完成，失败自动回滚
  - 性能优化：随机查询使用偏移量而非 ORDER BY RANDOM()，大数据量下查询稳定

关联文档：
  - 表情包服务接口：base/interfaces.py
  - 图片工具：utils/media/media.py
  - 表情包工具：utils/text/meme_utils.py
  - 命令实现：commands/meme_admin.py, commands/meme_user.py
  - 表情包解析：utils/text/meme_utils.py（五级回退链解析）
"""

import asyncio
import random
import re
import shutil
from datetime import datetime
from pathlib import Path

import aiosqlite

from base.identity import normalize_group_id, normalize_user_id
from utils.infra.logger import logger
from utils.media import download_image
from utils.text.meme_utils import calculate_file_hash

_MEMES_TABLE_DDL = """
    CREATE TABLE IF NOT EXISTS memes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        file_hash TEXT UNIQUE NOT NULL,
        file_path TEXT NOT NULL,
        source TEXT,
        group_id TEXT,
        user_id TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        usage_count INTEGER DEFAULT 0,
        last_used TIMESTAMP
    )
"""
"""表情包主表建表语句（group_id/user_id 为协议无关的命名空间字符串）。"""


class MemeService:
    """
    表情包管理服务。

    提供表情包的数据库存储、标签管理、随机抽取和 CRUD 操作。
    使用 SQLite 存储元数据，文件系统存储图片数据。

    使用方式：
        service = MemeService(db_path=Path("data/memes.db"),
                              storage_path=Path("data/memes"))
        meme_path = await service.get_meme_by_tag("开心")

    Attributes:
        db_path: SQLite 数据库文件路径
        storage_path: 表情包图片文件存储目录
    """
    def __init__(self, db_path: Path, storage_path: Path):
        """
        初始化表情包服务。

        自动创建数据库目录和存储目录，同步初始化数据库表结构。

        Args:
            db_path: SQLite 数据库文件路径（如 "data/memes.db"）
            storage_path: 表情包图片文件存储目录路径
        """
        self.db_path = db_path
        self.storage_path = storage_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        self._init_db_sync()  # 同步初始化表

    def _init_db_sync(self):
        """
        同步初始化数据库表（只在启动时调用一次）。

        创建三张表：
          - memes：表情包主表（id, file_hash, file_path, source, group_id, user_id, ...）
          - tags：标签表（id, name），name 唯一索引
          - meme_tags：表情包-标签关联表（多对多）

        同时设置 SQLite PRAGMA 参数优化性能（cache_size, temp_store）。
        """
        import sqlite3

        from core.config_view import MemoryServiceConfig
        _cfg = MemoryServiceConfig.from_global()
        conn = sqlite3.connect(self.db_path)
        try:
            # PRAGMA 与建表共用 try 块：任一语句异常都统一由 finally 关闭连接
            conn.execute(f"PRAGMA cache_size = -{_cfg.sqlite_cache_size_kb}")
            conn.execute(f"PRAGMA temp_store = {_cfg.sqlite_temp_store}")
            cursor = conn.cursor()
            cursor.execute(_MEMES_TABLE_DDL)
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
            # 旧版 group_id/user_id 为 INTEGER（OneBot 纯数字 ID），
            # 现已统一为命名空间字符串（qq:u: / qqbot:u: / wechat:u: …），
            # 启动时自动做一次幂等的表结构迁移（含数据库文件备份）。
            self._migrate_ids_to_text(conn)
        finally:
            conn.close()

    def _migrate_ids_to_text(self, conn) -> None:
        """把 memes 表的 group_id/user_id 从 INTEGER 迁移为 TEXT。

        迁移前会把数据库文件复制为 ``memes.db.pre-id-migration-<时间>.bak``，
        迁移后旧值按 :func:`base.identity.normalize_*` 规则转换为命名空间 ID
        （纯数字 → ``qq:u:<数字>`` / ``qq:g:<数字>``；已命名空间的值原样保留）。
        已是 TEXT 列时直接返回（幂等，可安全重复启动）。
        """
        columns = {
            row[1]: (row[2] or "").upper()
            for row in conn.execute("PRAGMA table_info(memes)").fetchall()
        }
        if "TEXT" in columns.get("group_id", "") and "TEXT" in columns.get(
            "user_id", ""
        ):
            return

        backup_path = self.db_path.with_name(
            f"{self.db_path.name}.pre-id-migration-{datetime.now():%Y%m%d-%H%M%S}.bak"
        )
        shutil.copy2(self.db_path, backup_path)
        logger.info(f"表情包库 ID 列迁移：已备份数据库到 {backup_path}")

        rows = conn.execute(
            "SELECT id, file_hash, file_path, source, group_id, user_id, "
            "created_at, usage_count, last_used FROM memes"
        ).fetchall()

        def _convert(value, normalizer):
            if value is None or str(value) == "":
                return None
            return normalizer(value) or None

        converted = [
            (
                row[0],
                row[1],
                row[2],
                row[3],
                _convert(row[4], normalize_group_id),
                _convert(row[5], normalize_user_id),
                row[6],
                row[7],
                row[8],
            )
            for row in rows
        ]

        conn.execute("BEGIN")
        conn.execute("ALTER TABLE memes RENAME TO memes_legacy_ids")
        conn.execute(_MEMES_TABLE_DDL)
        conn.executemany(
            "INSERT INTO memes (id, file_hash, file_path, source, group_id, "
            "user_id, created_at, usage_count, last_used) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            converted,
        )
        conn.execute("DROP TABLE memes_legacy_ids")
        conn.commit()
        logger.info(f"表情包库 ID 列迁移完成：{len(converted)} 条记录转为命名空间 TEXT")

    async def add_meme(self, file_hash: str, file_path: str, source: str,
                    group_id: str | int | None = None,
                    user_id: str | int | None = None,
                    tags: list[str] | None = None) -> int:
        """
        添加一条表情包记录到数据库。

        事务性操作：先插入 memes 表，再建立标签关联。
        如果 tags 中有新标签名，自动插入 tags 表。
        哈希冲突时（IntegrityError）返回 -1。

        Args:
            file_hash: 文件 SHA256 哈希值（唯一约束，用于去重）
            file_path: 表情包文件的存储路径
            source: 来源标识（如 "auto_collect"、"manual_add"）
            group_id: 来源群 ID（命名空间字符串如 ``qq:g:123``；旧纯数字自动转换）
            user_id: 上传用户 ID（命名空间字符串如 ``qq:u:123``；旧纯数字自动转换）
            tags: 关联标签名称列表（自动去重并转小写）

        Returns:
            新增表情包的 ID，失败（哈希重复或异常）时返回 -1
        """
        group_val = normalize_group_id(group_id) or None if group_id else None
        user_val = normalize_user_id(user_id) or None if user_id else None
        async with aiosqlite.connect(self.db_path) as conn:
            try:
                await conn.execute("BEGIN")
                cursor = await conn.execute("""
                    INSERT INTO memes (file_hash, file_path, source, group_id, user_id)
                    VALUES (?, ?, ?, ?, ?)
                """, (file_hash, file_path, source, group_val, user_val))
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

    async def add_meme_from_url(self, url: str, source: str,
                                    user_id: str | int | None = None,
                                    group_id: str | int | None = None,
                                    tags: list[str] | None = None) -> int:
        """
        从 URL 下载图片并添加为表情包。

        处理流程：
          1. 下载图片二进制数据
          2. 保存到临时文件，计算 SHA256 哈希
          3. 检查哈希是否已存在（去重）
          4. 移动到正式存储目录（文件名为 hash.ext）
          5. 添加数据库记录
          6. 清理临时文件（finally 块保证）

        Args:
            url: 图片下载 URL
            source: 来源标识
            user_id: 上传用户 ID（命名空间字符串；旧纯数字自动转换）
            group_id: 来源群 ID（命名空间字符串；旧纯数字自动转换）
            tags: 关联标签列表

        Returns:
            新增表情包的 ID，失败时返回 -1
        """
        # 下载图片数据
        img_data = await download_image(url, timeout=10.0)
        if not img_data:
            logger.error("添加表情包：图片下载失败")
            return -1

        # 保存到临时文件（UUID 避免同用户/群并发收集时互相覆盖；
        # 命名空间 ID 含 ":" 等字符，先转成文件名安全字符）
        import uuid as _uuid
        owner = str(user_id or group_id or "unknown")
        safe_owner = re.sub(r"[^0-9A-Za-z_.-]+", "_", owner)[:48]
        temp_path = self.storage_path / f"temp_{safe_owner}_{_uuid.uuid4().hex}.jpg"
        try:
            # 写盘 + 读盘哈希放入线程池，避免事件循环内同步 IO 阻塞消息热路径
            def _write_and_hash() -> str | None:
                temp_path.write_bytes(img_data)  # 直接写入二进制数据
                return calculate_file_hash(temp_path)

            file_hash = await asyncio.to_thread(_write_and_hash)
            if not file_hash:
                return -1

            if await self.check_hash_exists(file_hash):
                logger.debug(f"图片哈希重复：{file_hash}")
                return -1

            # 确定文件扩展名并移动文件（先剥离 URL 查询串，
            # 否则 ?term=x 会进入扩展名，Windows 下 ? 是非法文件名字符）
            from urllib.parse import urlparse
            ext = Path(urlparse(url).path).suffix or ".jpg"
            # 防御：扩展名只保留字母数字，过长视为无效
            if not ext[1:].isalnum() or len(ext) > 10:
                ext = ".jpg"
            new_path = self.storage_path / f"{file_hash}{ext}"
            temp_path.rename(new_path)

            # 添加记录到数据库
            return await self.add_meme(
                file_hash=file_hash,
                file_path=str(new_path),
                source=source,
                group_id=group_id,
                user_id=user_id,
                tags=tags
            )
        finally:
            # 确保临时文件被清理
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)
        return -1

    async def check_hash_exists(self, file_hash: str) -> bool:
        """检查文件哈希是否已存在（用于去重）。

        Args:
            file_hash: 文件 SHA256 哈希值

        Returns:
            True 表示已存在，False 表示不存在
        """
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute("SELECT id FROM memes WHERE file_hash = ?", (file_hash,))
            return await cursor.fetchone() is not None

    async def get_meme_by_tag(self, tag: str) -> str | None:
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
            tag_list = [t.strip().lower() for t in tag.split(",") if t.strip()]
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
                placeholders = ",".join(["?"] * len(tag_list))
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

    async def get_meme_by_tag_fuzzy(self, tag: str) -> str | None:
        """
        模糊匹配标签查找表情包。

        当精确匹配失败时，使用 LIKE 模糊查询作为降级策略。
        支持逗号分隔的多标签，对每个标签分别做模糊匹配。

        Args:
            tag: 模糊标签名（如 "开心"、"开心,搞笑"）

        Returns:
            匹配的表情包文件路径，未找到时返回 None
        """
        result = await self.get_meme_by_tag(tag)
        if result is not None:
            return result

        tag_list = [t.strip().lower() for t in tag.split(",") if t.strip()]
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

    async def get_meme_info(self, meme_id: int) -> dict | None:
        """获取单个表情包的完整信息（含标签列表）。

        Args:
            meme_id: 表情包 ID

        Returns:
            包含 id, file_hash, file_path, source, group_id, user_id,
            created_at, usage_count, last_used, tags 的字典（group_id/user_id
            为命名空间字符串），不存在时返回 None
        """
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

    async def update_tags(self, meme_id: int, new_tags: list[str]):
        """
        覆盖更新表情包的标签。

        事务性操作：先删除旧标签关联，再插入新标签关联。
        新标签中不存在的标签名自动插入 tags 表。
        如果 new_tags 为空列表，仅删除旧关联不插入新标签。

        Args:
            meme_id: 表情包 ID
            new_tags: 新标签名称列表（自动去重并转小写）
        """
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
        """增加表情包的使用次数并更新最后使用时间。

        Args:
            file_path: 表情包文件路径（用于定位记录）
        """
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("""
                UPDATE memes
                SET usage_count = usage_count + 1, last_used = CURRENT_TIMESTAMP
                WHERE file_path = ?
            """, (file_path,))
            await conn.commit()  # 可选，因为自动提交模式下也会提交

    async def get_meme_id_by_path(self, file_path: str) -> int | None:
        """根据文件路径获取表情包 ID。

        Args:
            file_path: 表情包文件路径

        Returns:
            表情包 ID，未找到时返回 None
        """
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute(
                "SELECT id FROM memes WHERE file_path = ?", (file_path,)
            )
            row = await cursor.fetchone()
            return row[0] if row else None

    async def random_meme(self) -> str | None:
        """随机返回一个表情包的文件路径。

        委托给 get_meme_by_tag("随机")，使用随机偏移优化。

        Returns:
            表情包文件路径，无可用表情包时返回 None
        """
        return await self.get_meme_by_tag("随机")

    async def delete_meme(self, meme_id: int, delete_file: bool = False) -> bool:
        """删除表情包记录，可选同时删除磁盘文件。

        事务性操作：先查询文件路径（如需删除文件），再删除数据库记录。
        删除文件失败不阻断数据库操作。

        Args:
            meme_id: 表情包 ID
            delete_file: 是否同时删除磁盘上的图片文件，默认 False

        Returns:
            True 表示删除成功，False 表示失败
        """
        async with aiosqlite.connect(self.db_path) as conn:
            try:
                await conn.execute("BEGIN")
                file_path: str | None = None
                if delete_file:
                    cursor = await conn.execute("SELECT file_path FROM memes WHERE id = ?", (meme_id,))
                    row = await cursor.fetchone()
                    if row:
                        file_path = row[0]

                await conn.execute("DELETE FROM memes WHERE id = ?", (meme_id,))
                await conn.commit()

                # 文件删除失败不阻断（DB 已提交），仅记录警告；
                # 不能放进上面的 try-except 走 rollback（对已提交事务是 no-op 且误报失败）
                if delete_file and file_path and Path(file_path).exists():
                    try:
                        Path(file_path).unlink()
                    except OSError as e:
                        logger.warning(f"删除表情包文件失败（记录已删除）: {file_path}: {e}")
                return True
            except Exception as e:
                await conn.rollback()
                logger.error(f"数据库 删除表情包失败: {e}")
                return False

    async def list_memes(self, page: int = 1, page_size: int = 10, tag_filter: str | None = None) -> tuple[list[dict], int]:
        """
        分页查询表情包列表，支持按标签过滤。

        每项包含 id、file_path、tags（逗号分隔转列表）、usage_count。
        可选参数 tag_filter 用于按精确标签名过滤（非模糊匹配）。

        Args:
            page: 页码（从 1 开始），默认 1
            page_size: 每页条数，默认 10
            tag_filter: 可选，按标签精确过滤

        Returns:
            (表情包列表, 总记录数)
        """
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

                # 先用子查询按标签过滤，再 LEFT JOIN 拼出该表情的全部标签；
                # 直接 WHERE t.name = ? 会使 LEFT JOIN 退化为 INNER JOIN，
                # GROUP_CONCAT 只能拼出被过滤的那一个标签
                cursor = await conn.execute("""
                    SELECT m.id, m.file_path, GROUP_CONCAT(t.name), m.usage_count
                    FROM memes m
                    LEFT JOIN meme_tags mt ON m.id = mt.meme_id
                    LEFT JOIN tags t ON mt.tag_id = t.id
                    WHERE m.id IN (
                        SELECT mt2.meme_id FROM meme_tags mt2
                        JOIN tags t2 ON mt2.tag_id = t2.id
                        WHERE t2.name = ?
                    )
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
                tags = tags_str.split(",") if tags_str else []
                memes.append({
                    "id": meme_id,
                    "file_path": file_path,
                    "tags": tags,
                    "usage_count": usage_count if usage_count is not None else 0
                })
            return memes, total

    async def export_all(self) -> dict:
        """导出所有表情包记录（用于备份/迁移）。

        Returns:
            {"memes": [(id, file_hash, file_path, source, group_id, user_id,
                        created_at, usage_count, last_used), ...]}
        """
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute("SELECT id, file_hash, file_path, source, group_id, user_id, created_at, usage_count, last_used FROM memes")
            rows = await cursor.fetchall()
            return {"memes": rows}
