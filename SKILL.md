---
name: github-fork-sync
description: 检查 GitHub fork 和直接上游，对已确认的来源同步默认分支，保留个人提交并按阶段汇报
type: prompt
disableModelInvocation: true
---

# GitHub Fork Sync

## 调用方式

本 skill 只允许显式手动调用。正式入口是 `/skill:github-fork-sync`；普通自然语言、skill 名称文本和 `@` 文件引用都不是调用入口，不得据此自动触发。

```text
/skill:github-fork-sync
/skill:github-fork-sync setup
/skill:github-fork-sync setup --assist
/skill:github-fork-sync check
/skill:github-fork-sync sync
/skill:github-fork-sync sync --repo owner/name
/skill:github-fork-sync confirm-upstream --expect-account LOGIN --binding owner/name=FORK_ID:UPSTREAM_ID
```

- 无参数：进入引导式同步流程：`setup` → `check --json` → 展示清单 → 询问更新范围 → 按明确选择执行或取消 → 汇报。
- `setup`：只读前置检查，不安装软件、不修改登录、不修改仓库。
- `setup --assist`：先执行同一套只读检查，再指导主 agent 逐项征得用户同意后协助准备。
- `check` 只读检查并报告 fork 状态及上游确认情况。
- `sync` 授权更新选定范围内、直接上游已确认的自有 fork 默认分支。直接显式 `sync` 不传 `--expect-account` 时仍可全量枚举。待首次确认或上游已变更的仓库会跳过。
- `confirm-upstream` 核对指定 fork 和直接上游的 ID 后，保存本机上游记录。只在用户明确确认对应的 fork 和上游时执行。
- 除 skill pill 标识外，未知参数打印用法并退出 `2`。

桌面 skill pill 附加的 `[github-fork-sync](kimi-code://skill/...)` 只是 skill 标识。调用内容只有该标识时按无参数引导流程处理，不得当作未知参数。

所有脚本通过 `${KIMI_SKILL_DIR}` 定位，不依赖账号名、当前工作目录或机器专属安装路径：

```sh
sh "${KIMI_SKILL_DIR}/scripts/github_fork_sync.sh" setup
sh "${KIMI_SKILL_DIR}/scripts/github_fork_sync.sh" setup --assist
sh "${KIMI_SKILL_DIR}/scripts/github_fork_sync.sh" check [--repo owner/name ...] [--expect-account LOGIN] [--json]
sh "${KIMI_SKILL_DIR}/scripts/github_fork_sync.sh" sync [--repo owner/name ...] [--expect-account LOGIN] [--json]
sh "${KIMI_SKILL_DIR}/scripts/github_fork_sync.sh" confirm-upstream --expect-account LOGIN --binding owner/name=FORK_ID:UPSTREAM_ID [--binding ...] [--json]
```

shell 直接运行且无参数时仍默认 `setup`；`/skill:github-fork-sync` 无参数的引导流程由本文件编排。

## 无参数引导流程

### 1. 前置检查

运行：

```sh
sh "${KIMI_SKILL_DIR}/scripts/github_fork_sync.sh" setup
```

- 全部通过：继续只读 `check --json`，不要停留在“可以执行 check/sync”的提示。
- 存在缺失：展示准备清单并停止；不执行 `check`、不询问更新、不调用 `sync`。用户需要时再进入 `setup --assist`。

### 2. 检查并展示全部 fork

运行：

```sh
sh "${KIMI_SKILL_DIR}/scripts/github_fork_sync.sh" check --json
```

- 退出码 `0` 和 `1` 都要解析 JSON；`check` 的 `1` 可能表示存在落后或需关注项，不是工具执行失败。
- 退出码 `2` 或 JSON 无效：报告实际错误并停止，不询问更新、不写仓库。
- 解析后将 JSON 顶层 `account` 保存为本次确认账号；账号缺失或无法解析时停止，不询问更新、不调用 `sync`。

根据 `results` 展示全部已扫描仓库，包括完全一致、仅领先、落后、分叉、跳过和检查失败项：

| 仓库 | 直接上游 / 此前确认的上游 | 分支 | 当前状态 | 领先 / 落后 | 上游改动 | 权限与更新资格 |
|---|---|---|---|---|---|---|
| [owner/repo](https://github.com/owner/repo) | [upstream/repo](https://github.com/upstream/repo) / 已确认名称或待首次确认 | main | 完全一致 / 仅领先 / 落后 / 分叉 / 跳过 / 检查失败 | a / b | 查看上游改动（使用 `compare_url`） | push=true/false/未知，显示可更新或具体阻断原因 |

候选与展示规则：

- 仅将 `outcome=behind`、`update_eligible=true`、`upstream_binding=confirmed` 且具备有效直接上游和分支的仓库列为可更新候选。
- `before_status=diverged` 必须明确显示“分叉”，不能只写成普通落后。
- 仅领先且 `behind_by=0` 的仓库显示“已包含上游更新并保留个人提交”，不列为待更新。
- `compare_url` 有值时，将它展示为“查看上游改动”的 Markdown 链接。链接以 fork 默认分支为基准，展示直接上游待引入的提交和文件差异。为空时显示 `—`。
- `push_permission=false`、默认分支不同名或其他静态阻断必须显示具体 `update_block_reason`；即使落后，也只能显示“落后但不可自动更新”，不得列为普通候选。
- `push_permission=null` 表示 API 未明确返回布尔权限，不单独构成静态阻断；展示“权限未知”，但是否可候选以 `update_eligible` 为准，不得与明确的 `false` 混淆。
- 未确认上游、上游变更、检查失败、缺上游、明确无写权限、默认分支不同名及其他已知阻断都列入“需要关注”。上游变更须展示原上游和新上游，并说明等待用户确认。
- `upstream_notice` 有值时展示通知。全量检查中，此前确认过但本次未列出、不可访问或已经脱离 fork 关系的仓库也应按结果明示。
- 优先报告 `message` 和相关 `diagnostics`。比较失败与读取上游失败分别汇报。HTTP 404 只能说明本次访问失败，表述为“当前账号无法访问，原因未确认”。
- 没有候选时结束本次同步选择。若有待确认的上游，列出对应仓库并等待单独确认。
  - 空列表：当前账号没有自有 fork 仓库。
- 全部成功、无待确认或阻断项且 `behind_by=0`：已成功检查的仓库均无需更新。
  - 存在成功 compare 且 `behind_by>0`、但 `update_eligible=false`：“没有可自动更新候选；N 项落后但被静态阻断/需人工处理”。失败、跳过数另计。
  - 仅存在失败、跳过，或同时有成功无需更新项：“已成功检查且无需更新的仓库有 N 个；另有 M 项未确认/需人工处理”，或“没有可自动更新候选；M 项未确认/需人工处理”。不得宣称所有仓库都无需更新。

### 3. 询问更新范围

存在合格候选时，使用 `AskUserQuestion` 提供三个互斥选项，不默认替用户选择：

1. **全部更新落后仓库**
2. **选择指定仓库**
3. **本次不更新**

用户取消、问题被关闭、回答含义不清或当前环境无法提问时，一律按“本次不更新”处理；确认前绝不能调用 `sync`。

### 4. 按明确选择执行

- **全部更新落后仓库**：只有用户明确选择后，才将刚才清单中全部合格候选的完整 `owner/name` 去重，通过一条命令重复传入 `--repo`，并同时传入 `--expect-account`。不得使用无范围 `sync` 重新枚举；确认期间新出现的 fork 或新候选不得静默加入。示例：
  ```sh
  sh "${KIMI_SKILL_DIR}/scripts/github_fork_sync.sh" sync --json --expect-account ACCOUNT --repo owner/name --repo owner/name
  ```
  其中 `ACCOUNT` 必须替换为刚才 check JSON 的 `account`。脚本仍会重新比较，只修改执行时仍符合条件且落后/分叉的仓库。
- **选择指定仓库**：只从刚展示的合格候选中选择。先请用户回复仓库名，支持短名或完整 `owner/name`，多个仓库可用逗号或空格分隔。校验、去重后，为每个仓库传入一次 `--repo`，并同时传入本次确认账号，只运行一条范围明确的命令，例如：
  ```sh
  sh "${KIMI_SKILL_DIR}/scripts/github_fork_sync.sh" sync --json --expect-account ACCOUNT --repo owner/name --repo owner/name
  ```
  名称未知、无法唯一匹配或不属于合格候选时，先澄清，不得猜测、扩大范围或执行。若选择仅包含非候选，可用同一组 `--repo` 和 `--expect-account` 运行只读 `check --json` 复核，不调用 `sync`。
- **本次不更新**：不调用 `sync`，明确回复“已取消，本次未修改任何仓库”。

`--expect-account` 用于将执行绑定到刚才清单账号；实际账号不区分大小写不一致时，脚本在枚举仓库或任何写请求前退出 `2`。遇到账号不一致时停止并重新执行 setup/check，不得绕过绑定。同步前以脚本最新比较为准；询问期间上游可能变化，最终汇报必须反映实际执行结果，不能沿用旧清单宣称更新数量。

## 首次确认或更换直接上游

首次检查时，把 `upstream_binding=unconfirmed` 的 fork 与当前直接上游展示给用户，可一次确认多个。已有记录的仓库用 GitHub 仓库 ID 判断来源是否变化。同一 ID 的改名会作为通知展示。上游 ID 变化时，显示旧上游、新上游和跳过原因，等待用户明确确认该仓库的新来源。

用户明确同意后，取该条检查结果的 `fork`、`fork_id` 和 `upstream_id` 组合成 `--binding`。从同一次检查的 `account` 取得 `--expect-account`。只提交用户确认的绑定。

```sh
sh "${KIMI_SKILL_DIR}/scripts/github_fork_sync.sh" confirm-upstream --json \
  --expect-account LOGIN --binding owner/name=FORK_ID:UPSTREAM_ID
```

确认命令重新读取 GitHub 当前直接上游。账号、fork ID 和上游 ID 均匹配时才保存本机记录。记录按主机、账号 ID 和 fork ID 存在 `${XDG_STATE_HOME:-~/.local/state}/github-fork-sync/` 下。确认完成后先重新 `check`，再走原有同步授权流程。“全部更新”不包含确认新上游的授权。如果清单已经变化，重新展示后再取得确认。

## 初始化与协助

`setup` 一次汇总以下检查项，每项给出状态、证据、修复命令或官方链接以及可否协助：

1. 操作系统与 POSIX shell。
2. Python 3.9+（`python3`）。
3. GitHub CLI `gh`。
4. `gh auth status` 登录状态。
5. `gh api user` 当前账号与 API/网络访问。
6. 只读 `user/repos` 仓库读取能力。
7. `${KIMI_SKILL_DIR}/scripts/github_fork_sync.py` 是否可定位、可读取。

独立 `setup` 全部通过时显示当前 GitHub 账号并提示可以执行 `check`/`sync`，但不会自动继续同步；无参数引导流程则在通过后继续 `check`。条件不足时，`check` 和 `sync` 都停止；`sync` 在前置条件未通过时绝不能发出写请求。

执行 `setup --assist` 时，主 agent 必须：

1. 先展示只读检查清单，再按缺失项逐项提出具体动作并单独征求用户同意，不得把一次同意扩大为批量授权。
2. 仅在用户明确批准后执行对应安装或配置；没有包管理器时提供官方安装步骤，不擅自安装包管理器，也不擅自使用 `sudo`。
3. 登录只指导用户本人在终端运行 `gh auth login` 并完成交互式网页授权。不得索取、读取、粘贴、输出或保存 token，不得使用 `--with-token`。
4. 每个动作完成后重新运行完整 `setup`，不能仅凭安装或登录命令的退出码宣布环境就绪。
5. 初始化只验证只读仓库访问，不为测试写权限而修改任何仓库。

`gh auth status` 的原始输出不得展示；只使用退出码或安全提取的账号信息。

## 检查、确认与同步的执行约定

shell 先做轻量只读前置复核，再将参数原样交给同目录 Python 主脚本。Python CLI 约定为：

```text
python3 "${KIMI_SKILL_DIR}/scripts/github_fork_sync.py" check|sync [--repo owner/name ...] [--expect-account LOGIN] [--json]
python3 "${KIMI_SKILL_DIR}/scripts/github_fork_sync.py" confirm-upstream --expect-account LOGIN --binding owner/name=FORK_ID:UPSTREAM_ID [--binding ...] [--json]
```

`--expect-account LOGIN` 与实际当前账号不区分大小写比较。账号不一致时在枚举仓库或任何写请求前退出 `2`。直接 `sync` 不传该参数仍可重新枚举，脚本逐仓核对本机确认的上游。

每个仓库结果包含：

- `push_permission`：`true` / `false` / `null`；`null` 表示 API 未明确返回布尔权限，不等于 `false`。
- `update_eligible` 表示已确认直接上游且当前没有已知阻断。原因记录在 `update_block_reason`。
- `upstream_binding` 记录已确认、待首次确认、变更或无法核验的状态。`confirmed_upstream` 和 `upstream` 分别是本机确认与 GitHub 当前返回的名称，两者各有对应 ID。
- `compare_url` 记录上游改动的 GitHub 比较链接。优先使用比较时的两个提交，便于同步后回看。`check` 取不到固定提交链接时使用当前分支链接。`sync` 仅提供可回看的固定提交链接。
- `source_sha` 记录同步请求锁定的上游提交。`diagnostics` 按顺序保留阶段、轮次、HTTP 状态和错误类别。例如同步请求返回 200、写后比较返回 403 时，应同时展示两者并标记结果待复核。

`check` 对明确无写权限、默认分支不同名或待首次确认的仓库仍尽量比较并展示落后状态。`sync` 在写入前核对资格和直接上游，发现阻断即跳过。GitHub 只返回未知写权限时保留未知状态。

退出码 `0` 表示成功或无需处理，`1` 表示部分失败或需人工处理，`2` 表示环境、认证、账号不匹配或用法错误。`check` 的 `0` 和 `1` 都应解析 JSON。`--json` 模式下，stdout 输出结构化结果，逐仓诊断包含在 `diagnostics` 中。

批量 `check` 和 `sync` 在 stderr 实时显示 `已处理 N / 共 M`。总数按本次仓库清单计，成功、失败和跳过各计一次，需补做的仓库等到最终结果再计数。前台执行时让 stderr 可见。若工具合并 stdout 和 stderr，用临时文件接收 stdout，命令退出后保留其退出码并从文件读取 JSON。

`sync` 从已确认的上游仓库 ID 读取默认分支提交。写入明确指定该 SHA，目标限于授权范围内的自有 fork 默认分支。纯落后时只允许非强制快进，有个人提交时由 GitHub 正常合并，遇冲突即停止该仓并报告。缺少已核验 SHA、来源变化或 GitHub 拒绝指定提交时停止该仓。删除仓库、向上游写入、创建 PR、强制更新和自动解决冲突均不在授权范围内。

写后重新核对 fork 的关系，并与写入请求指定的 SHA 比较。复核确认包含该提交后才汇报同步结果。写入响应不明时只读复核，明确失败和冲突即结束该仓。确认写入成功但复核仍落后时最多补做一轮，第二轮也须核对同一直接上游和提交。空列表、列表读取不完整、上游变更、单项失败和复核失败都须明确呈现。

## 中文汇报模板

```markdown
## 账号绑定
- check 清单账号：LOGIN
- 实际执行账号：LOGIN / 未执行
- 绑定结果：一致 / 不一致 / 未执行

## 本次更新范围
- 计划范围：全部合格候选 / 指定仓库 owner/name、owner/name / 本次不更新。
- 实际范围：实际执行或复核的 owner/name 清单。
- 指定更新时：未选择的仓库未执行更新；不推断它们当前的远端状态是否变化。
- 候选全量更新时：未将检查后新出现的 fork 或新候选静默纳入。

## 汇总
- 扫描总数：N
- 成功更新：N（快进 N，合并 N）
- 无需更新：N（完全一致 N，仅领先 N）
- 需人工处理：N
- 失败或未确认：N

## 逐项结果
| 仓库 | 分支 / 上游提交 SHA | 同步前 | 上游改动 | 权限 / 资格 | 执行结果 | 复核结果 | 说明 |
|---|---|---|---|---|---|---|---|
| [owner/repo](https://github.com/owner/repo) | main / 本次写入指定的 SHA | 领先 a / 落后 b | 查看上游改动（使用 `compare_url`） | push=true/false/未知，显示可更新或阻断原因 | 快进 / 合并 / 无需处理 / 跳过 / 失败 | 领先 a / 落后 b，已复核或未复核 | 具体原因或下一步 |

## 需要关注
- 上游待确认或已变更、上游无法访问、冲突、权限不足、默认分支不同名、分支保护、仍落后、复核失败的仓库及相应阶段的说明。

## 安全声明
- `check`：未修改任何 fork 仓库。
- `setup`：未安装软件、未修改登录、未修改任何仓库。
- `sync`：未向上游推送、未创建 PR、未强制覆盖个人修改。
```
