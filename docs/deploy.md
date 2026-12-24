# 本机部署指南

## 选择运行方式

| 需要的功能 | 安装项 |
| --- | --- |
| 单机看板、附件查看、JSON 导入、复审、只读邮件及本地消息转换 | Python 3.11+，含标准库 sqlite3 |
| 提取 PDF 文字 | 可选 Python 包 pypdf。浏览器查看 PDF 不依赖它 |
| 图片文字、二维码 | 可选 Pillow、rapidocr-onnxruntime、zxing-cpp，取决于平台可用的二进制包 |
| [微信和公众号增量同步](../collectors/SYNC.md) | 文件或公开文章使用 Python 3.11+。可选桌面核对另需 Windows、PowerShell 7.2+ 和已登录的微信桌面客户端。只读本机微信数据库需 Windows、已登录的微信 4.x 客户端和 `cryptography`；图片另需 `Pillow`，`wxgf` 另需 `ffmpeg` |
| 教学网离线转换 | Node.js 22+ |
| 教学网登录扫描、网页回归测试 | Node.js 22+、Playwright 及 Chromium |
| 生成 AI 草稿 | 自行启动可信的本地 OpenAI 兼容模型服务，详细参数见[复审说明](../pipeline/README.md) |

下载源码后解压到可写的个人目录，避免共享网盘同步。有空格或中文的目录可以正常使用。所有命令从仓库根目录执行。Windows 的 `python` 也可换成 `py -3`，macOS / Linux 可换成 `python3`。

```sh
python --version
python -c "import sqlite3; print(sqlite3.sqlite_version)"
python app.py --demo --check
python app.py --demo --open
```

检查会初始化演示库，首次有 11 项。数据按首次运行日期生成，后续保留编辑。要重新体验全新演示，可把发布包解压到另一个空目录。生产使用选 `python app.py --open`，默认个人库为空。两种模式的存储和端口彼此独立。端口被占用时可用 `python app.py --port 0 --open` 自动选取空闲端口。只有在服务已成功启动后才打开网页。

## 接入数据

1. 打开“数据来源”。没有原件的小型 JSON 可在页面直接导入。带附件的清单使用命令行。参阅[字段和保护规则](format.md)。
2. 根据需要使用[本地导出、邮件或公众号采集器](../collectors/README.md)和[教学网适配器](../portal/README.md)。这些命令只生成清单。
3. 需要跨来源合并时，在共同父目录下生成新的汇总文件。例如已有 `runtime/mail.json` 和 `runtime/portal/teaching.json` 时运行如下命令。

```sh
python -m pipeline combine runtime/day01.json runtime/mail.json runtime/portal/teaching.json
python -m pipeline prepare runtime/day01.json
```

4. 按[复审流程](../pipeline/README.md)填写整理结果、运行 audit、交给另一人或独立代理核实、运行 release。仅在上一步成功、资料被核实后，运行以下两步。

```sh
python app.py --import runtime/day01.approved.json --dry-run
python app.py --import runtime/day01.approved.json --check
```

看板约每 30 秒检查一次版本，在打开详情或编辑时暂缓刷新。直接导入原始清单会让每条原始消息成为一个事项，适合已手工筛选的清单。

## 为文档增加可检索的阅读副本

在 prepare **之前**，可选地把 DOCX、PPTX 和 PDF 原件中的文字存为相邻的 UTF-8 文本附件。涉及 PDF 时先在虚拟环境里安装 pypdf。未选择此流程时无需安装该包。

```sh
python -m venv .venv
```

Windows PowerShell 使用 `.\.venv\Scripts\Activate.ps1`，macOS / Linux 使用 `source .venv/bin/activate`。若无法激活，可直接用虚拟环境的 Python 可执行文件替换后续命令中的 python。

```sh
python -m pip install pypdf
python -m pipeline extract runtime/day01.json
python -m pipeline prepare runtime/day01.with-text.json
```

之后各步均使用 `day01.with-text.json` 这一批。只处理可信文件。多页 PDF 提取有页数与字数上限，扫描件、图表、复杂公式及 Office 版式需要人工核实。副本有可能被截断，原件仍会保留。提取失败先排查具体文档，不要误用上次输出。

## 可选的外部消息后台接收

先按[通用外部消息接口](../collectors/EXTERNAL.md)配置本机投递目录和获授权的来源。使用 `python -m collectors.external --watch` 持续接收，或由系统调度器定期运行 `python -m collectors.external`。看板无需保持开启。在个人看板的“数据来源”页点刷新查看队列。程序不会自行安装服务。

准备待整理的增量使用 `python -m tools.prepare --external`。这一步也会检查一次新消息，可以直接用于每日任务。完整原件和核对报告均保存在 runtime。上游停止投递后，本程序无法代替它生成新消息。

## 可选的定时准备

项目不注册系统任务，不自行登录或自动发布。可以先运行一次离线示例，观察输出目录。

```sh
python -m tools.prepare --chat examples/chat.jsonl --batch practice
```

该命令只在 `runtime/` 下新建分批文件和复审目录。准备实际定时任务时，可以使用以下入口。按需选择来源，每项都须单独验证过。示例中的相对文件须由你提前放好，程序无法验证手动导出的消息是不是最新。

```sh
python -m tools.prepare --chat runtime/chat.jsonl --posts runtime/article.html
python -m tools.prepare --mail --days 2 --teaching
```

- 如需接入增量微信来源，先阅读[同步配置](../collectors/SYNC.md)并验证授权和覆盖情况。用 `python -m tools.prepare --sync` 准备本地导出。另加 `--desktop`、`--online`、`--history` 或 `--local` 时须符合各自开关。桌面任务还需在指定的已登录交互会话中执行。检测到缺口会停止，保留采集清单供人工复核。请勿把 `--sync` 与 `--chat` 或 `--posts` 混用。
- 上面两行是两种选法。同一天多个来源可写在同一条命令中。默认每天仅允许创建一个同名批次，重试或分开执行时使用新的 `--batch`。在线教学网需要此前手动登录的专用浏览器配置，邮件需要采集说明中的环境变量。切勿将授权码写入命令行、仓库或计划任务参数。
- Windows 可在任务计划程序中设置每日触发。程序填 Python 可执行文件的绝对路径，参数填 `-B -X utf8 -m tools.prepare` 及所选来源，起始目录填项目根目录。使用拥有该目录的用户，设置为不并行启动新实例。macOS 和 Linux 使用系统调度器时同样要设置工作目录及解释器。没有安全凭据供应方式时请手动运行。
- 正常完成后核对各来源数量、当次退出码、缺件提示和教学网覆盖。以 `runtime/day-YYYY-MM-DD.json` 为输入，直接进入整理和复审，无需再 prepare。`--chat` 与 `--posts` 快捷入口不传图片目录、不做 OCR。`--sync` 支持配置图片识别。文档抽取需单独运行。失败会停止，不导入旧清单。意外断电后若残留 `runtime/.preparing`，先确认没有正在运行的采集任务，备份后再处理空锁目录。

## 备份与恢复

停止服务、扫描器和导入进程后，将 `runtime/personal/` 整个目录备份到加密或有访问控制的位置，须包含数据库和 attachments。恢复到同版本干净副本，保留旧库备份，运行 `python app.py --check` 检查数据库和原件摘要。复审历史和采集原件在 personal 目录之外，有需要时另行加密备份。不要分享整个 runtime 目录。

## 常见问题

- 页面一片空白时，先确认终端服务仍运行，使用它输出的 127.0.0.1 地址。双击 HTML 文件不会启动后端。
- 只有“全部事项”里有记录时，核实日期。首页仅显示今天起一周内的待处理项，过期事项仍可在列表里核对或归档。
- 同时编辑出现版本提示时，刷新后重新操作。日期冲突的合并请求会留给人工确认。
- PDF 没有内嵌显示时，使用新标签页打开或下载。没有预览的文件应先确认来源安全。
- 只支持本机单用户环境。手机布局可以在浏览器窄窗口预览，不代表默认支持手机跨设备访问。

## 开发验证

```sh
python -B -X utf8 -m unittest discover -v
node --test portal/test.mjs
npm install --no-save --no-package-lock playwright
npx playwright install chromium
node tests/ui.cjs
```

前两行使用本地合成样例。未安装 pypdf 时会跳过 PDF 文字提取用例。后续三行用于独立浏览器回归，安装需要网络。测试启动临时目录中的副本和随机端口，不需要任何账号。可通过环境变量 `CHROME_BIN` 与 `PYTHON` 指定本机浏览器和解释器。命令行加 `--screenshots` 会重写 docs 中三张演示截图，发布前需要重新目视检查并更新白名单摘要。
