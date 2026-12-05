# Primuse Comments

给 Primuse 提供网易云音乐和 QQ 音乐的热门评论、最新评论和翻页。适合在装有 Docker Compose 的 NAS 或服务器上自托管。Primuse 传入歌曲标签即可查询，本服务无需访问曲库数据库。

网易云评论和引用回复中的常见表情标记会显示为标准表情，例如 `[强]` → 👍、`[爱心]` → ❤️。QQ 音乐评论沿用原始正文和表情。

## 部署

在群晖 Container Manager 中新建「项目」，将下方配置粘贴到 YAML 编辑器后启动。也可以把它保存为 `compose.yaml`，在同一目录运行 `docker compose up -d`。Docker 会自动选择 AMD64 或 ARM64 镜像。

```yaml
services:
  netease:
    image: moefurina/ncm-api:4.41.1@sha256:2fcf4dc49313109a91f6cec99c6b36ebd17e8f1fdc89686121dfd14525937896
    restart: unless-stopped
    environment:
      ENABLE_GENERAL_UNBLOCK: "false"
  comments:
    image: ghcr.io/meepokiki/primuse-comments:1.3.0
    restart: unless-stopped
    environment:
      PRIMUSE_MATCH_INDEX: /var/lib/primuse/matches.db
    volumes:
      - match-index:/var/lib/primuse
    depends_on:
      - netease
    ports:
      - "127.0.0.1:${PRIMUSE_PORT:-18763}:8080"

volumes:
  match-index:
```

在新建的空目录中，也可以用以下命令下载同一份配置并启动：

```sh
curl -fL -o compose.yaml https://github.com/MeepoKiki/primuse-comments/releases/download/v1.3.0/compose.yaml
docker compose up -d
```

默认入口为 `http://127.0.0.1:18763/primuse/comments`。此地址仅限部署主机访问。要在手机上使用，请将自己的 HTTPS 域名反向代理到这个入口，并在 Primuse 的评论源中填写完整地址，例如 `https://music.example.com/primuse/comments`。若端口已占用，可在同一目录的 `.env` 中设置 `PRIMUSE_PORT=18764`，并相应调整代理目标。接口本身没有账号认证。

已有部署升级时，先备份当前 Compose 文件，保留原项目名、端口和反向代理。使用新版 Compose 执行 `docker compose pull` 和 `docker compose up -d`。原来通过源码挂载或自定义网络部署的用户，请先将自己的部署设置合并到新文件。Primuse 可以继续使用原评论地址。

## 搜索加速与索引

从 v1.2.0 升级时，在原项目目录把评论镜像标签改为 `1.3.0`，保留索引数据卷，然后运行 `docker compose pull comments` 和 `docker compose up -d --no-deps comments`。启动时会在原 SQLite 索引中补建地区曲名表。新安装从空库开始积累本机的匹配记录。

新安装从空索引开始。首次成功匹配后，服务按原始歌名、歌手、专辑、整数时长和热门／最新排序保存平台曲目编号。后续首页请求直接用编号读取实时评论。记录有效期为 30 天；标签变化、记录过期、原编号读不到评论时，会重新匹配。学习记录需要完整的四项歌曲标签和有正文的首页结果。

从 v1.1.1 升级时，请同时更新镜像、`PRIMUSE_MATCH_INDEX` 和数据卷配置。默认的 `match-index` 命名卷可跨容器重建保存索引。保持 Compose 项目名一致，执行 `docker compose down` 时请保留数据卷；`down -v` 会删除项目的命名卷。回退时，在原项目目录恢复备份的 Compose 文件并执行 `docker compose up -d`。

已有自建索引的部署应继续挂载原数据目录到 `/var/lib/primuse`，并先停评论容器、备份整个索引目录。使用发布镜像时，确保容器用户 `nobody`（UID 65534）能读写该目录和数据库文件。使用发布镜像自带的新版程序时，请移除旧的 `/app/comments.py` 源码挂载。

## 验证

在部署主机运行下面的命令。把 `hot` 换成 `latest` 即可检查最新排序。容器刚启动时，上游可能需要几秒钟就绪。

```sh
curl -G 'http://127.0.0.1:18763/primuse/comments' \
  --data-urlencode 'title=坏的好人' \
  --data-urlencode 'artist=A-Mei Chang' \
  --data-urlencode 'album=偷故事的人' --data-urlencode 'duration=324' \
  --data-urlencode 'sort=hot' --data-urlencode 'limit=5'
```

| 参数 | 用法 |
| --- | --- |
| `title` | 必填，曲库中的原始歌名 |
| `artist`、`album` | 歌手署名、专辑名，建议保留原标签 |
| `duration` | 可选，整数秒。区分录音室版、现场及不同场次时尤其有用 |
| `sort` | `hot` 为热门，`latest` 为最新 |
| `page`、`limit` | 页码从 1 开始，每页默认 20 条，可设为 1–100 |
| `cursor` | 翻页时原样传回上一页的 `nextCursor`，同时增加 `page`；保持曲目信息与排序相同 |

有正文时，响应的 `source` 为 `netease` 或 `qq`，`songId` 是对应平台的曲目 ID。评论文本在 `comments[].content`。有下一页时检查 `hasMore` 和 `nextCursor`。空数组表示本次没有取得可显示的评论；上游没有公开评论、标签缺失或无法确认录音均可能导致为空。上游请求异常可能返回 HTTP 502。

## 匹配规则

常规匹配未取得评论时，若请求含完整的歌名、歌手、专辑和时长，服务会尝试地区曲名。它可以查询 Apple 的美国和台湾发行目录，核对曲目编号、歌手编号和时长，再用当地名称去网易云和 QQ 音乐查评论。例如英文标签 `The Hoarder · Hebe Tien` 可以对应《值得纪念的垃圾》。这条回退路径需要能访问 `itunes.apple.com`。

对于把影视说明或 `feat.` 写进歌名的曲目，服务可分开核对主歌名和参与歌手，再检查时长和版本。QQ 歌曲详情中的完整标题也参与核对，便于区分原版、混音版和伴奏版。

- 首次匹配优先查网易云。需要查 QQ 音乐时，先用搜索建议找唯一候选，再从歌曲详情核对编号、歌名、歌手、专辑和时长。无法确认或候选没有评论时，回到完整搜索。
- 用 OpenCC 统一简繁体，并识别部分中英文双语歌名、歌手目录别名和经过核对的艺名，例如 A-Mei Chang／张惠妹。
- 对影视副标题、合唱署名、现场录音结合专辑、版本标记及可用时长筛选。标签不足时仍可能漏配或串版本。
- 翻页游标携带平台和曲目 ID，避免第二页重新搜索到另一首歌。

QQ 的歌曲搜索和按编号读取评论使用独立接口。命中持久化索引时，即使歌曲搜索暂时故障，只要评论接口可用，仍可读取评论。首次搜索耗时取决于上游响应。

首次安装需能访问 GitHub 容器仓库（GHCR）和 Docker Hub。运行时需能访问两家音乐平台。[评论服务镜像](https://github.com/MeepoKiki/primuse-comments/pkgs/container/primuse-comments) · [网易云适配镜像](https://hub.docker.com/r/moefurina/ncm-api)

停止服务可在项目目录运行 `docker compose down`。

如果 Docker 提示 `could not find an available, non-overlapping IPv4 address pool`，表示宿主机的默认网络地址池已用尽。请为本项目的 Compose 默认网络指定一个与本机局域网、VPN 和现有容器网络都不重叠的子网，再重新启动。

## 开发与回归

在源码目录执行 `python -m pip install --require-hashes -r requirements.txt`，然后执行 `python -m unittest discover -s tests -v`。测试通过本地 HTTP 入口查询 25 组歌曲及版本，覆盖热门、最新和翻页。其他用例检查地区曲目编号、影视副标题、合作署名、索引持久化和来源回退。

GitHub Actions 在原生 AMD64 和 ARM64 机器上运行同一套测试。发布版本时，流程将通过测试的两个镜像合并到同一个版本标签，再在两种架构上以匿名身份使用单份 Compose 试装。两边均通过后发布 GitHub Release。[版本记录](CHANGELOG.md)

## 开源许可证

本项目采用 [MIT 许可证](LICENSE)。允许商用、修改和再分发，在软件副本或实质性部分中须保留版权和许可声明。
