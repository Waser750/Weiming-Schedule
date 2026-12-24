# 北大教学网适配器

此模块可单独把教学网扫描包转换成未名日程的本地 JSON 清单。在线扫描是可选功能，需要你有权查看的教学网账号。以下命令均在仓库根目录运行，建议使用 Node.js 22 或更新版本。

## 离线体验

无需安装 npm 依赖。示例中两条记录均为虚构，附件只演示索引。

```sh
node --test portal/test.mjs
node portal/index.mjs convert portal/example.json
python app.py --import runtime/portal/teaching.json --dry-run
```

预演会验证数据格式。想体验实际导入，可再运行以下两条命令。个人库会增加两个演示事项，演示模式的数据库不受影响。

```sh
python app.py --import runtime/portal/teaching.json
python app.py --open
```

自有扫描包可参考 [example.json](example.json)。顶层为 `status` 和 `items`，每条记录需包含全包唯一且跨轮稳定的 `key`、`kind` 和 `title`。课程名、正文、来源链接、提交状态分别使用 `course`、`body`、`link`、`submission`。绝对截止日期可用 `due` 与 `due_time`，或在 `due_raw` 写入教学网原文。没有明确日期时请留空。离线转换只读输入 JSON，不跟随里面的附件路径。

## 登录并扫描

仅在线扫描需要 Playwright 和独立 Chromium。安装命令会下载依赖和浏览器，请在你自己的工作副本中运行。

```sh
npm install --no-save --no-package-lock playwright
npx playwright install chromium
node portal/index.mjs scan
```

首次运行会打开独立浏览器。请在五分钟内手动登录，按学校要求完成验证，停留在列出课程的教学网主页。程序不接管日常浏览器，不索取密码。看到课程列表后开始扫描，结束后关闭独立浏览器。登录态仅供该工作副本使用，请勿共用目录或同时开启两次扫描。

- `--headless` 复用该独立浏览器已有登录态，不开窗口。登录过期时去掉此参数重新登录。
- `--files` 仅在线扫描可用。尝试下载同源公告、未提交作业和重点资料的附件，按内容摘要命名。单件上限 48 MiB，每轮最多尝试 60 次，成功读取的文件内容累计按 256 MiB 限制。支持 PDF、常见图片、Office 和 UTF-8 文本。视频、压缩包、登录重定向及不支持的格式只留索引或提示。附件内容不自动执行，请自行核实文件来源。
- `--all` 扫描主页列出的全部课程，并在导出时保留普通资料、讨论目录、考核项目及工具入口等记录。缺省优先识别当前学期栏目，无法识别则扫描主页全部可见课程并记入提示。默认导出作业、公告、任务、测验入口和命中关键词的资料。已提交的作业保留 `submitted` 标记。
- `--allow-partial` 显式允许导出有缺口的 `partial` 扫描包。建议先检查 `bundle.json`，再决定是否离线转换。离线转换不附带原件。需要原件时请使用在线扫描并加 `--files`。

例如，已有有效登录态时可以运行以下命令。**每步都要确认退出码为 0**，再使用当前结果。失败时上一次的清单可能仍然存在。

```sh
node portal/index.mjs scan --headless --files
python app.py --import runtime/portal/teaching.json --dry-run
python app.py --import runtime/portal/teaching.json
```

## 如何核查覆盖

运行结果位于仓库的 `runtime/portal/`。仅将 `teaching.json` 导入看板。每次成功转换都会替换它，需保留旧结果时先自行备份。

| 文件 | 用途 |
| --- | --- |
| `bundle.json` | 在线扫描的课程范围、原始条目、目录、附档索引、警告及错误 |
| `coverage`（包内字段） | 逐课菜单、已走访目录、页数、各类条目数量和缺口 |
| `previous*.json` | 上次完整扫描的对照数据，供新旧记录比较 |
| `files/` | 在线扫描取得的附件，导入前请保留与清单的相对位置 |
| `profile/` | 独立 Chromium 用户目录，包含敏感登录态 |

扫描只读取课程列表、公告、嵌套目录、作业说明、考核项目名称和日期、讨论目录和任务，不执行签到、考试或表单提交。网站仍可能产生访问记录。每课最多 40 个目录、10 层目录深度、每目录 10 页和 1000 个列表项，达到限制会记录缺口。检查课程数和每门课的 `gaps`、`warnings`，并与网页实际可见课程对照。栏目缺失、站点改版、动态内容或资料只出现在图片中都可能造成遗漏。考核项目名不能直接证明存在新任务。仅出现提交表单也不能证明必须交作业。

清单使用稳定来源标识更新旧事项，扫描中消失的内容不会自动删除。仅保留符合规则的教学网链接。日期无法可靠解析时请回到原站核对，不要凭日程推断。测试使用合成页面返回值和模拟响应，未在你的真实账号上验证。

**切勿公开 `runtime/` 中任何内容**。运行目录可能包括课程材料、提交状态、浏览器缓存和个人账号信息。退出使用时请在学校网站注销该会话，并妥善管理本地资料。
