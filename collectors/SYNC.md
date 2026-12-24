# 微信与公众号同步

这是独立的可选入口。安装、启动看板或查看演示均不会启动同步。只处理有权使用的资料。桌面核对和公开文章获取属于实验功能，未经真实账号联调，平台更新后可能失效。先阅读[项目风险说明](../README.md)和[隐私检查](../docs/privacy.md)。不确定是否有权使用时保持关闭。

## 先用两条虚构消息离线验证

在源码根目录执行。命令以独占方式创建文件，如已存在请检查原文件，不要覆盖。使用 UTF-8 编码的 JSON。

```sh
python -c "from pathlib import Path as P; d=P('runtime'); d.mkdir(exist_ok=True); (d/'wechat-settings.json').open('xb').write(P('examples/wechat.example.json').read_bytes())"
python -c "from pathlib import Path as P; P('runtime/practice.jsonl').open('xb').write(P('examples/chat.jsonl').read_bytes())"
```

只编辑本地的 `runtime/wechat-settings.json`。首次练习可将**本地副本**内容改成以下配置。

```json
{
  "enabled": true,
  "exports": [{"path": "practice.jsonl"}]
}
```

```sh
python -m collectors.sync
python -m collectors.sync
```

全新目录下第一次新增 2 条，第二次变化 0 条。这个配置只读本地文件。若要直接测试分块，第一次改用 `python -m tools.prepare --sync --batch practice`。这两个入口共用同一份增量状态。

## 按需选择来源

[出厂模板](../examples/wechat.example.json)所有开关为 false，名单为空。只有 `enabled` 为 true 才可运行。未指定的来源留空。桌面与直接联网另有命令行开关，每次运行都要显式选择。

| 配置 | 作用与注意事项 |
| --- | --- |
| `exports` | 如 `[{"path":"chat.jsonl","assets":"chat-assets"}]`。文件和可选附件目录均相对 runtime，用正斜杠。只放本次允许读取的材料。明文 JSON/JSONL 字段见[本地导出](README.md)。尽量提供稳定的 id、chat、sender、t、text 和 files。 |
| `chats` | 如 `["模拟读书会"]`。只核对名称匹配且已打开、可见的会话。文字断档或相同文本可能重复、遗漏。不会主动打开聊天、翻历史或下载聊天文件。 |
| `profiles` | 如 `[{"name":"模拟画室"}]`。用准确的公众号名称，可补充已知的 username 和 biz 以核对身份。首次请人工复核，重名、有歧义或客户端布局变化时应停止。 |
| `articles` | 如 `[{"url":"https://mp.weixin.qq.com/s/sample_annual_notice"}]`，示例为虚构地址。可选 account、title、date 作为提示。请只填经授权的公开原文地址。 |
| `network` | 设为 true 且本轮带 `--online` 才会直接请求公开文章及获准配图。不会使用浏览器登录态或自动通过验证。不能访问的文章保留缺口。 |
| `follow_shared` | 额外允许从所选消息中跟踪分享的推文。默认关闭。开启后可能对聊天中出现的地址发出请求，请先确认隐私范围。移除导出或聊天后，下轮将按剩余来源核对。 |
| `images` | 允许联网下载文章配图，仍需启用直接联网。遇到未下载的配图会提示。 |
| `ocr`、`qr` | 对支持的本地附件和下载图片识别文字、二维码。依赖安装见[采集器说明](README.md)。不会自动访问二维码内容。 |
| `local` | 设为 true 且本轮带 `--local` 才会只读本机微信 4.x 的数据库，导出最近 `local_days` 天的文字、群公告、卡片、合并转发与媒体占位。需要在本机登录微信并以相同权限运行。不回翻客户端没加载的历史。 |
| `local_images` | 配合 `local`，取得图片 AES 密钥并解开 `msg/attach/*/*/Img/*.dat`（含 wxgf），同时把聊天图片消息与可读图片按摘要对账（`image-coverage.json`）。需要 `cryptography` 与 `Pillow`，wxgf 另需 `ffmpeg`。密钥缓存与解密副本只写入 `runtime/wechat-sync/local/`，每次启动前重新核对。 |
| `local_files` | 配合 `local`，为已下载的文件消息与合并转发内文件生成 `files-manifest.json`，并把 PDF/DOCX/XLSX/文本抽成文字副本。未下载的文件只标记为缺失，不会去拉取。 |
| `local_db` | 可选，微信 `db_storage` 绝对路径。公开版按**单账号**设计：留空时从 `%APPDATA%\Tencent\xwechat\config\*.ini` 与 `文档\xwechat_files\*\db_storage` 推断，发现多个账号目录时返回空并要求显式填写（多个账号同时运行请填当前那一个）。 |
| `local_days` | 1 至 30，默认 1。只导出最近若干天的消息与群公告；图片批次固定至少覆盖 7 天。 |
| `local_image_key` | 可选，16 位 ASCII 图片 AES 密钥。图片密钥缓存在磁盘、未必常驻进程内存（微信重启后可能扫不到），此时可显式填写；留空则先用缓存密钥验证样本 `.dat`，失败再扫 `Weixin.exe` 内存。 |
| `skip_chats` | 可选，要排除的群显示名数组。在读取消息表、群公告、图片目录、文件、转发与分享链接前排除，排除项不计入阅读量。 |
| `skip_groups` | 可选，`{"稳定群ID": ["别名1","别名2"]}`。按群 ID 排除，改群名后仍然生效；同名但不同 ID 的群不受影响。别名需同时出现在 `skip_chats` 中。 |
| `limit` | 1 至 40，默认 12。分别限制每个公众号本轮新增链接数和整批在线文章请求数。每篇最多尝试 60 张图，整批最多 160 张，另有体积限制。 |

### 仅在获准的 Windows 交互会话核对桌面

需要 PowerShell 7.2+、已登录的微信桌面客户端以及客户端可读的界面。建议使用单独的交互会话。先在目标会话的 PowerShell 中运行 `(Get-Process -Id $PID).SessionId`，将正整数填入本地配置的 `session`，并将 `desktop` 设为 true，填写 chats 或 profiles。该编号只验证 Windows 会话，无法验证登录者身份，重登录后请重新核实。

公众号操作可能搜索、切换焦点、打开或关闭本次新建的标签并改变已读状态。客户端可自行联网，即使没有指定 `--online`。核对公众号前需要空闲一段时间，`idle_seconds` 默认 60，可设 15 至 3600。请勿与本人操作或其他自动化并行。锁屏、最小化、同名窗口、缺少可访问文字都可能导致失败。

```sh
python -m collectors.sync --desktop
python -m collectors.sync --online
python -m collectors.sync --desktop --online --history
python -m collectors.sync --local
```

以上分别为桌面核对、直接获取已知文章、两者合用并尝试补读主页历史、只读本机微信库与图片。按需选择一条。若配置了桌面名单却未指定桌面核对，本轮会提示覆盖不足。补读仅限可到达的列表，聊天不会回翻。只有链接时会标为正文待补。图集、封面、表格、部分背景及动画静态图层可以提取。交互组件、小程序、音视频、动画顺序和识别结果仍需看原文确认。

### 只读本机微信库（`--local`）

- 数据库：在本机 `Weixin.exe` 进程内存里只读查找数据库密钥，先用 SQLCipher 第 1 页 HMAC 校验再使用。只解 `session/session.db`、`contact/contact.db`、`message/message_0.db`、`message/biz_message_0.db` 这 4 个主库，解密副本写入 `runtime/wechat-sync/local/decrypted/`，不覆盖也不修改源文件。库 salt 变化或客户端退出时拒绝沿用旧副本，宁可报错。
- 消息：读 `Msg_*` 表最近 `local_days` 天的文字（含 zstd 压缩列）、链接/公众号卡片、合并转发（最多 6 层/2000 项，带缺口报告）、媒体类型占位，以及 `contact.db` 的群公告。附件只读取客户端已下载到 `msg/file` 的本地副本，按消息 md5 校验（有 md5 时）；没下载的会在正文里标「未下载附件」。
- 排除群：`skip_chats`/`skip_groups` 在查询消息表、群公告、图片目录、文件、转发与 `follow_shared` 链接前生效；排除项不计入本轮阅读量。同一策略由 `collectors/skip.py` 统一实现。
- 图片：用 16 位 ASCII 的 AES 密钥解 `.dat`（AES-128-ECB + 明文段 + 尾部单字节 XOR），`wxgf` 需要 `ffmpeg` 取最大 HEVC 分片。每张图片用底部 1/3 亮度标准差判断是否完整，低于 8 标记为可能不完整。密钥缓存在 `image-key.json`，优先用缓存验证样本、失败再扫 `Weixin.exe` 内存；也可用 `local_image_key` 显式指定。密钥未必常驻内存，微信重启后可能扫不到。图片消息按 md5/原图摘要与本机普通版、高清版、缩略图、文件副本对账，结果写 `image-coverage.json` 与 `images-manifest.json`，仅缩略缓存或无可读副本记为缺口。
- 退出码可能为 2（存在缺口）或非 0（参数/设置/客户端未登录）。首次运行会慢一些（扫描内存、解密 150 MB 级的消息库），之后按 mtime 增量，同一个 `local_days` 内第二次通常只新增变化条目。

## 输出与故障处理

- 终端打印计数和文件位置。`runtime/wechat-sync/` 下每轮的 `时间戳.json` 是新增或变动项，`时间戳.report.json` 是覆盖报告。若有推文，另存同名 HTML 本地阅读页，保留相邻的 media 文件夹。点击原文会联网。个人看板的公众号页可手动刷新，查看原文和最近核对情况。演示库不读取这些同步记录。
- 退出码 0 表示本轮没有检测到缺口，无法证明历史完整。发现缺口时退出 2，查看报告中的 issues、reports 和各账号目录的 profile.json。参数或设置错误也可能返回 2，此时可能没有新报告。不要把上轮结果当成本轮结果。
- `state.json` 记录已采集内容和重试队列，`library.json` 供看板读取。**采集成功不等于已整理或发布。** 有缺口的批次也会记录已采集项。请保留并复核当批清单，用 `python -m pipeline prepare runtime/wechat-sync/实际批次名.json` 单独准备，流程见[整理指南](../pipeline/README.md)。有多批时核对各次变化，避免漏掉已采集的项目。
- `--repeat` 会再次输出当前导出和已知的有效推文，配合联网时按上限重新请求。它不能回放不再可见的聊天。需要定时准备时参照[部署指南](../docs/deploy.md)，使用 `python -m tools.prepare --sync` 和必要的开关。发现缺口会中止分块，成功也不会自动写入日程。
- 停用时先停止外部调度并等待当前任务结束，将本地配置的 `enabled` 改回 false。需要停用某个来源时移除该项，并关闭相应开关。关闭不删除已导入事项、历史清单、明文缓存和备份。不要提交 runtime 或完整报错。
- `runtime/wechat-sync/local/` 存放数据库密钥缓存、图片密钥缓存与解密副本，均为明文、仅本机使用，不要打包或提交。每次运行会重新校验密钥与源库 mtime，发现 salt 变化会停用旧副本。
