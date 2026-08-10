# ADR-0001: FTS5 而非 Elasticsearch

- **Date**: 2026-03-01
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

## Context

需要为长期记忆实现全文搜索。

## Decision

使用 SQLite FTS5。

- **零依赖**：FTS5 是 SQLite 编译组件，无需额外部署
- **性能足够**：单表 10 万条级别查询 < 50ms
- **轻量运维**：数据库文件打包备份，无集群管理成本

## Consequences

- 通过 CJK 重叠度评分和可选 Rerank 服务补偿语义理解方面的不足
- 无需引入 Elasticsearch 集群，降低了部署复杂度和资源消耗
- 数据备份和迁移简单，只需拷贝数据库文件
