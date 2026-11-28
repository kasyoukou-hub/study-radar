"""Command line entry: py -3 sr.py <command>  (python3 on macOS/Linux)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import APP_NAME, __version__
from .browser_login import LoginError
from .config import Config, config_path, data_dir, load_config, normalise_base_url, save_config, state_dir
from .http import SessionExpired
from .platforms import get_platform
from .store import diff, load_snapshot, save_snapshot
from .timefmt import fmt_dt, fmt_left


EXIT_OK, EXIT_FAILED, EXIT_NOT_READY, EXIT_LOGIN, EXIT_UNSUPPORTED, EXIT_AI, EXIT_MOVE = 0, 1, 2, 3, 4, 5, 6


class NotReady(Exception):
    pass


def _cfg() -> Config:
    cfg = load_config()
    if not cfg or not cfg.base_url:
        raise NotReady("还没有设置。先运行：sr.py setup --url <学校 Moodle/Canvas 网址>")
    return cfg


def _need_snapshot():
    from .current import keep_current

    snap = load_snapshot()
    if not snap:
        raise NotReady("还没有数据，先运行 sr.py sync。")
    return keep_current(snap)  # also tidies snapshots saved by older versions


def _find_course(snap, query: str):
    from .study import find_course

    c = find_course(snap, query)
    if not c:
        names = "\n".join(f"  {x.short}  {x.name}" for x in snap.courses)
        raise NotReady(f"找不到唯一匹配「{query}」的课程。现有课程：\n{names}")
    return c


# ---------- setup ----------


def _print_cfg(cfg: Config) -> None:
    print(f"  平台：{cfg.platform}")
    print(f"  网址：{cfg.base_url}")
    print(f"  输出文件夹：{cfg.output}")
    print(f"  课程总文件夹：{cfg.course_root or '（未设置，课件放在输出文件夹的「课件」里）'}")
    if cfg.course_root or cfg.course_map:
        print(f"  课程文件夹里的下载子文件夹：{cfg.course_subdir or '（直接放在课程文件夹里）'}")
    names = {"week": "week（Week 02）", "title": "title（栏目原标题）", "off": "off（不分栏目文件夹）"}
    print(f"  课件文件夹命名：{names[cfg.folder_style]}{'' if cfg.folders else '（还没选，暂用 title）'}")
    if not (cfg.course_root or cfg.course_map):
        cn = {"name": "name（平台上的课程名）", "short": "short（去掉学年括号）", "code": "code（课程代码 + 课程名）"}
        print(f"  课程文件夹命名：{cn.get(cfg.course_names, cfg.course_names)}")
    print(f"  定时检查时自动下载新课件：{'开' if cfg.auto_download else '关'}")
    for k, v in cfg.course_map.items():
        print(f"  手动对应：{k} → {v}")
    if cfg.hidden_courses:
        print(f"  隐藏的课程：{', '.join(cfg.hidden_courses)}")
    for k, v in cfg.ai_courses.items():
        state = "允许" if v.get("allowed") else "不允许"
        print(f"  AI 读课件：{k} {state}{('（' + v['note'] + '）') if v.get('note') else ''}")


def cmd_setup(a) -> int:
    cfg = load_config() or Config()
    if a.url:
        cfg.base_url = normalise_base_url(a.url)
    if not cfg.base_url:
        raise NotReady("第一次设置需要学校学习平台的网址：sr.py setup --url <网址>")
    if a.platform:
        cfg.platform = a.platform
    if a.output:
        cfg.output_dir = os.path.abspath(os.path.expanduser(a.output))
    if a.hide is not None:
        cfg.hidden_courses = [x.strip() for x in a.hide.split(",") if x.strip()]
    if a.course_root is not None:
        cfg.course_root = os.path.abspath(os.path.expanduser(a.course_root)) if a.course_root else ""
    if a.folders:
        cfg.folders = a.folders
    if a.course_names:
        cfg.course_names = a.course_names
    if a.auto_download:
        cfg.auto_download = a.auto_download == "on"
    if a.course_subdir is not None:
        cfg.course_subdir = a.course_subdir.strip().strip("/\\")
    for item in a.map or []:
        code, _, folder = item.partition("=")
        if not code.strip():
            raise NotReady(f"--map 的格式是 课程代码=文件夹，收到：{item}")
        if folder.strip():
            cfg.course_map[code.strip()] = os.path.abspath(os.path.expanduser(folder.strip()))
        else:
            cfg.course_map.pop(code.strip(), None)
    for code in a.allow_ai or []:
        cfg.ai_courses[code] = {"allowed": True, "note": a.ai_note or "", "decided_at": int(time.time())}
    for code in a.deny_ai or []:
        cfg.ai_courses[code] = {"allowed": False, "note": a.ai_note or "", "decided_at": int(time.time())}
    for code in a.reset_ai or []:
        cfg.ai_courses.pop(code, None)
    save_config(cfg)
    print(f"已保存设置：{config_path()}")
    _print_cfg(cfg)
    return EXIT_OK


def cmd_token(a) -> int:
    from getpass import getpass

    from .platforms.canvas import save_token

    print("粘贴你的 Canvas access token（输入不会显示），回车结束：")
    token = getpass("")
    if not token.strip():
        print("没有输入，未保存。")
        return EXIT_NOT_READY
    print(f"已保存到 {save_token(token)}（只在你的电脑上）。")
    return EXIT_OK


# ---------- session ----------


def cmd_login(a) -> int:
    cfg = _cfg()
    p = get_platform(cfg.platform, cfg.base_url)
    if not a.force and p.status().get("logged_in"):
        print("已经是登录状态，不需要重新登录。")
        return EXIT_OK
    if cfg.platform == "moodle":
        print("正在打开登录窗口：请在弹出的浏览器里自己完成学校登录（含 MFA），进入首页后窗口会自动关闭。")
    p.ensure_login(interactive=True)
    print("登录成功，会话已保存。")
    return EXIT_OK


def cmd_status(a) -> int:
    cfg = load_config()
    print(f"{APP_NAME} {__version__}")
    print(f"安装位置：{Path(__file__).resolve().parent.parent}")
    print(f"状态文件夹：{state_dir()}")
    if not cfg or not cfg.base_url:
        print("还没有设置（sr.py setup）。")
        return EXIT_OK
    _print_cfg(cfg)
    snap = load_snapshot()
    print(f"上次同步：{fmt_dt(snap.fetched_at) if snap else '还没有同步过'}")
    if not a.offline:
        st = get_platform(cfg.platform, cfg.base_url).status()
        print("登录状态：" + ("有效" if st.get("logged_in") else "已过期或未登录（sync 时会先尝试后台自动重登）"))
    return EXIT_OK


# ---------- collect & reports ----------


def _collect(cfg: Config, interactive: bool):
    p = get_platform(cfg.platform, cfg.base_url)
    p.ensure_login(interactive=interactive)
    from .current import keep_current

    snap = keep_current(p.collect(hidden=cfg.hidden_courses))
    save_snapshot(snap)
    return p, snap


def _write_reports(cfg: Config, snap, quiet: bool = False):
    from . import ics, radar, weekly

    ch = diff(load_snapshot(previous=True), snap)
    r = radar.write(snap, cfg.output)
    w = weekly.write(snap, cfg.output, ch)
    c = ics.write(snap, cfg.output)
    if not quiet:
        print(f"Deadline 雷达：{r}")
        print(f"本周清单：{w}")
        print(f"日历文件：{c}")
    return ch


def cmd_sync(a) -> int:
    cfg = _cfg()
    t0 = time.time()
    _p, snap = _collect(cfg, interactive=not a.no_browser)
    open_tasks = sum(1 for t in snap.tasks if t.actionable and not t.secondary)
    print(
        f"同步完成（{time.time() - t0:.0f} 秒）：{len(snap.courses)} 门课，"
        f"{open_tasks} 项待交，{len(snap.announcements)} 条公告，{len(snap.materials)} 个课件条目。"
    )
    for c in snap.courses:
        print(f"  {c.short}  {c.name}")
    for w in snap.warnings:
        print(f"  提示：{w}")
    _write_reports(cfg, snap)
    return EXIT_OK


def _auto_download(cfg: Config, platform, snap) -> list[str]:
    """`check` with auto_download on: fetch new materials and say where they went."""
    from . import download, weekly
    from .http import SessionExpired

    got: list[str] = []
    try:
        res = download.run(platform, snap, cfg, log=lambda line: got.append(line.strip()))
    except SessionExpired:
        return ["自动下载没有进行：登录已过期，请运行 sr.py login。"]
    if res.get("pending_moves"):
        return [f"自动下载暂停：有 {len(res['pending_moves'])} 个旧文件要搬到新位置，请运行 sr.py relocate 查看。"]
    out = ["已自动下载：" + x[len("下载"):].strip() for x in got if x.startswith("下载")]
    out += [x for x in got if x.startswith(("相同", "失败"))]
    weekly.write(snap, cfg.output, diff(load_snapshot(previous=True), snap))  # refresh links to the new files
    return out


def cmd_check(a) -> int:
    """Quiet sync for schedulers: print only what changed and what is due within 48 hours."""
    from .radar import code_of

    cfg = _cfg()
    _p, snap = _collect(cfg, interactive=False)
    ch = _write_reports(cfg, snap, quiet=True)
    now = int(time.time())
    lines: list[str] = []
    if ch.first_run:
        lines.append("第一次同步，下次开始报告变化。")
    for t in ch.new_tasks:
        lines.append(f"新增截止：{code_of(snap, t.course_id)} {t.title} — {fmt_dt(t.due)}")
    for t, old in ch.moved_tasks:
        lines.append(f"截止改期：{code_of(snap, t.course_id)} {t.title}：{fmt_dt(old)} → {fmt_dt(t.due)}")
    for t in ch.gone_tasks:
        lines.append(f"不再是待办（多半已提交）：{code_of(snap, t.course_id)} {t.title}")
    for an in ch.new_announcements:
        body = " ".join(an.body.split())[:120]
        lines.append(f"新公告：{code_of(snap, an.course_id)} {an.title}" + (f" —— {body}" if body else ""))
    for m in ch.new_materials:
        lines.append(f"新课件：{code_of(snap, m.course_id)} {m.title}")
    if cfg.auto_download and ch.new_materials and not ch.first_run:
        lines += _auto_download(cfg, _p, snap)
    urgent = [t for t in snap.tasks if t.actionable and not t.secondary and t.due and now <= t.due <= now + 48 * 3600]
    for t in sorted(urgent, key=lambda t: t.due):
        lines.append(f"48 小时内到期：{code_of(snap, t.course_id)} {t.title} — {fmt_dt(t.due)}（{fmt_left(t.due, now)}）")
    text = "\n".join(lines) if lines else "没有变化，48 小时内也没有到期的作业。"
    print(text)
    data_dir().mkdir(parents=True, exist_ok=True)
    (data_dir() / "last_check.txt").write_text(f"{fmt_dt(now)}\n{text}\n", encoding="utf-8")
    return EXIT_OK


def cmd_radar(a) -> int:
    from . import radar

    cfg = _cfg()
    print(f"Deadline 雷达：{radar.write(_need_snapshot(), cfg.output)}")
    return EXIT_OK


def cmd_week(a) -> int:
    from . import weekly

    cfg = _cfg()
    snap = _need_snapshot()
    path = weekly.write(snap, cfg.output, diff(load_snapshot(previous=True), snap))
    print(f"本周清单：{path}")
    if a.print:
        print()
        print(path.read_text(encoding="utf-8"))
    return EXIT_OK


def cmd_ics(a) -> int:
    from . import ics

    cfg = _cfg()
    path = ics.write(_need_snapshot(), cfg.output, include_secondary=a.include_ec)
    print(f"日历文件：{path}")
    print("双击导入 Outlook / 日历，或在 Google 日历「导入」。截止日期有变化时需要重新导入。")
    return EXIT_OK


def cmd_dump(a) -> int:
    print(json.dumps(_need_snapshot().to_dict(), ensure_ascii=False, indent=1))
    return EXIT_OK


# ---------- files ----------


def cmd_map(a) -> int:
    from .courses import materials_dir

    cfg = _cfg()
    snap = _need_snapshot()
    if a.styles:
        from .download import style_examples

        print(f"课件文件夹命名（现在：{cfg.folder_style}{'' if cfg.folders else '，还没选'}）。用你的课程举例：")
        for c in snap.courses:
            ex = style_examples(c)
            if not ex:
                continue
            print(f"\n{c.short} {c.name}")
            for week, title in ex:
                print(f"  week：{week}\n  title：{title}\n")
        print("off：不分栏目文件夹，所有文件直接放在课程文件夹里。")
        print("不属于任何栏目的文件，在 week 和 title 下都放进「其他文件」。设置：sr.py setup --folders week|title|off")
        if not (cfg.course_root or cfg.course_map) and snap.courses:
            from .courses import course_folder_name

            c = snap.courses[0]
            print(f"\n课程文件夹（现在：{cfg.course_names}），以 {c.short} 为例：")
            for style in ("name", "short", "code"):
                print(f"  {style}：{course_folder_name(c, style)}")
            print("设置：sr.py setup --course-names name|short|code")
        return EXIT_OK
    for c in snap.courses:
        folder, how = materials_dir(cfg, c)
        print(f"{c.short:<10} {c.name}\n           → {folder}（{how}）")
    return EXIT_OK


def _print_moves(moves) -> None:
    for src, dst in moves[:40]:
        print(f"  {src}\n    → {dst}")
    if len(moves) > 40:
        print(f"  ……另有 {len(moves) - 40} 个")


def cmd_relocate(a) -> int:
    from .download import relocate

    cfg = _cfg()
    snap = _need_snapshot()
    moves = relocate(snap, cfg, a.course or "", dry_run=not a.yes)
    if not moves:
        print("没有需要移动的文件。")
        return EXIT_OK
    if not a.yes:
        print(f"课程文件夹的设置变了，有 {len(moves)} 个之前下载的文件需要移到新位置：")
        _print_moves(moves)
        print("确认后运行：sr.py relocate --yes")
        return EXIT_MOVE
    print(f"已移动 {len(moves)} 个文件。")
    return EXIT_OK


def cmd_download(a) -> int:
    from . import download

    cfg = _cfg()
    snap = _need_snapshot()
    p = get_platform(cfg.platform, cfg.base_url)
    p.ensure_login(interactive=not a.no_browser)
    res = download.run(p, snap, cfg, course_filter=a.course or "")
    deleted = res.get("deleted") or []
    if deleted:
        print(f"{len(deleted)} 个之前下载的往年遗留或课程页上没有的文件已移到回收站：")
        for r in deleted[:30]:
            print(f"  {r}")
        if len(deleted) > 30:
            print(f"  ……另有 {len(deleted) - 30} 个")
        print()
    if res.get("pending_moves"):
        moves = res["pending_moves"]
        print(f"先要处理：有 {len(moves)} 个之前下载的文件需要移到新的课程文件夹，下载暂停。")
        _print_moves(moves)
        print("确认后运行：sr.py relocate --yes，然后再下载。")
        return EXIT_MOVE
    c = res["counts"]
    print(
        f"课件下载完成：新下载或更新 {c['downloaded']}，已是最新 {c['unchanged']}，"
        f"失败 {c['failed']}，不是文件（网址、页面等）{c['skipped']}。"
    )
    if c.get("archived"):
        print(f"被新版本替换的旧文件 {c['archived']} 个，已移到各课程的「_旧版本」文件夹。")
    dups = res.get("duplicates") or []
    if dups:
        print(f"{len(dups)} 个文件和同一门课里已有的文件完全一样，只保留了第一份（多出来的已移到回收站或没有保存）：")
        for removed, kept in dups[:20]:
            print(f"  {removed}\n    = {kept}")
    for r in res["roots"]:
        print(f"  {r}")
    removed = res.get("removed") or []
    if removed:
        print()
        print(f"{len(removed)} 个本地文件在平台上已经找不到（可能被老师删除或替换），仍保留在原处：")
        for r in removed[:30]:
            print(f"  {r}")
    return EXIT_FAILED if c["failed"] else EXIT_OK


# ---------- AI study support ----------


def cmd_policy(a) -> int:
    from .courses import course_folder, materials_dir
    from .policy import scan

    cfg = _cfg()
    snap = _need_snapshot()
    c = _find_course(snap, a.course)
    folder, _ = course_folder(cfg, c)
    mats, _ = materials_dir(cfg, c)
    res = scan(folder, mats)
    decided = cfg.ai_allowed(c.short)
    print(f"{c.short} {c.name}")
    print(f"当前设置：{'允许' if decided else '不允许' if decided is False else '还没决定'}")
    if not res["found"] and not res["unread_likely"]:
        print("在课程说明文件和已下载的课件里没有找到关于 AI 的条款。这不代表没有规定，请用户自己确认。")
    for f in res["found"]:
        print(f"\n[{f['kind']}] {f['file']}")
        for s in f["snippets"] or ["（文件里没有提到 AI）"]:
            print(f"  …{s}…")
    if res["unread_likely"]:
        print("\n这些 PDF 等文件可能写有规定，但本工具读不了，需要助手自己打开看：")
        for u in res["unread_likely"]:
            print(f"  {u}")
    print(f"\n用户决定后：sr.py setup --allow-ai {c.short} --ai-note \"依据\"，或 --deny-ai {c.short}")
    return EXIT_OK


def cmd_study(a) -> int:
    from .study import plan

    cfg = _cfg()
    snap = _need_snapshot()
    c = _find_course(snap, a.course)
    allowed = cfg.ai_allowed(c.short)
    if allowed is not True:
        state = "还没决定" if allowed is None else "设为不允许"
        print(f"{c.short} 的课件是否允许交给 AI 读：{state}。先运行 sr.py policy --course {c.short}，由用户决定。")
        return EXIT_AI
    info = plan(snap, cfg, c, a.section)
    if a.json:
        print(json.dumps(info, ensure_ascii=False, indent=1))
        return EXIT_OK
    print(f"{info['short']} {info['course']}")
    print(f"本周栏目：{info['section_titles']}（判断依据：{info['how']}）")
    if not info["items"]:
        print("这个栏目里没有课件条目。可以用 --section <栏目编号> 指定。")
    for it in info["items"]:
        print(f"- [{it['kind']}] {it['title']}")
        for f in it["files"]:
            print(f"    本地文件：{f}")
        if not it["files"] and it["kind"] in ("resource", "folder", "file"):
            print("    （还没下载，先运行 sr.py download --course " + info["short"] + "）")
        if it["url"]:
            print(f"    链接：{it['url']}")
    print(f"学习页保存到：{info['study_page']}")
    return EXIT_OK


# ---------- update ----------


def cmd_update(a) -> int:
    from . import updater

    rel = updater.check()
    print(f"当前版本 {rel['current']}，最新版本 {rel['version']}（{rel['url']}）")
    if not rel["newer"]:
        print("已经是最新版本。")
        return EXIT_OK
    if rel.get("notes"):
        print("\n更新说明：\n" + rel["notes"].strip()[:2000] + "\n")
    if a.check:
        print("有新版本。运行 sr.py update 安装。")
        return EXIT_OK
    target = updater.install_dir()
    print(f"将替换：{target}")
    backup = updater.apply(rel, target)
    print(f"已更新到 {rel['version']}。旧版本备份在 {backup}")
    return EXIT_OK


# ---------- main ----------


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="sr.py", description=f"{APP_NAME} {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("setup", help="第一次设置或修改设置")
    s.add_argument("--url", help="学校 Moodle/Canvas 网址（第一次设置必填）")
    s.add_argument("--platform", choices=["moodle", "canvas"])
    s.add_argument("--output", help="雷达、清单、日历文件（和默认课件位置）放在哪个文件夹")
    s.add_argument("--hide", help="不想看到的课程，逗号分隔，按代码或名字的一部分匹配；传空字符串清除")
    s.add_argument("--course-root", help="你自己的课程总文件夹（每门课一个子文件夹）；传空字符串取消")
    s.add_argument("--course-subdir", help="课程文件夹里放下载文件的子文件夹名，默认「Moodle 原件」；传空字符串表示直接放进课程文件夹")
    s.add_argument("--folders", choices=["week", "title", "off"], help="课件文件夹怎么命名：week = Week 02；title = 栏目原标题；off = 不分栏目文件夹")
    s.add_argument("--course-names", choices=["name", "short", "code"], help="默认位置里课程文件夹怎么命名：name = 平台上的课程名；short = 去掉学年括号；code = 课程代码 + 课程名")
    s.add_argument("--auto-download", choices=["on", "off"], help="定时检查（check）发现新课件时顺便下载，默认 off")
    s.add_argument("--map", action="append", metavar="代码=文件夹", help="手动指定某门课的文件夹；文件夹留空表示取消")
    s.add_argument("--allow-ai", action="append", metavar="代码", help="允许助手读这门课的课件（生成学习页）")
    s.add_argument("--deny-ai", action="append", metavar="代码", help="不允许助手读这门课的课件")
    s.add_argument("--reset-ai", action="append", metavar="代码", help="清除这门课的 AI 设置")
    s.add_argument("--ai-note", help="记录做决定的依据（例如课程手册的条款）")
    s.set_defaults(fn=cmd_setup)

    sub.add_parser("token", help="（Canvas）在你自己的终端里保存 access token").set_defaults(fn=cmd_token)

    s = sub.add_parser("login", help="弹出浏览器窗口，由你本人登录（Moodle）")
    s.add_argument("--force", action="store_true", help="即使会话有效也重新登录")
    s.set_defaults(fn=cmd_login)

    s = sub.add_parser("status", help="设置、登录状态、上次同步时间")
    s.add_argument("--offline", action="store_true", help="不联网检查登录状态")
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("sync", help="采集数据，生成雷达、本周清单和日历文件")
    s.add_argument("--no-browser", action="store_true", help="会话过期时不弹登录窗口")
    s.set_defaults(fn=cmd_sync)

    sub.add_parser("check", help="（定时任务用）静默同步，只输出变化和 48 小时内到期的作业").set_defaults(fn=cmd_check)
    sub.add_parser("radar", help="用上次同步的数据重新生成 Deadline 雷达").set_defaults(fn=cmd_radar)

    s = sub.add_parser("week", help="用上次同步的数据重新生成本周清单")
    s.add_argument("--print", action="store_true", help="同时把清单打印出来")
    s.set_defaults(fn=cmd_week)

    s = sub.add_parser("ics", help="导出截止日期日历文件（.ics）")
    s.add_argument("--include-ec", action="store_true", help="也导出 EC/late 截止日期")
    s.set_defaults(fn=cmd_ics)

    s = sub.add_parser("map", help="列出每门课的课件会放到哪个文件夹")
    s.add_argument("--styles", action="store_true", help="用你自己课程的栏目举例，对比各种文件夹命名")
    s.set_defaults(fn=cmd_map)

    s = sub.add_parser("relocate", help="课程文件夹设置改变后，把之前下载的文件移过去")
    s.add_argument("--course")
    s.add_argument("--yes", action="store_true", help="真的移动（不加只列清单）")
    s.set_defaults(fn=cmd_relocate)

    s = sub.add_parser("download", help="下载课件（保留原文件名，没变化的跳过）")
    s.add_argument("--course", help="只下载这门课（代码或名字的一部分）")
    s.add_argument("--no-browser", action="store_true")
    s.set_defaults(fn=cmd_download)

    s = sub.add_parser("policy", help="查找这门课关于使用 AI 的规定")
    s.add_argument("--course", required=True)
    s.set_defaults(fn=cmd_policy)

    s = sub.add_parser("study", help="列出这门课本周的课件，供助手写学习页（需先允许 AI）")
    s.add_argument("--course", required=True)
    s.add_argument("--section", type=int, help="指定栏目编号，不用自动判断的本周")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_study)

    s = sub.add_parser("update", help="从 GitHub Releases 更新本技能")
    s.add_argument("--check", action="store_true", help="只检查，不安装")
    s.set_defaults(fn=cmd_update)

    sub.add_parser("dump", help="以 JSON 输出上次同步的全部数据").set_defaults(fn=cmd_dump)
    sub.add_parser("version", help="显示版本").set_defaults(fn=lambda a: print(f"{APP_NAME} {__version__}") or EXIT_OK)
    return ap


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a) or EXIT_OK
    except NotReady as exc:
        print(str(exc))
        return EXIT_NOT_READY
    except SessionExpired as exc:
        cfg = load_config()
        if cfg and cfg.platform == "canvas":
            print(f"Canvas 无法登录：{exc}。请在你自己的终端运行 sr.py token 保存新的 token。")
        else:
            print("登录已过期，后台自动重登没有成功。请运行 sr.py login，在弹出的窗口里自己登录。")
        return EXIT_LOGIN
    except LoginError as exc:
        print(f"登录没有完成：{exc}")
        return EXIT_LOGIN
    except NotImplementedError as exc:
        print(str(exc))
        return EXIT_UNSUPPORTED
