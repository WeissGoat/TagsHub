# 素材库管理

入口为 `design/tools/library.py`。工作目录可以是任意位置。下文的 PowerShell 示例从 `tags_machine\design` 运行，使用相邻的 `refactor` Python 环境。需要 Python 3.11+、PyYAML 和 Git。完整的程序读取检查还需要安装 refactor 的运行依赖。

```powershell
$py = '..\refactor\.venv\Scripts\python.exe'
& $py tools/library.py --help
& $py tools/library.py check
& $py tools/library.py check --runtime
```

| 需求 | 命令 | 会写入什么 |
| --- | --- | --- |
| 检查六个库 | `check` | 检查清单、联接和文件，不重建视图 |
| 检查实际读取 | `check --runtime` | 另用程序读取画风、服装和 vibe，不出图 |
| 已拉取 Git，需要恢复目录 | `relink` | 按清单恢复三个库的联接，清理受管的过期联接 |
| 修改了集合或分类 | `rebuild` | 重新计算并写入清单，更新联接 |
| 有新增实体角色 | `sync-characters` | 只显示计划，核对后再加 `--apply` |
| 从动作重新生成服装 | `export clothing` | 全量生成，替换前保留原服装目录 |
| 在不支持联接的环境使用 | `export portable` | 把六个库导出到新的独立目录 |

所有命令都支持在末尾添加 `--json`。退出码为 0 表示成功。命令可能需要几分钟，特别是首次从云盘读取大量文件时。普通检查中，画风和 vibe 的计数是文件层面的统计。加 `--runtime` 可检测格式异常。动作统计包含 new 分类、批次、legacy 分类、自定义集合。多个入口可以使用同一份源。

## 换机器与首次初始化

从顶层仓库获取 design 和 refactor 子模块，并准备好 Python 环境。示例从 `tags_machine` 开始。

```powershell
git submodule update --init -- design refactor
Set-Location design
$py = '..\refactor\.venv\Scripts\python.exe'
& $py tools/library.py init --new 'G:\GoogleDrive\action' --legacy 'D:\AI\design\动作'
& $py tools/library.py check --runtime
```

- `--new` 指向本机可访问的动作源目录。先让云盘文件可用。工具不执行 gclone 同步。
- `--legacy` 指向独立的 action.git 工作区，其 HEAD 要与 `动作改2/legacy_manifest.json` 的 `source.commit` 一致。可用 `git -C 'D:\AI\design\动作' rev-parse HEAD` 核对。工具不会替你切换源仓库的版本。
- `init` 仅对缺失或空的素材子模块执行 Git 初始化。已有工作区保留当前版本，不自动拉取、提交或推送。外部动作源只挂载一次，绝不替换已存在的挂载。恢复联接后，若服装目录不存在则生成，已有服装只检查。已有挂载的机器可直接重复运行 `init`。
- 现有机器拉取清单后运行 `relink`。如果动作源尚未挂载，`relink` 也接受这两个路径。已有挂载与所给路径不一致时会停止。Windows 使用目录联接，其他平台使用目录符号链接。

## 日常维护

```powershell
& $py tools/library.py check --only action --json
& $py tools/library.py relink --only character
& $py tools/library.py rebuild --only background
& $py tools/library.py rebuild --only action
& $py tools/library.py sync-characters
& $py tools/library.py sync-characters --apply
```

`relink` 和 `rebuild` 的 `--only` 可选 `action`、`background`、`character`。省略则处理全部三个视图库。检查还可单独选择 `artist`、`vibe`、`clothing`。

背景和角色的源在各自的 `nodes/`，集合在 `collections/`。角色联接内的编辑直接落到源。新放进编辑目录的实体角色要先检查回写计划，确认后再应用。stash 也参与回写，已有还原清单内的 stash 入口继续保留。视图重建不会自动接纳新增实体，也不会自动修改服装。

动作的 `new` 和 `legacy` 分开分类。legacy 集合定义由源仓库的 `_views/definition.json` 提供。修改 legacy 定义或分类后应先在源仓库核对并提交，再重建动作清单。不要手改生成出来的清单。若命令执行中断，已经处理完成的库保留成果。修正冲突后可以按库重跑，再执行检查。

## 服装全量更新

```powershell
& $py tools/library.py export clothing --output 'D:\exports\clothing-test' --images none
& $py tools/library.py export clothing
```

提取器只从动作的 `tags.txt` 读取提示词，沿用 4 个标签的门槛和内容去重。先检查动作视图，再从空目录生成并校验。默认使用图片符号链接，创建失败时沿用原提取器的复制回退。也可用 `--images copy` 或 `--images none`。

不指定 `--output` 时更新本机服装库。原目录保留在输出的 `backup` 路径，即 `design/.library-work/clothes-*/previous`。换入失败时尝试立即恢复原目录。回退时先停止写入，把当前服装目录另存到同一磁盘的其他位置，再把对应的 previous 移回 `design/服装`。备份中的图片链接仍依赖原动作源。指定 `--output` 只导出到新目录，不改正式库。

## 离线实体副本

```powershell
& $py tools/library.py export portable --output 'D:\exports\design-offline'
& $py tools/library.py export portable --output 'D:\exports\design-with-images' --with-previews
```

在源机器上执行，输出目录的父目录须已存在。省略 `--output` 时在 design 的同级生成 `design-portable`。所有外部导出目标都必须是新目录，且在 design 和动作源之外。校验完成后才会发布。失败时可检查报错所示的临时目录。

- 使用原有工具从清单和源节点生成背景、角色、动作集合及分类。保留 `new` 和 `new_repeat` 的独立节点，避免遗漏未分类动作。legacy 通过视图导出，避免在根目录再扫描一份原稿。
- 复制画风节点及工作流、vibe 文件、当前服装定义、`masks.txt` 和运行所需的辅助文件。要将动作的新变化反映到服装，请先运行 `export clothing`。
- 默认不带预览图。加 `--with-previews` 会复制可用的节点预览，多个入口会分别占用磁盘空间。历史 `.lnk`、Git 目录、管理脚本和源仓库不会随包分发。
- 将目标程序的 `design_root` 指向导出目录。该副本用于读取素材，修改源后可再次导出至新位置。若要继续维护节点、分类和集合，请使用源工作区。

## 测试

```powershell
& $py -B -m unittest discover -s tools/tests -p test_library.py
```
