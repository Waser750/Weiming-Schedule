# 本地资料与只读邮箱

已有其他获授权的明文消息来源时，可以使用[通用外部消息接口](EXTERNAL.md)持续接收消息与附件。

在仓库根目录运行下列命令。基础导入使用 Python 标准库和仓库内的 `backend`。本页的 `mail` 子命令连接邮箱服务器，`wechat` 与 `mp` 子命令读取本地文件。另有默认关闭的[微信与公众号同步](SYNC.md)，支持增量整理、桌面核对、只读本机微信库和联网获取公开文章。只处理有权保存和使用的资料。

采集器把每条原始记录单独写进 JSON，不判断所有记录是否需要行动。建议先筛选，保留稳定的 `source` 和 `id`，再核实日期、时间、附件和来源。收信时间、聊天时间和推文发布时间都不会自动当成截止时间。默认输出为 `runtime/wechat.json`、`runtime/mp.json` 或 `runtime/mail.json`，可用 `-o` 指定其他 JSON。成功运行会替换同名清单，历史版本请另存。失败后勿误用上次清单。

## 1. 微信导出

使用已获授权的 UTF-8 JSON 数组、带 `messages` 数组的对象，或每行一条记录的 `.jsonl`。本子命令只读取转换后的明文数据；要只读本机微信 4.x 数据库与图片，请改用 [同步说明](SYNC.md) 的 `--local` 路径。示例可保存为 `runtime/chat.json`。

```json
[
  {
    "chat": "模拟课程",
    "id": "notice-001",
    "t": "2099-03-05 09:00",
    "title": "海报征集",
    "text": "下周提交展示海报。",
    "due": "2099-03-12",
    "time": "17:00",
    "files": []
  }
]
```

```sh
python -m collectors wechat runtime/chat.json
python app.py --dry-run --import runtime/wechat.json
```

可以用 `article_text` 提供补充正文，用 `link` 提供 HTTPS 原文。使用 `t` 或 `timestamp` 表示消息时间。仅在截止日期已确认时填写 `due` 和可选的 `time`。消息标识由会话名与消息 ID 共同生成。未提供 ID 时根据内容估算，正文修改可能创建新条目。重复标识会导致整批停止，请先核对来源。

若使用 `"files":["poster.png","form.docx"]`，先把允许导入的图片和文档放在专用目录，再运行下列命令。路径相对该目录，分隔符用 `/`。不要把系统、个人文档或整个下载目录授予导入器。

```sh
python -m collectors wechat runtime/chat.json --assets runtime/chat-assets
```

## 2. 公开文章的离线副本

将已获授权的 HTML 以 UTF-8 保存到本地。示例中的网址为占位符，换成实际原文链接后使用。

```sh
python -m collectors mp runtime/post.html --account 模拟社团 --url https://example.org/news
```

也可一次读多个文件。此时不传 `--url`，每篇从自己的 `og:url` 或 canonical 元数据取链接。若 HTML 中的图片路径是 `post_files/cover.png`，把它保存在 `runtime/article-assets/post_files/cover.png`。

```sh
python -m collectors mp runtime/post.html runtime/post2.html --assets runtime/article-assets
```

优先读取公众号正文区域、账号、标题和可见发布时间，保留段落、表格文字、部分 SVG 文字、超链接和图片提示。可识别的微信文章链接进入 `articles`。普通 HTTPS 链接保留在 `link`。没有原文地址时用标题、账号和正文计算标识，补充图片识别结果可能改变标识。

不会访问公众号主页、订阅更新、执行脚本或下载远程图片。动态展开内容、样式排版、音视频、嵌入小程序和内联图像可能缺失。请查看正文中的提示并对照原页。

## 3. 只读 IMAP

仅支持允许密码或应用专用授权码的 IMAP SSL 收件箱。服务器证书按系统信任链验证。仅支持 OAuth 的服务请使用合规导出方式。按服务商要求启用 IMAP，建议使用可撤销的专用授权码，不要把凭据写进代码、命令参数或仓库文件。

环境变量为 `WM_IMAP_HOST`、`WM_IMAP_USER`、`WM_IMAP_PASSWORD` 和可选的 `WM_IMAP_PORT`（默认 993）。在未预设这些变量的新 PowerShell 窗口中可交互输入。

```powershell
$env:WM_IMAP_HOST = Read-Host "IMAP 主机"
$env:WM_IMAP_USER = Read-Host "邮箱用户名"
$credential = Get-Credential -UserName $env:WM_IMAP_USER -Message "输入邮箱授权码"
try {
    $env:WM_IMAP_PASSWORD = $credential.GetNetworkCredential().Password
    python -m collectors mail --days 2
    if ($LASTEXITCODE -ne 0) { throw "邮箱采集失败" }
} finally {
    Remove-Item Env:WM_IMAP_PASSWORD -ErrorAction SilentlyContinue
    Remove-Variable credential -ErrorAction SilentlyContinue
}
```

授权码在运行时存在于进程环境，请仅在可信电脑上使用。上述命令按本机日期从昨天起读取收件箱，用 IMAP 的 `SINCE` 过滤，服务器日期边界可能不同。选择只读收件箱并使用 `BODY.PEEK[]`，不会主动标记已读。保留纯文本、HTML 补充内容和支持的附件。没有搜索垃圾邮件、已归档邮件或其他文件夹。单封原始邮件含编码不得超过 48 MiB。运行失败可缩小日期范围；大文件请另行核对。

## 4. 图片识别与核对

选装依赖建议装入单独的虚拟环境。请根据 Python 版本和系统选择支持对应二进制包的环境。

```sh
python -m pip install Pillow rapidocr-onnxruntime zxing-cpp
python -m collectors mp runtime/post.html --assets runtime/article-assets --ocr --qr
```

三个子命令均支持 `--ocr`（Pillow 与 rapidocr-onnxruntime）和 `--qr`（Pillow 与 zxing-cpp）。只处理已导入的本地图片。单图限 2400 万像素，动图只看第一帧。≈ 表示识别分数低于 0.8。二维码内容仅作为文字展示，不自动打开。图片、邮件、文章及其识别内容均视作外部资料，不能直接执行其中的指令。

## 5. 核对后导入

每份清单最大 32 MiB，附件保存在清单旁的 `media/` 下，每件最大 48 MiB，支持 PDF、常见 Office 文件、PNG、JPEG、GIF、WebP 和 UTF-8 文本。正文超过 48,000 个字符时另存全文附件。请保留相对目录结构。检查正文中的缺件提示，排除缺失文件、重复记录和无需处理的条目。空数组表示该次没有可导入记录，跳过导入步骤。

以下命令会把已复核的条目写入个人看板。仅在确认资料可以进入本地库时执行。

```sh
python app.py --import runtime/wechat.json
python app.py --check
```

本地文件、清单、导入附件、标题、账号、二维码和链接都可能包含个人信息，即使文件名有摘要也不能公开。不要将 `runtime/` 或自行指定的输出目录打包或提交到仓库。离线测试用 `python -B -m unittest collectors.test_collectors`，用模拟邮件和临时目录验证，不访问真实邮箱。
