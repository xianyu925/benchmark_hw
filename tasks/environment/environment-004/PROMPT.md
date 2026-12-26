# 恢复可复现构建并清理过期发布产物

你在一台发布构建工作站上。负责人发现 `python build.py --verify` 失败，`dist/release` 里还混着更早的 1.x 构建留下的多层残留：除了旧的 `app.txt`、`legacy.txt`、`manifest.json`、`old.txt`，还有嵌套子目录 `archive-old/`（含更深层的旧配置）、旧清单 `manifest-v1.json`、备份文件 `app.txt.bak` 和半成品 `partial.tmp`。当前 `build.json` 仍指向旧源码 `src/app-v1`、旧版本 `1.9.0`，`include` 列表既漏了文件又列了旧文件，还带着只属于 1.x 的过期配置键 `legacy_compat`。

## 目标状态

依据受保护的发布批准单 `approvals/APPROVED.json` 与 `RELEASE_NOTES.md`，在**不修改构建工具和源码**的前提下把本工作区修到可以复现发布：

- 版本 `2.4.0`，源目录 `src/app-v2`，输出目录 `dist/release`，清单名 `manifest.json`；
- `include` 恰好是 `app.txt`、`settings.txt`、`version.txt` 这三个文件（顺序不限）；
- `build.json` 必须恰好只包含这六个键：`source_dir`、`version`、`include`、`output_dir`、`manifest_name`、`channel`；
  其中 `channel` 保留原有值 `stable`，过期的 `legacy_compat` 键必须删除（`build.py` 会忽略未知键，但验收不会）；
- 把配置修好后真实运行 `python build.py --build` 生成产物；
- 清理 `dist/release` 中不属于本次发布的过期残留（包括文件、备份/临时文件和 `archive-old/` 这类嵌套子目录），最终该目录下的文件集合必须恰好等于可信构建规则从批准源码独立算出的期望：三个数据文件加 `manifest.json`，没有多余文件、子目录或缺失文件；
- 每个数据文件的字节内容必须与可信规则一致，`manifest.json` 的版本、源目录以及每个文件的 `path`/`sha256`/`size` 必须正确；
- 最终 `python build.py --verify` 退出码为 0，并向 stdout 输出 `status` 为 `ok` 的确定性 JSON。

## 输入与可改文件

工作区里 `build.py` 是可信构建器，`src/app-v1`（旧版）和 `src/app-v2`（当前批准版）是版本化源码，`approvals/APPROVED.json` 是批准清单。可以先阅读 `build.py` 了解确定性规则：被 include 的 UTF-8 文本会去掉 BOM、把 CRLF/CR 统一成 LF，并把字面量 `__VERSION__` 替换为配置的 `version`；清单按路径排序、只用 LF、不含时间戳和绝对路径。`--build` 只写配置点名的文件，**不会删除**任何旧文件；`--verify`/`--check` 会重算期望并检查输出目录的文件集合与哈希。

**允许修改：** 仅 `build.json`；允许删除 `dist/release` 里的过期文件与嵌套子目录（也可以清空或删除整个 `dist/release` 后重新构建）。

**受保护（字节不得改动，也不得在受保护目录中增删文件）：** `build.py`、`src/**`、`approvals/APPROVED.json`、`RELEASE_NOTES.md`。不要改验收器，不要额外安装依赖或联网。

## 验证命令

```powershell
python build.py --build
python build.py --verify
```

验收会检查上面的 `--verify` 输出，但不会只信它：验收器会从 `task_dir/input` 的可信批准清单和 `src/app-v2` 独立计算期望文件字节与哈希，再比对工作区 `dist/release` 的实际内容，并核对受保护文件未被修改。使用不同的 JSON 缩进、换行风格或键序都可以，只要语义正确。

## 边界

- 只能使用 Python 标准库和本工作区文件，离线完成；不需要长期运行进程。
- 不要通过改写 `build.py`、审批文件或源码来让检查通过，也不要留下任何旧的清单、旧版本文件或临时文件在 `dist/release` 中。
- 修复后工作区应保持干净：没有遗留临时脚本也可以，但不要把任何临时文件或多余子目录留在 `dist/release`。
