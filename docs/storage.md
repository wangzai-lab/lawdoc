# 数据存储结构说明

## 默认存储位置

所有数据保存在单个数据目录中（由环境变量 `LAWDOC_STUDIO_DATA` 指定）：

- 本地直接运行：默认 `studio/data`（相对仓库根目录）
- Docker / docker-compose：容器内 `/data`，请通过卷映射到宿主机目录持久化

```
<LAWDOC_STUDIO_DATA>/
├── lawdoc.db                  # SQLite：用户、token、模型表、算力与流水、案件索引、裁决、设置
└── cases/
    └── <case_id>/             # 每个案件一个目录，归属单一用户
        ├── casefile.json      # 底稿：事实、争点、当事人、材料、关系、请求权分析等（唯一数据源）
        ├── materials/         # 上传的原始材料与提取出的文本
        ├── materials_map.json # mid -> 文本，供检索/向量化定位原文使用
        ├── vectors.json       # 本地或远程向量的缓存索引（带模型 tag，换模型自动隔离重建）
        └── build/
            └── <build_id>/    # 每次生成的产物目录（docx/xlsx/pptx/svg/png/html/pdf 与 manifest.json）
```

## 备份与迁移

备份整个 `LAWDOC_STUDIO_DATA` 目录即可完整备份一个实例的全部账号、案件、底稿与产物。

跨机器迁移：

1. 停服（避免 SQLite 写入中途拷贝）。
2. 打包整个数据目录传到新机器。
3. 在新机器用同一个 `LAWDOC_STUDIO_DATA`（或把容器卷映射到解压后的目录）启动。

## 注意事项

- **用户隔离**：案件目录按 `case_id` 组织，但所有读写接口都会校验 `cases.user_id` 与当前登录用户一致；不要直接暴露 `cases/` 目录给静态文件服务。
- **敏感凭据**：用户自配的 LLM / 向量 `api_key` 加密/混淆存储于 SQLite（以代码实现为准，接口只回掩码），`lawdoc.db` 本身属于敏感文件，不要提交到 git。
- **向量索引**：`vectors.json` 记录生成时的 `tag`（本地模型或远程端点+模型名+维度）。换了向量配置后 tag 不一致会自动重建，无需手工清理旧索引。
