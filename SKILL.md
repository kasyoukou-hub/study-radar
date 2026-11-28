---
name: study-radar
description: Moodle / Canvas 学习助手。连上学生自己的 Moodle 或 Canvas，采集课程、作业截止日期、公告和课件，生成 Deadline 雷达、本周清单和日历文件，下载课件原件（支持 S3 签名链接）到学生自己的课程文件夹，定时提醒变化，并在课程允许时根据本周课件写学习页。用户问「最近要交什么」「这周有什么 deadline」「现在什么情况」「有新公告吗」「下载课件」「同步 Moodle」「每天提醒我」「导出日历」「这周学什么 / 做学习页」「更新 study-radar」，或提到 Moodle、Canvas、deadline、作业截止、课件时使用。
---

# study-radar

一个在学生自己电脑上运行的 Moodle 学习助手。所有操作都通过本技能文件夹里的 `sr.py`：

```
py -3 "<本技能文件夹>/sr.py" <命令>
```

`<本技能文件夹>` 是这份 SKILL.md 所在的文件夹。macOS / Linux 用 `python3` 代替 `py -3`。下文的 `sr.py` 都指这条完整命令。

## 规则

- 登录只能由用户本人完成：Moodle 在弹出的浏览器窗口里登录；Canvas 的 token 由用户在自己的终端运行 `sr.py token` 输入。助手不索要、不输入、不保存密码、验证码或 token。
- 只读：不在学校系统上提交、发帖或修改任何东西。
- 截止日期以学校系统的作业页为准；和课程手册或老师说法不一致时，提醒用户以学校官方说明为准。
- 课件内容：只有当某门课已设为允许（`setup --allow-ai`）时，才打开课件读内容。是否允许由用户决定，见「学习页」。
- 移动文件前先列清单：`relocate` 不加 `--yes` 只列清单，用户确认后再加 `--yes`。
- 命令输出里的文件路径直接告诉用户，不要另写一份雷达或清单。

## 在不同助手里运行

- **Claude Code**：直接运行命令即可。
- **Codex**：默认沙箱会关闭网络，也不能写工作区以外的文件夹（`~/.study-radar`、桌面），所以 `sync`、`download`、`login` 等需要联网或写文件的命令会失败或要求批准。遇到这种情况，向用户说明原因，请用户批准这条命令，或在 Codex 设置里允许网络（`config.toml` 的 `sandbox_workspace_write.network_access`）。也可以设置环境变量 `STUDY_RADAR_HOME` 把数据目录放进工作区。
- 其他能读 Agent Skills、能运行命令的助手同理。

## 第一次使用

1. `sr.py status --offline`。显示"还没有设置"时：
   - 先问用户学校的学习平台网址，然后 `sr.py setup --url <网址>`；Canvas 再加 `--platform canvas`。
   - 问用户是否有自己的课程文件夹（每门课一个子文件夹）。有的话 `--course-root <总文件夹>`，课件会下载到各课程文件夹里的 `Moodle 原件` 子文件夹；没有就用默认的输出文件夹（桌面的 `study-radar`）。
2. 检查依赖：`py -3 -c "import playwright"`。失败就征得用户同意后运行 `py -3 -m pip install playwright`。有 Edge 或 Chrome 就够了；都没有时运行 `py -3 -m playwright install chromium`。Canvas 不需要 playwright。
3. 登录：
   - Moodle：`sr.py login`，告诉用户"请在弹出的窗口里自己登录学校账号，进入首页后窗口会自动关闭"，等命令结束（最多 10 分钟）。
   - Canvas：请用户在 Canvas → Account → Settings → Approved Integrations 生成 token，然后在**自己的终端**运行 `sr.py token` 粘贴。不要让用户把 token 发到对话里。
4. `sr.py sync`，把本周清单的要点用几句话告诉用户，给出文件路径。
5. 设了课程总文件夹的话，运行 `sr.py map` 把对应关系给用户看；对不上的课用 `setup --map 代码=文件夹` 修正。

## 日常

| 用户说 | 做什么 |
|---|---|
| 最近要交什么、这周 deadline、现在什么情况 | `sync`，按本周清单回答：先说最急的一件和剩余时间，再说本周、下周 |
| 有新公告吗、有什么变化 | `sync`，看本周清单里「最近 7 天的公告」（含正文摘要）和「和上次同步相比」 |
| 打开雷达 / 清单 | 已同步过就 `radar` 或 `week --print` |
| 下载课件、某门课的课件 | 第一次下载前，如果 `status` 显示文件夹命名「还没选」，先运行 `map --styles`，把用户自己课程的例子给用户看，让用户选 week、title 或 off，用 `setup --folders <样式>` 记下；不要替用户选。然后 `download`（或 `--course 代码`），用后台方式运行。返回码 6 表示有旧文件要搬到新位置：把 `relocate` 的清单给用户看，确认后 `relocate --yes`，再下载 |
| 改课件文件夹的命名 | `map --styles` 给用户看各样式的例子（栏目文件夹和课程文件夹都有），用户选好后 `setup --folders <样式>` 或 `setup --course-names name\|short\|code`，再按上一行处理 `relocate` |
| 课件下到哪里了 | `map` |
| 导出日历、加到 Outlook / 手机日历 | `ics`，把 `Deadlines.ics` 的路径给用户，说明截止有变化时要重新导入 |
| 每天提醒我、定时检查 | 见「定时提醒」 |
| 这周学什么、做学习页 | 见「学习页」 |
| 更新 study-radar | `update --check`，把新版说明告诉用户，用户同意后 `update` |
| 不想看到某门课 | `setup --hide "<代码或名字的一部分>,..."`，再 `sync` |
| 登录过期 | `sync` 会先在后台自动重登；不行时 `login`（Canvas：请用户重新运行 `sr.py token`） |

`sync` 每次都重新联网采集，约 10 秒。用户只是追问刚才的结果时，用 `week --print` 或 `dump`（JSON），不用再同步。

## 定时提醒

`sr.py check` 会静默同步，只输出变化（新截止、改期、新公告和摘要、新课件）和 48 小时内到期的作业；会话过期时不弹窗，返回码 3。用户打开了 `setup --auto-download on` 时，发现新课件会顺便下载，输出里写明下到哪个文件夹；这个选项默认关，只在用户要求时打开。结果也写进 `~/.study-radar/data/last_check.txt`。

1. 问用户希望几点检查、多久一次。
2. 助手自己有定时任务功能（例如 Claude Code 的计划任务）时，用它建一个任务：按时运行 `sr.py check`，把输出用一两句话告诉用户；返回码 3 时提醒用户运行 `sr.py login`。
3. 没有定时功能（例如 Codex）时，征得用户同意后建系统计划任务：
   - Windows：`schtasks /Create /SC DAILY /ST 08:00 /TN study-radar-check /TR "py -3 \"<本技能文件夹>\sr.py\" check"`
   - macOS / Linux：在 `crontab -e` 里加 `0 8 * * * python3 "<本技能文件夹>/sr.py" check`
   这种方式没有聊天界面，结果在 `last_check.txt` 和更新后的本周清单里。

## 学习页

学习页根据本周课件整理要点、术语和自测题。很多学校规定课程材料能不能交给生成式 AI，所以每门课第一次使用前都要先确认：

1. `sr.py policy --course <代码>`：在用户的课程文件夹说明文件（`CLAUDE.md`、`AGENTS.md`、`README`）和已下载的课件（docx、pptx）里找关于 AI 的条款，并列出可能写有规定、但工具读不了的 PDF。
2. 打开列出的 PDF 看相关部分。把找到的条款原文摘给用户，说明出处；找不到就直说找不到，不要替用户下结论。
3. 用户决定后记下来：`sr.py setup --allow-ai <代码> --ai-note "依据"`，或 `--deny-ai <代码>`。
4. 允许后：`sr.py study --course <代码>` 列出本周栏目和课件的本地路径（还没下载就先 `download --course <代码>`）。读这些文件，按 `references/study-page.md` 的结构写学习页，保存到命令给出的路径。
5. 不允许的课只能用标题、截止日期和公告这些信息，不打开课件。

## 读懂结果

- **截止日期**：有些学校的作业在 Moodle 日历上显示的是延期窗口的关闭时间，真正的截止日期写在标题的 "Initial Due Date" 里。标题里有这一项时，study-radar 以它为准，日历时间作为备注。
- **EC / late**：标题带 "EC/late" 的截止日期只适用于获批 Extenuating Circumstances 或迟交的同学，单独列出，不算进待交数量，默认不导出到日历（`ics --include-ec` 可导出）。
- **Moodle 显示已无待办**：多半已提交；Turnitin 作业请以提交回执为准。
- **本周栏目**：先看栏目标题里的日期，再用其他课的日期推算"第 N 周"，最后才用平台的当前栏目标记。判断不了时 `study --section <编号>` 指定。
- **采集时的提示**：某门课的数据没读到时会列出来，如实告诉用户。

## 返回码

0 成功；1 有课件下载失败；2 还没设置或还没同步；3 需要用户登录；4 平台不支持；5 这门课还没允许 AI 读课件；6 有旧文件要先搬家（`relocate`）。

## 文件在哪里

- 雷达、清单、日历文件、学习页：输出文件夹（默认桌面的 `study-radar`）。
- 课件：设了课程总文件夹时，在各课程文件夹里的 `Moodle 原件`（名字可用 `--course-subdir` 改）；否则在输出文件夹的 `课件/<课程名>/`。里面按课程栏目分文件夹，命名由用户选（`setup --folders`）：`week` 是 `Week 02` 这样的周次，标题里没有周次的栏目保留简短标题；`title` 照搬学校写的栏目标题；`off` 不分栏目文件夹。只下载本学年的内容：栏目标题里有早于本学年开始的完整日期（往年复制课程时留下的旧栏目），以及学生看不到的隐藏栏目里的文件，都不下载；之前下载过的这类文件，`download` 会移到回收站并列出来。同一门课里内容完全相同的文件只保留第一份（多出来的移到回收站），清单里会说明。不属于任何栏目的文件放在 `其他文件`。同一门课两个栏目命名重复时，后一个用它的完整原标题。改了命名先 `relocate`。保留原文件名；不同课件同名时，后一个加 `[编号]`；课件被老师换成新版本、文件名也变了时，旧文件移到 `_旧版本`，不删除。
- 设置、登录会话、浏览器配置、缓存：`~/.study-radar/`（私人数据，不要分享）。
- `update` 只替换本技能所在的文件夹，旧版本备份在 `~/.study-radar/backup/`。
