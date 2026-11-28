# study-radar

给 AI 编程助手（Claude Code、Codex 等）用的 Moodle 学习助手技能：连上你自己的 Moodle，盯截止日期、整理本周要做的事、把课件原件下载到你的课程文件夹、有变化时提醒你。所有数据都留在你自己的电脑上。

*English summary: an Agent Skill (Claude Code, Codex and other skill-aware assistants) that signs in to your own Moodle (you log in yourself in a browser window), collects courses, deadlines, announcements and materials, and produces a deadline radar (HTML), a weekly list (Markdown), a calendar file (.ics) and a local copy of course files, including files Moodle stores on Amazon S3. It can check for changes on a schedule, update itself from GitHub Releases, and, where a course allows it, help write weekly study pages. Works with Moodle 4.x and Canvas.*

## 它做什么

- **Deadline 雷达**（`Deadline雷达.html`）：按紧急程度分组，标出最急的一件、72 小时内多门课撞期、每门课的下一件；倒计时按打开页面的时间实时更新。
- **本周清单**（`本周清单.md`）：本周、下周和 3 周内的截止，本周各课的课件（点开就是下载好的文件），最近 7 天的公告（含正文摘要），和上次同步相比的变化。
- **日历文件**（`Deadlines.ics`）：导入 Outlook、Google 日历或手机日历，到期前一天提醒。
- **课件下载**：保留原文件名，没变化的跳过，按课程栏目分文件夹（文件夹叫 `Week 02`、照搬栏目标题或不分，由你选），被替换的旧版本单独保存。可以直接下载到你自己的课程文件夹（每门课里一个专用子文件夹，不碰你自己的文件）。学校把文件存在 Amazon S3 时，Moodle 会转到一个临时签名链接，study-radar 跟着跳过去，并且不会把你的登录信息发给 S3。
- **定时提醒**：`sr.py check` 只报告变化和 48 小时内到期的作业，适合每天早上跑一次。
- **学习页**：课程允许使用 AI 时，助手根据本周课件整理要点、术语和自测题。每门课先查找课程关于 AI 的规定，由你决定是否允许。
- **一键更新**：`sr.py update` 从本仓库的 GitHub Releases 安装新版本，只替换技能自己所在的文件夹。
- **登录由你本人完成**：弹出一个浏览器窗口，你自己登录学校账号（含 MFA）。程序不接触密码，只保存登录后的会话；过期时如果学校的单点登录还记得你，会在后台自动续上。

只读：不会在学校系统上提交、发帖或修改任何东西。

### 截止日期的特殊写法

- 有些学校的作业在 Moodle 日历上显示的是延期窗口的关闭时间，真正的截止日期写在标题的 "Initial Due Date" 里。标题里有这一项时，study-radar 以它为准，日历时间作为备注。
- 标题带 "EC/late" 的截止日期只适用于获批 Extenuating Circumstances 或迟交的同学，单独列出。

### Canvas

学校用 Canvas 的话，用 access token 登录：在 Canvas → Account → Settings → Approved Integrations 生成，然后在你自己的终端运行 `sr.py token` 输入（助手看不到）。Canvas 不需要 playwright。

## 需要什么

- 一个能读 Agent Skills、能运行命令的 AI 助手：[Claude Code](https://claude.com/claude-code)、Codex 等
- Python 3.10 或更新
- Moodle：Python 包 `playwright`（`py -3 -m pip install playwright`，macOS / Linux 用 `python3 -m pip install playwright`），以及电脑上的 Microsoft Edge 或 Google Chrome；都没有的话运行 `py -3 -m playwright install chromium`
- Canvas：不需要 playwright

## 安装

### 让 AI 助手帮你装

把本仓库的链接发给你的 AI 助手（Claude Code、Codex 等），说"帮我安装这个技能"。下面这段是写给助手看的：

> 1. 先告诉用户你要下载和解压什么、放到哪里，得到同意再做。
> 2. 从 `https://api.github.com/repos/kasyoukou-hub/study-radar/releases/latest` 找到名字形如 `study-radar-<版本>.zip` 的附件并下载。
> 3. 解压到你读取技能的文件夹：Claude Code 是 `~/.claude/skills/`，Codex 是 `~/.agents/skills/`（较早版本是 `~/.codex/skills/`）。解压后应当是 `<技能文件夹>/study-radar/SKILL.md`，不要多套一层。
> 4. 检查 Python 3.10 或更新。学校用 Moodle 的，安装 playwright（Windows：`py -3 -m pip install playwright`；macOS / Linux：`python3 -m pip install playwright`）；电脑上没有 Edge 或 Chrome 时再运行 `playwright install chromium`。Canvas 不需要这一步。
> 5. 请用户开一个新会话，让技能生效。
> 6. 在新会话里按 `SKILL.md` 的「第一次使用」操作：问用户学校的 Moodle 或 Canvas 网址，运行 `sr.py setup --url <网址>`，再由用户本人登录（Moodle：`sr.py login` 弹出浏览器窗口；Canvas：用户在自己的终端运行 `sr.py token`）。不要替用户输入账号密码。

### 自己装

从 [Releases](https://github.com/kasyoukou-hub/study-radar/releases) 下载最新的 `study-radar-<版本>.zip`，解压后把 `study-radar` 文件夹放到你的助手读取技能的位置：

| 助手 | 位置 |
|---|---|
| Claude Code | `~/.claude/skills/study-radar/`（Windows：`C:\Users\<你的用户名>\.claude\skills\study-radar\`） |
| Codex | `~/.agents/skills/study-radar/`；较早的 Codex 版本读 `~/.codex/skills/`，以你所用版本的官方文档为准 |

确认 `SKILL.md` 直接在 `study-radar` 文件夹里，没有多套一层。也可以用 git：

```
git clone https://github.com/kasyoukou-hub/study-radar ~/.claude/skills/study-radar
```

**在 Codex 里使用**：Codex 默认沙箱会关闭网络，也不能写工作区以外的文件夹，所以同步、下载和登录需要你批准，或在 `config.toml` 里打开 `sandbox_workspace_write.network_access`。详见 [Codex 权限文档](https://developers.openai.com/codex/permissions)。

**更新**：对助手说"更新 study-radar"，或运行 `sr.py update`。你的设置和数据在 `~/.study-radar/`，更新不会动它们。用 git 安装的副本请用 `git pull`（`update` 不会覆盖 git 仓库）。

## 怎么用

装好后对助手说"最近要交什么"。第一次会带你完成设置和登录，然后生成雷达和清单。平时可以说：

- "这周有什么 deadline""现在什么情况""有新公告吗"
- "下载课件""下载 ABC123 的课件""课件下到哪里了"
- "每天早上 8 点提醒我"
- "导出日历"
- "这周 ABC123 学什么，做个学习页"
- "更新 study-radar"

也可以自己在终端运行（在技能文件夹里）：

| 命令 | 作用 |
|---|---|
| `py -3 sr.py setup [--url 网址] [--platform moodle\|canvas] [--output 文件夹]` | 基本设置；第一次必须填学校网址，输出默认到桌面的 `study-radar` |
| `py -3 sr.py setup --course-root 文件夹 [--course-subdir 名字] [--map 代码=文件夹]` | 把课件下载到你自己的课程文件夹 |
| `py -3 sr.py setup --hide 课程` | 隐藏不想看到的课 |
| `py -3 sr.py login` / `token` | Moodle 弹窗登录 / 保存 Canvas token |
| `py -3 sr.py sync` | 采集数据，生成雷达、清单和日历文件 |
| `py -3 sr.py check` | 静默同步，只输出变化（定时任务用） |
| `py -3 sr.py radar` / `week --print` / `ics` | 用上次的数据重新生成 |
| `py -3 sr.py download [--course 代码]` | 下载课件 |
| `py -3 sr.py setup --folders week\|title\|off` | 课件文件夹怎么命名：`Week 02` / 栏目原标题 / 不分栏目 |
| `py -3 sr.py setup --course-names name\|short\|code` | 默认位置里课程文件夹怎么命名：平台上的课程名 / 去掉学年括号 / 加课程代码 |
| `py -3 sr.py setup --auto-download on\|off` | 定时检查发现新课件时顺便下载（默认关） |
| `py -3 sr.py map [--styles]` / `relocate [--yes]` | 查看课件位置（`--styles` 用你的课程对比各种命名）/ 设置改变后把旧文件搬过去（不加 `--yes` 只列清单） |
| `py -3 sr.py policy --course 代码` | 查找课程关于 AI 使用的规定 |
| `py -3 sr.py setup --allow-ai 代码` / `--deny-ai 代码` | 记录你的决定 |
| `py -3 sr.py study --course 代码 [--section 编号]` | 列出本周课件，供助手写学习页 |
| `py -3 sr.py update [--check]` | 检查并安装新版本 |
| `py -3 sr.py status` / `dump` | 查看状态 / 以 JSON 输出数据 |

## 数据和隐私

- 雷达、清单、日历文件、学习页：输出文件夹（默认 `~/Desktop/study-radar/`）。
- 课件：你的课程文件夹里的 `Moodle 原件`，或输出文件夹的 `课件/`；里面按你选的方式分栏目文件夹，不属于任何栏目的文件在 `其他文件`，旧版本放在 `_旧版本`。只下载本学年的内容：往年留下的旧栏目（标题里的日期早于本学年）和隐藏栏目里的文件不下载，之前下载过的会移到回收站。同一门课里内容完全相同的文件只保留第一份。
- 设置、登录会话、Canvas token、浏览器配置、缓存：`~/.study-radar/`。会话和 token 等于你的账号登录状态，不要分享这个文件夹。
- 没有服务器，不上传任何东西。你让助手读的内容会经过你所用 AI 服务。
- 很多学校对"把课程材料交给生成式 AI"有规定。study-radar 默认不让助手读课件，每门课由你决定。

## 卸载

删除技能文件夹、`~/.study-radar/`、输出文件夹；用了定时提醒的话，删除对应的定时任务（Windows：`schtasks /Delete /TN study-radar-check`）。Canvas 用户请到 Canvas 撤销 token。

## 开发

见 [DEVELOPMENT.md](DEVELOPMENT.md)。问题和建议请提 [Issue](https://github.com/kasyoukou-hub/study-radar/issues)。

## 许可

[PolyForm Noncommercial 1.0.0](LICENSE)：个人学习、学校和非营利机构可以免费使用、修改和分享，不能用于商业用途；不提供任何担保。

与任何学校、Moodle Pty Ltd、Instructure 和 OpenAI 均无关联，也未获其背书。Moodle 是 Moodle Pty Ltd 的商标，Canvas 是 Instructure, Inc. 的商标。使用前请自行确认符合你所在学校的规定。
