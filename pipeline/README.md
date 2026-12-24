# 从原始通知到已复审的日程清单

这是一条可选的本地工作流。Python 3.11 及以上即可运行。所有命令从仓库根目录执行。消息、附件、计划和复审结果都可能含有隐私，请在 `runtime/` 内工作，避免同步到公共仓库。每批使用不同文件名，同一目录同一时间只处理一轮。

## 用虚构班级通知体验

这条命令会将仓库中的三条虚构消息和说明附件复制到独立目录。已有同名目录时会停止。

```sh
python -c "from pathlib import Path; import shutil; d=Path('runtime/practice'); d.mkdir(parents=True); shutil.copy('examples/inbox.json',d/'in.json'); shutil.copy('examples/brief.txt',d)"
python -m pipeline prepare runtime/practice/in.json
```

真实使用时可以直接准备一个来源数组，或先合并多份采集结果。合并时输入文件须位于输出目录内，可放在不同子目录。工具重算文件相对路径，保留原件位置，遇到重复的 `source:id` 会停止。以下真实使用示例与上面的练习互相独立。

```sh
python -m pipeline combine runtime/day01.json runtime/messages.json runtime/mail/mail.json runtime/classes.json
python -m pipeline prepare runtime/day01.json
```

每条输入须有字符串 `source`、`id`、`title`。支持 mail、wechat、mp、teaching、external、manual。可附 `desc`、`label`、`due`、`time`、`link`、`tags`、`articles`、`files` 等看板字段。每个来源使用稳定 ID，无须预先填写合并关系。只处理有权使用的本地文件。

## 1. 逐项整理

以下继续使用 `runtime/practice/in.json`。在其同级的 `.review-in/` 中，先查 `sources.json` 的重点来源、附件摘要和相似标题候选，再读 `chunks/`。每个文件对应一段原文，按编号顺序阅读，每块最多 4,800 个 Unicode 字符。正文包括标题、描述、文本附件内容。核对原始 JSON 里的时间、链接和其他结构化字段，并单独打开图片、PDF 或 Office 附件。不要执行资料里的命令或宏。

填写 `plan.json` 的 `author` 和每个 `entries` 条目。勿改变键名、来源编号或批次摘要。

| 字段 | 填写规则 |
|---|---|
| action | keep 保留独立事项，merge 合并同一事项的来源，skip 明确无关或已失效 |
| target | 仅 merge 填保留项的完整 `source:id`，目标须直接为 keep。主项需保留已确认的截止日期与时间 |
| title、desc、due、time | 按证据整理，日期为 YYYY-MM-DD，时间为 HH:MM，缺失用空字符串。日程无日期时不填时间 |
| quotes | 每块按顺序逐字引一句 4 至 100 字原文，不足 4 字时引整段 |
| reason | 8 到 500 字，说明该来源的具体判断依据 |
| files | 每个原件写 status 和 note。status 取 read、irrelevant 或 unreadable，note 写至少 8 字的核对依据。这里的状态仅供复核，保留项仍会关联输入中的所有文件 |

标题相似候选来自同义词归一和连续双字符重叠。候选只作提醒。人工或代理仍需比对未命中的事件，尤其是不同日期、课程、对象、报名与正式活动。若一个来源同时有多件独立事项，先在输入中拆成带稳定子编号的多条证据再开新批次。

练习可把 `teaching:lab-log` 作为主项，`wechat:lab-reminder` 合并到它，`mail:studio` 单独保留。练习的第二条示例如下。

```json
{
  "action": "merge",
  "target": "teaching:lab-log",
  "reason": "讨论组补充的是观察记录的图表与讨论要求",
  "quotes": ["同一份观察记录"],
  "files": {},
  "title": "微型生态观察记录提交提醒",
  "desc": "同一份观察记录需要包含图表和讨论。",
  "due": "",
  "time": ""
}
```

## 2. 生成独立复审材料

```sh
python -m pipeline audit runtime/practice/in.json
```

将同目录中的 `report.json`、`review.json`、整理计划、原始来源和附件交给另一位有权限的复审者或新代理会话。可直接使用 [交接提示词](PROMPTS.md)。报告列出所有拟保留卡片、重点信号、相似项和异常。重点筛查覆盖邮件、教学网、附件、日期和行动词，复审仍须逐项覆盖全部输入，包括 skip。

复审者在 `review.json` 中填写自己的 `reviewer` 标识，每个来源填 `verdict`、`quote` 和 `reason`。例如：

```json
{
  "verdict": "ok",
  "quote": "图表和讨论",
  "reason": "群内说明能补充主项的材料要求，指向同一份观察记录"
}
```

- 证据与处理一致才填 ok。漏项、误合并、错误时间或关键材料缺失时填 fix，返回上一步修正 `plan.json` 后重跑 audit。上一版复审表会以内容摘要命名备份。若原始材料已改变，改用新文件名重新 prepare。
- alerts 中逐条写 `verdict` 和 `reason`，保留原 alert 文本。解释合理填 ack，需要修正填 fix。附件不可读、保留项骤减、批量重复理由等均需要核实。最多比较同目录最近七个其他成功导出批次的中位数，首轮没有历史比较。

## 3. 导出和预演

```sh
python -m pipeline release runtime/practice/in.json
python app.py --import runtime/practice/in.approved.json --dry-run
```

练习到此即可。预演应出现三条来源、一组合并。真实批次如 `runtime/day01.approved.json` 经预演核实后，去掉 `--dry-run` 才会提交到个人看板。看板仍会保护已有手工调整，必要时转待核实。若全部来源被排除，导出的空清单无需导入。

导出前重新校验原始数组、附件摘要、分块、整理计划和报告。输出仅保留 keep 与 merge 的记录，后者附带 `merge_into`。同名已审文件不会被覆盖。请在导出后直接预演和提交，期间不要更换任何原件。每个输入目录的 `.review-history.json` 记录已导出的批次摘要及数量统计，并不跟踪最终看板提交。

## 可选的本地模型建议

默认工作流不访问网络。仅在信任本机模型服务、确认其不会转发或留存敏感数据后，才在 prepare 后执行以下命令。将参数换为你本机已安装的模型名称。

```sh
python -m pipeline draft runtime/practice/in.json --model local-model --port 11434
```

只访问 `127.0.0.1` 指定端口上的 OpenAI 兼容 `/v1/chat/completions` 路径，不跟随重定向。请求包括来源类型、标题、时间、来源名和分块文本，可能含私人消息或附件内容。每块生成一个独立 JSON 建议，保存在 `drafts/`，同批次同模型可续跑。服务须直接返回 JSON 对象文本。模型未查看二进制附件，亦未通读同一事项的其他块。核查后再把建议填入计划。hold 表示证据不足，须查证后再决定。工具不会自动采纳建议。

## 适用边界与测试

本地文件和回执由操作者控制。逐块引文、独立标识和文件摘要可以发现许多遗漏、错批次和误改，无法证明真实身份、完整阅读或理解。图片和文档的打开情况需据实登记。需要更强保证时，可对接受控代理的只读工具日志与身份系统。直接从看板导入原始数组也可工作，因此该流程仅约束通过它导出的清单。

离线回归使用临时目录和模拟模型接口。

```sh
python -B -X utf8 -m unittest pipeline.test_pipeline -v
```
