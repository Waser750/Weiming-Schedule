# 通用外部消息接口 v1

用于接收已获授权的本地明文消息。外部程序将新消息和附件投递到约定目录，未名日程按页增量读取。发送方可以用任意语言，也可直接调用下方 Python 函数。没有监听端口，不执行外部脚本，不读取其他软件的私有存储。**只有上游持续提供更新时，后台接收才会有新消息。**

默认关闭。需要 Python 3.11+，基础流程只用标准库。接收、准备复审、发布到看板是三个独立步骤。接收程序不会自行创建日程、注册系统任务或调用模型。

## 在干净副本上试一次

以下命令从项目根目录执行。第一条只在配置文件不存在时创建它。已有配置请先备份，再在本地加入测试来源。只用虚构资料练习。

```sh
python -c "from pathlib import Path; import json; d=Path('runtime'); d.mkdir(exist_ok=True); (d/'external-settings.json').open('x',encoding='utf8').write(json.dumps(dict(enabled=True,sources=['studio'])))"
python -c "from collectors.inbox import inbox,publish; p=inbox('studio')/'assets'; p.mkdir(parents=True,exist_ok=True); (p/'brief.txt').open('x',encoding='utf8').write('Meet in room A'); publish('studio',1,[dict(id='notice-1',text='Workshop',files=['brief.txt'])])"
python -m collectors.external
python -m collectors.external
python -m tools.prepare --external --batch practice01
python -m collectors.external --status
```

第一次接收变化 1 条。第二次变化 0 条，仍有 1 条待分块。准备成功后待分块变为 0。检查 `runtime/day-practice01.json`、相邻的 `.review-day-practice01/plan.json` 和 `runtime/external/media/` 下的原件。此时看板没有新增卡片。接下来按[整理与复审](../pipeline/README.md)处理这份清单。

## 持续接收与定时整理

在独立终端运行以下命令。可以在看板关闭时运行。

```sh
python -B -X utf8 -m collectors.external --watch
```

- 启动即检查，默认每 60 秒再检查。终端中按 Ctrl+C 停止，或把本地配置的 enabled 改回 false，程序会在下轮检查前退出。已有同步可能运行至结束。
- 想要无窗口运行，可用 Windows 任务计划程序在登录时启动虚拟环境中的 pythonw.exe，参数为 `-B -X utf8 -m collectors.external --watch`，起始目录为项目根目录，禁止并行重复启动。也可按固定间隔调用 python.exe 执行单次接收，省略 `--watch`。使用普通用户和本机私有目录。无窗口方式先在终端验证，核对报告时间是否持续更新。其他系统可用自己的用户级调度器。
- 每日整理使用 `python -m tools.prepare --external`，默认批次名为当天日期。如已完成该批次，使用新的 `--batch`。可与邮件、教学网等来源合用。准备命令会先接收一次，故每日一次也可以不启动常驻进程。
- 个人看板的“数据来源”页面点“刷新”，显示上次检查时间、来源数、待分块、待补和待核对数量。页面没有后台进程控制权。演示库不会读取外部同步状态。

## 接收端配置

本地文件为 `runtime/external-settings.json`，完整模板见 [external.example.json](../examples/external.example.json)。不要编辑仓库里的模板。

| 字段 | 含义 |
| --- | --- |
| enabled | 仅 JSON 布尔值 true 才开启 |
| sources | 1 至 32 个不重复的来源代号。例如 `["studio","club"]`。以小写英文字母开头，后续可用小写字母、数字、下划线或短横线，最多 40 位。避开系统保留名。每个来源一个独立编号空间 |
| interval | 轮询间隔，5 至 86400 秒，默认 60 |
| batch_size | 每次最多准备的记录数，1 至 2000，默认 500。清单另有大小限制。积压时按提示使用新批次继续 |
| ocr、qr | 默认关闭。按[采集器依赖说明](README.md)安装可选库。识别图片中的文字和码值，不访问识别出的地址。动图只识别第一帧 |
| documents | 默认关闭。为 DOCX、PPTX 和 PDF 生成可分块复核的文字副本。PDF 需要 pypdf。版式、公式、扫描图、表格和旧 Office 文件需核对原件 |

变更识别开关仅影响后续处理。如需重读已完成的记录，使用原始消息编号投递新页。移除来源后，该来源不再参与后续接收和分块，重新加入会续接原进度。不要将同一代号分配给不同用户或数据集。

## 发送端协议

每个来源由一个发送方维护页号。以 studio 为例，投递目录为 `runtime/external-inbox/studio/`。先写好该来源的 `assets/` 下的原件，然后在同一目录内以临时文件写好一整页，关闭文件后原子改名为 **12 位补零页号加 .json**。从 `000000000001.json` 开始连续递增，禁止覆盖已接收页。不要把真实数据存入 examples。请使用受信任的本地文件系统。

```json
{
  "version": 1,
  "sequence": 2,
  "messages": [
    {
      "id": "notice-1",
      "conversation": "模拟画室",
      "sender": "活动组",
      "timestamp": "2032-04-10 10:00",
      "kind": "公告",
      "title": "工作坊报名延期",
      "text": "报名截止日期改为 4 月 16 日，详见附件。",
      "due": "2032-04-16",
      "time": "17:30",
      "files": ["brief.txt"]
    }
  ]
}
```

等价的 Python 投递入口如下。示例假定第 1 页已被投递且 brief.txt 已存在。运行时从未名日程根目录导入模块，也可用 home 参数传入接收方 runtime 目录的绝对 Path。发送函数只负责写入文件，不会启用接收。

```python
from collectors.inbox import publish

publish("studio", 2, [
    {"id": "notice-1", "title": "工作坊报名延期", "text": "详见附件",
     "due": "2032-04-16", "time": "17:30", "files": ["brief.txt"]}
])
```

- 每页 UTF-8 JSON，最多 4 MiB、1 至 500 条消息。版本和序号必须为整数。禁止重复键、同页重复 id、未定义字段。发送函数接受字节相同的页面重试，异内容同页号会报错。
- id 为该来源内稳定的非空字符串。若编号只在某个会话内唯一，发送方需把会话编号纳入 id。消息至少提供 text、title 或 files 之一。用相同 id 和新页号更新，发送**完整的当前版本**。多次修订以最新版本为准。若需保留为独立事件，请使用不同 id。
- conversation 作为显示名。sender、timestamp、kind 作为正文证据，发送时间不会自动用作截止日期。text 最长 50 万字符，长文另存全文。可选 link、due、time、tags、priority 遵循[清单格式](../docs/format.md)。链接只允许无凭据的 HTTPS，合法推文链接会在事项中显示。不会根据消息访问远端地址。
- files 最多 32 个，路径相对该来源的 assets 目录，使用正斜杠。支持 PDF、常用图片、Office 和 UTF-8 TXT，单件最大 48 MiB。拒绝远程地址、绝对路径、上级目录及文件链接。可改用对象 `{"path":"notice.pdf","sha256":"此处填原件的64位小写十六进制摘要"}`。建议始终提供摘要，并为每版附件使用独立路径。未提供摘要时只能验证文件格式和实际接收的内容。更新已收附件须另发新页，单独改动旧文件不会触发重读。
- 已导入的手动修改和历史附件沿用看板保护规则。撤销通知请发更正消息，不会因删除输入页而删除日程。

## 进度与恢复

`python -m collectors.external --status` 只查看最近状态。详细文件为 `runtime/external/status.json`。每个来源记录已持久化的连续页号 cursor、接收数 received、变化数 changed、待分块 ready、待补 pending、需人工核对 warnings、积压 more 和至多 20 个问题位置。状态代表最近检查，不能证明发送方已提交全部消息。

| 情况 | 恢复办法 |
| --- | --- |
| 中间缺页或页格式错误 | 该来源停在上一页，其他来源继续接收。补齐缺页，或修正尚未接收的错误页。若上游停发且没有更晚的页，接收端无法推断遗漏 |
| 附件晚到或摘要不符 | 对应消息留在待补队列，下一轮自动重试。补齐原件或用新页更正路径和摘要 |
| 报告提示文字提取不完整 | 检查原件和可选依赖。修复后以新页重投，或确认可以人工核对 |
| 有缺口、识别警告或积压 | 默认停止本次分块。核对报告后可以显式使用 `python -m tools.prepare --external --allow-incomplete-external --batch checked01`，只准备已接收且原件齐全的消息，保留待补项 |
| 分块失败或意外中断 | 未成功生成计划的记录仍可重试，先核对残留的同名批次，再使用新批次名。若进程异常退出并留下 .preparing 锁，先确认没有准备任务在运行。已分块的记录在原有 day 清单继续处理 |
| 断电或重启 | 重新启动接收命令，从队列记录继续。单次接收或状态查询返回 0 表示未检测到缺口，2 表示不完整或配置出错，结合报告时间和终端错误判断 |

运行中不要编辑 `runtime/external/queue.sqlite3`。队列、原件缓存、历史页、阅读副本、报告和复审文件均含敏感材料。停用不会清除这些文件。备份前停止发送、接收和准备任务，妥善保护整个 runtime，严禁公开。详情见[隐私说明](../docs/privacy.md)。
