# GitHub Fork Sync

**简体中文** / [English](README_EN.md)

如果你在 GitHub 上 fork 了几个项目，这个 Skill 可以帮你找出哪些 fork 落后于原仓库。你可以先看差了哪些提交，再选几个要更新的仓库，或者这次只查看结果。

同步只更新你自己 fork 的默认分支。同步会保留你在 fork 上做的提交，遇到合并冲突会停下来并报告。

## 安装

### 方式一：让 Agent 安装

把下面这段话复制到你平时使用的 Agent 对话里。

```text
请为我安装 GitHub Fork Sync Skill。
仓库地址是 https://github.com/juniorchen83/github-fork-sync

请把仓库的 main 分支下载到临时目录，找到当前客户端的 Skills 目录。
用 sh 运行仓库里的 scripts/install_skill.sh，传入对应的客户端参数
（codex、claude、opencode 或 kimi）和实际的 Skills 目录。
如果用的是其他兼容客户端，把解压后的目录改名为 github-fork-sync，
再将整个目录放进该工具的 Skills 目录。已有同名 Skill 时，更新原安装位置。

安装后告诉我装在哪里、怎么手动调用。请只完成安装，等我自己调用这个 Skill。
```

### 方式二：下载 ZIP 自己解压

1. [下载 main 分支的 ZIP](https://github.com/juniorchen83/github-fork-sync/archive/refs/heads/main.zip)。
2. 把压缩包解到下表中的 Skills 目录，并把解压得到的 `github-fork-sync-main` 文件夹改名为 `github-fork-sync`。确认打开这个文件夹后能直接看到 `SKILL.md` 和 `scripts/`。
3. 回到客户端，按下表手动调用 Skill。

| 工具 | 默认 Skills 目录 | 手动调用 |
| --- | --- | --- |
| Codex | `~/.agents/skills/` | `$github-fork-sync`，或从 Skills 列表选择 |
| Claude Code | `~/.claude/skills/` | `/github-fork-sync` |
| OpenCode | `~/.config/opencode/skills/` | 支持标签的版本用 `@github-fork-sync`。也可请 Agent 通过 `skill` 工具加载 |
| Kimi Code | `~/.kimi-code/skills/` | `/skill:github-fork-sync`，或从 Skills 列表选择 |

如果改过 Skills 目录，或使用其他兼容工具，解压到该工具实际读取的目录即可。方式一还会为支持的客户端关闭自动调用。

## 第一次使用

运行脚本需要 `sh`、Python 3.9 或更高版本，以及 GitHub CLI（`gh`）。在 Windows 上可以使用 Git Bash 或 WSL。如果还没登录 GitHub CLI，在终端运行 `gh auth login`。

1. Skill 会先检查运行环境和 GitHub 登录状态，然后列出各个 fork 是否落后、领先或已与直接上游一致。有可用的比较链接时，可以点开查看待引入的提交和文件差异。
2. 如果有 fork 显示「上游待确认」，先核对清单里的直接上游，再在对话中确认对应的仓库。确认后，Skill 会把上游记在本机。重新调用 Skill 就可以继续。如果某个 fork 的直接上游变了，需要重新确认。
3. 有可以更新的仓库时，助手会问你要更新哪些。你可以更新全部符合条件的仓库、选几个仓库，或只查看结果。即使一开始用了 `sync`，助手也会在展示清单后等你明确确认。更新后会复查结果，并列出需要人工处理的仓库。

如果工具支持给 Skill 传参数，可以用 `check` 只看 fork 状态，用 `setup` 只检查运行环境。这两项都不会修改 GitHub 上的仓库。

## 在终端里检查

也可以直接在终端使用。下载或克隆项目后，在项目目录运行下面两条命令，分别检查运行环境和查看当前账号的 fork。

```sh
sh scripts/github_fork_sync.sh setup
sh scripts/github_fork_sync.sh check
```

想只检查一个仓库，可以追加 `--repo owner/name`。想拿到 JSON，可以加 `--json`。脚本的完整参数和执行规则见 [SKILL.md](SKILL.md)。

如果直接从终端同步，先用 `check` 核对账号和仓库。确认后再运行 `sh scripts/github_fork_sync.sh sync --confirm --expect-account LOGIN --repo owner/name`，把示例中的账号和仓库换成你刚刚确认的值。多个仓库分别传入 `--repo`。

## 许可证

本项目采用 [MIT License](LICENSE)。
