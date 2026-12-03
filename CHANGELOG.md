# 版本记录

## v1.1.1

- 修复网易云评论和引用回复中直接显示 `[强]`、`[爆笑]`、`[爱心]` 等文字标记的问题。热门、最新和后续页面均支持 98 种已识别的表情标记。
- 保留 QQ 音乐的原生表情与 `[音频]` 提示。网易云正文中的未知标记、已有 Unicode 表情和 HTTP(S) 链接保留原文。
- 部署可下载独立的 `compose.yaml`，完整源码、部署说明和测试随 `primuse-comments-1.1.1.zip` 提供。已有 Compose 部署可将评论镜像版本更新为 `1.1.1`，在原项目目录执行 `docker compose pull comments` 和 `docker compose up -d comments`。Primuse 继续使用原评论链接。

## v1.1.0

- 提供适用于 AMD64 和 ARM64 的评论服务镜像。下载单份 `compose.yaml` 即可部署。
- 增加 19 组历史歌曲及版本的自动回归，覆盖两家来源的匹配、热门、最新和翻页。发布流程在两种 CPU 架构上运行测试并试装 Compose。
- 接口继续使用 `/primuse/comments`，沿用 v1.0.0 的匹配逻辑、参数和分页格式。

## v1.0.0

- 首次发布网易云和 QQ 音乐双来源评论接口，提供源码 ZIP、Dockerfile 和中文部署说明。
