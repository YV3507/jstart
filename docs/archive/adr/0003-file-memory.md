# ADR-0003: 文件记忆而非纯向量库

- **Date**: 2026-03-01
- **Last reviewed**: 2026-07-14
- **Status**: Accepted
- **Deciders**: Jstart Team

## Context

需要为 LLM 提供长期记忆。

## Decision

文件系统 + FTS5（默认），ChromaDB 为可选后端。

- **零外部依赖**：仅需 aiosqlite，无需 Docker 容器
- **安装即用**：克隆→安装→启动，三步完成
- **混合检索**：FTS5 + 排序公式 + 可选 Rerank

## Consequences

- 可通过 `memory_backend=chromadb` 一键切换至 ChromaDB 后端
- 文件后端适合中小规模部署，ChromaDB 适合需要向量语义检索的场景
- 排序公式（时间权重 + 语义相似度 + 重要性 + 角色加成）可由 Rerank 服务进一步优化
