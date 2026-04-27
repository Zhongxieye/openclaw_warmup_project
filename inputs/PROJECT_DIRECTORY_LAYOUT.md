# OpenClaw Warmup 项目目录说明

本文档定义两部分目录：
- `openclaw-workspace`：真实运行态目录（Gateway 和双 agent 实际读写）
- `openclaw_warmup_project`：项目工程目录（代码、配置、模板、文档）

## 1. openclaw-workspace（真实运行态）

配置文件位置：`/data/minimax-dialogue/kashing/zxy/openclaw-workspace/openclaw.json`
参考文档：`/data/minimax-dialogue/kashing/zxy/openclaw_warmup_project/two-agent.docx`

```text
/data/minimax-dialogue/kashing/zxy/openclaw-workspace/
├── openclaw.json
├── agents/
│   ├── main/
│   │   ├── agent/
│   │   └── sessions/
│   ├── user-sim/
│   │   ├── agent/        # user-sim 的 auth/model/profile 状态
│   │   └── sessions/     # user-sim 会话落盘
│   └── target-a/
│       ├── agent/
│       └── sessions/
└── workspaces/
    ├── user-sim/
    │   ├── AGENTS.md
    │   ├── contracts/    # task contracts（建议主存放）
    │   ├── workload/     # user 视角 workload snapshot
    │   ├── observations/ # target 学习进展画像
    │   └── feedback/
    └── target-a/
        ├── AGENTS.md
        ├── workload/     # target 执行 workload（建议主存放）
        ├── MEMORY.md
        ├── skills/
        ├── notes/
        └── policies/
```

## 2. openclaw_warmup_project（项目工程）

```text
/data/minimax-dialogue/kashing/zxy/openclaw_warmup_project/
├── README.md
├── pyproject.toml
├── Makefile
├── .gitignore
├── PROJECT_DIRECTORY_LAYOUT.md
│
├── inputs/
│   ├── openclaw_research_workflow_sample.json
│   ├── openclaw_research_workflow_scenario.md
│   ├── openclaw_user_thoughts.md
│   └── two-agent.docx
│
├── src/
│   └── openclaw_warmup/
│       ├── cli.py
│       ├── compiler/
│       │   ├── sample_loader.py
│       │   ├── workload_compiler.py
│       │   └── task_contracts.py
│       ├── runtime/
│       │   ├── openclaw_client.py
│       │   ├── session_manager.py
│       │   └── dialogue_orchestrator.py
│       ├── knowledge/
│       │   ├── skill_extractor.py
│       │   ├── memory_updater.py
│       │   └── gap_tracker.py
│       └── evaluation/
│           ├── artifact_checker.py
│           ├── dialogue_metrics.py
│           └── report_writer.py
│
├── configs/
│   ├── experiment.default.yaml
│   ├── prompts.user_sim.md
│   ├── prompts.target_a.md
│   └── openclaw/
│       └── openclaw.json.patch.json
│
├── templates/
│   ├── workspace-user-sim/
│   │   ├── AGENTS.md
│   │   ├── contracts/
│   │   ├── workload/
│   │   └── observations/
│   └── workspace-target-a/
│       ├── AGENTS.md
│       ├── MEMORY.md
│       ├── workload/
│       ├── skills/
│       ├── notes/
│       └── policies/
│
├── scripts/
│   ├── bootstrap_agents_workspace.sh
│   ├── prepare_workload.sh
│   ├── run_dialogue.sh
│   ├── eval_run.sh
│   ├── run_online_server.sh
│   └── cleanup_dialogue_artifacts.sh
│
├── tests/
│   ├── test_sample_loader.py
│   ├── test_orchestrator.py
│   └── fixtures/
│
└── docs/
    ├── architecture.md
    ├── dialogue_protocol.md
    └── evaluation_spec.md
```

## 3. 目录职责边界

- OpenClaw agent 的真实读写目录是 `openclaw-workspace`。
- warmup 编排器、编译器和 evaluator 的运行记录写到 `openclaw_warmup_project/runs/<run_id>/`。
- `openclaw_warmup_project` 负责代码、模板、配置和文档。
- 不在项目仓库存放 `sessions/`、运行日志、agent 私有状态。
- 如需重置环境：用 `templates/` 重新初始化 `openclaw-workspace/workspaces/*`。

## 4. Warmup 文件生命周期

本节把一次对话训练涉及的文件分成四类：

1. 对话训练前需要准备的源输入。
2. 对话训练前自动生成的准备文件。
3. 对话训练后应该生成的 artifacts。
4. 对话后的运行记录 artifacts。

### 4.0 一键在线运行流程

常用命令：

```bash
cd /data/minimax-dialogue/kashing/zxy/openclaw_warmup_project

OPENCLAW_USER_SIM_MODE=agent \
./scripts/run_online_server.sh inputs/openclaw_research_workflow_sample.json
```

该命令由 `scripts/run_online_server.sh` 串起三步：

1. `scripts/prepare_workload.sh`
   - 调用 `python3 -m openclaw_warmup.cli prepare`。
   - 代码入口：`src/openclaw_warmup/cli.py::cmd_prepare()`。
   - 主要操作：读取 sample json，调用 `compiler/workload_compiler.py::compile_workload_bundle()` 编译 workload/contracts/task md/checker，然后调用 `sync_workload_bundle_to_workspace()` 同步到 `openclaw-workspace/workspaces/`。
   - 结果：生成 `runs/server-prepare-<stamp>/compiled/`，并更新：
     - `workspaces/user-sim/contracts/task_packages.json`
     - `workspaces/user-sim/workload/tasks/<task_id>.md`
     - `workspaces/target-a/workload/target_workload.md`
     - `workspaces/target-a/workload/tasks/<task_id>.md`

2. `MODE=online scripts/run_dialogue.sh`
   - 调用 `python3 -m openclaw_warmup.cli run`。
   - 代码入口：`src/openclaw_warmup/cli.py::cmd_run()`。
   - 默认不重新 compile/sync，而是从 workspace 读取已准备好的 `user-sim/contracts/task_packages.json`，由 `load_dialogue_plan_from_workspace()` 生成运行计划。
   - 创建 `runtime/openclaw_client.py::OpenClawClient`，先对 `/healthz` 做 healthcheck，再调用 `runtime/dialogue_orchestrator.py::run_warmup_dialogue()`。
   - 在 `OPENCLAW_USER_SIM_MODE=agent` 下，每个 task 的循环是：
     - orchestrator 把 private task prompt 发给 `user-sim`。
     - `user-sim` 生成一条要发给 `target-a` 的用户消息。
     - orchestrator 把这条消息发给 `target-a`。
     - `target-a` 在自己的 workspace 中写 `MEMORY.md`、`notes/`、`skills/`、`policies/` 等学习产物。
     - 如果该 task 有 `check.py`，orchestrator 立即运行 checker；否则等待 user-sim 下一轮输出 `__OCWARMUP_TASK_COMPLETE__`。
   - 结果写到 `runs/server-ws-<stamp>/transcript.jsonl` 和 `runs/server-ws-<stamp>/artifacts/`。

3. `scripts/eval_run.sh`
   - 调用 `python3 -m openclaw_warmup.cli eval`。
   - 代码入口：`src/openclaw_warmup/cli.py::cmd_eval()`。
   - 主要操作：`evaluation/artifact_checker.py::check_run_artifacts()` 检查 contracts、task packages、target workload、session trajectory、learning artifact 覆盖；`evaluation/dialogue_metrics.py::compute_dialogue_metrics()` 统计完成率。
   - 结果：生成 `runs/server-ws-<stamp>/reports/evaluation_report.json` 和 `evaluation_report.md`。

默认 workspace 设置：

```bash
OPENCLAW_WORKSPACE_ROOT=/data/minimax-dialogue/kashing/zxy/openclaw-workspace/workspaces
OPENCLAW_TARGET_WORKSPACE=${OPENCLAW_WORKSPACE_ROOT}/target-a
```

当前代码没有单独设置 `OPENCLAW_USER_SIM_WORKSPACE`，原因是 user-sim workspace 由 `OPENCLAW_WORKSPACE_ROOT` 按固定目录约定推导：

- prepare 同步时，`sync_workload_bundle_to_workspace()` 直接使用 `${OPENCLAW_WORKSPACE_ROOT}/user-sim` 和 `${OPENCLAW_WORKSPACE_ROOT}/target-a`。
- dialogue 读取计划时，`load_dialogue_plan_from_workspace()` 优先读取 `${OPENCLAW_WORKSPACE_ROOT}/user-sim/contracts/task_packages.json`。
- eval/checker 需要明确读取 target-a 的学习产物，所以暴露了 `OPENCLAW_TARGET_WORKSPACE`；user-sim 的私有 workload 只作为输入和轨迹来源，当前没有单独作为 artifact 检查目标。

这里的 orchestrator 层面，指 warmup 项目自己的运行编排层，不是 OpenClaw agent 本身。它位于 `runtime/dialogue_orchestrator.py`，职责是创建本次 run 的 session key、按 task 调用 user-sim 和 target-a、写 transcript、运行 task checker、判断哪些 task 在流程上完成。orchestrator 显示成功只表示对话流程和 completion marker 完成；最终 artifacts 是否写对、是否覆盖 `should_cover`，还要看 eval 报告。

### 4.1 对话训练前需要准备的源输入

这些文件是人工准备或上游系统传入的源数据。它们是 workload 的 source of truth，不应该由一次 dialogue run 临时生成。

```text
/data/minimax-dialogue/kashing/zxy/openclaw_warmup_project/
├── inputs/
│   ├── openclaw_research_workflow_sample.json      # 核心 sample：定义 user profile、环境、tasks、学习目标、硬产物 check
│   ├── openclaw_research_workflow_scenario.md      # 可选：场景说明、设计背景
│   ├── openclaw_user_thoughts.md                   # 可选：用户侧构思、偏好、补充要求
│   └── PROJECT_DIRECTORY_LAYOUT.md                 # 本目录说明
├── schemas/
│   └── openclaw_warmup_sample.schema.json          # sample json 的结构约束
├── templates/
│   ├── workspace-user-sim/                         # 初始化 user-sim workspace 的基线模板
│   └── workspace-target-a/                         # 初始化 target-a workspace 的基线模板
└── scripts/
    ├── bootstrap_agents_workspace.sh               # 可选：初始化两个 agent workspace
    ├── prepare_workload.sh                         # sample -> compiled workload -> 同步到两个 agent workspace
    ├── run_dialogue.sh                             # 使用 workspace workload 执行 warmup dialogue
    ├── eval_run.sh                                 # 汇总 run artifacts 和 workspace workload 的评估结果
    ├── run_online_server.sh                        # 服务器上一键 prepare + online dialogue + eval
    └── cleanup_dialogue_artifacts.sh               # 显式清理对话后 learning artifacts / task outputs

/data/minimax-dialogue/kashing/zxy/openclaw-workspace/
└── openclaw.json                                   # OpenClaw gateway、agents、tools、workspace 权限配置
```

如果某个 task 需要额外环境，例如论文 PDF、表格、JSON 数据、代码文件、链接清单、checker 源码，这些源文件也属于“对话训练前需要准备的源输入”。它们应该由 sample json 引用，例如：

- `tasks[*].environment.files[*].source_path`：task 需要看到或使用的输入文件。
- `tasks[*].checker.source_path`：该 task 的自定义 `check.py` 源码。
- `tasks[*].environment.tools` 或全局环境配置：该 task 可用的工具、包、命令或服务说明。

### 4.2 对话训练前自动生成的准备文件

这些文件由 compile/prepare 阶段生成。推荐使用：

```bash
cd /data/minimax-dialogue/kashing/zxy/openclaw_warmup_project

./scripts/prepare_workload.sh \
  inputs/openclaw_research_workflow_sample.json \
  runs/<run_id>
```

prepare 阶段做两件事：

- 把 sample json 编译成 `runs/<run_id>/compiled/` 下的 workload、contracts、task 环境和可选 checker。
- 把编译结果同步到 `openclaw-workspace/workspaces/user-sim/` 和 `openclaw-workspace/workspaces/target-a/`，供后续 dialogue run 使用。

编译目录中的主要文件：

```text
/data/minimax-dialogue/kashing/zxy/openclaw_warmup_project/runs/<run_id>/compiled/
├── task_contracts.json                             # 每个 task 的对话契约、目标、验收口径
├── task_packages.json                              # 每个 task 的 user/target 视角材料索引
├── user_sim_workload.md                            # user-sim 总 workload
├── target_workload.md                              # target-a 总 workload
├── user_sim/
│   └── tasks/
│       ├── <task_id>.md                            # user-sim 视角的单 task 指令
│       └── <task_id>/environment/
│           ├── manifest.json                       # 该 task 的环境清单
│           └── files/...                           # 该 task 给 user-sim 的环境文件
└── target/
    └── tasks/
        ├── <task_id>.md                            # target-a 视角的单 task 指令
        └── <task_id>/
            ├── environment/
            │   ├── manifest.json                   # 该 task 的环境清单
            │   └── files/...                       # 该 task 给 target-a 的环境文件
            ├── check.py                            # 可选：该 task 有硬产物时才生成
            ├── check_spec.json                     # 可选：check.py 使用的验收配置
            └── outputs/                            # 可选：该 task 约定的硬产物输出目录
```

同步到 workspace 后的主要文件：

```text
/data/minimax-dialogue/kashing/zxy/openclaw-workspace/workspaces/user-sim/
├── contracts/
│   ├── task_contracts.json
│   └── task_packages.json
└── workload/
    ├── user_sim_workload.md
    └── tasks/
        ├── <task_id>.md
        └── <task_id>/environment/...

/data/minimax-dialogue/kashing/zxy/openclaw-workspace/workspaces/target-a/
└── workload/
    ├── target_workload.md
    └── tasks/
        ├── <task_id>.md
        └── <task_id>/
            ├── environment/...
            ├── check.py                            # 可选
            ├── check_spec.json                     # 可选
            └── outputs/                            # 可选
```

四类 user-sim workload 文件的运行时用途：

| 文件 | 主要用途 | 具体使用步骤 |
|---|---|---|
| `contracts/task_contracts.json` | task 契约和验收口径快照，包含 warmup 和 held-out tasks。 | prepare 由 `compiler/task_contracts.py::build_task_contracts()` 生成，`cli.py::sync_workload_bundle_to_workspace()` 同步；dialogue 消息生成阶段不直接读取；eval 由 `evaluation/artifact_checker.py::check_run_artifacts()` 读取并检查 contract 数量。 |
| `contracts/task_packages.json` | runtime task plan 来源，只包含 warmup task，并展开 `target_visible` / `user_sim_private` 两个视角。 | prepare 由 `compiler/workload_compiler.py::_build_task_packages()` 生成并同步；dialogue 默认由 `cli.py::load_dialogue_plan_from_workspace()` 读取，传给 `runtime/dialogue_orchestrator.py::run_warmup_dialogue()`；eval 用它检查 package 数量和 learning artifact `should_cover`。 |
| `workload/user_sim_workload.md` | user-sim workspace 内的总 workload 说明和 task index。 | prepare 由 `compiler/workload_compiler.py::_render_user_sim_workload()` 生成并同步；当前 orchestrator 不直接读取它来生成消息，主要供 user-sim/human 查看。 |
| `workload/tasks/<task_id>.md` | 单 task 的实际指令入口；user-sim 版本是 private task package，target-a 版本是 target-visible task package。 | prepare 由 `_render_user_sim_task()` / `_render_target_task()` 生成并同步；dialogue 中 `_render_user_sim_prompt()` 要求 user-sim 先 `read` private task file，`_render_target_turn_message()` 要求 target-a 首个工具调用读 target task file；runtime/eval 都会检查 session trajectory 里是否读过该文件。 |

同步规则：

- 同名 workload、contracts、task md、task environment、checker 文件会被新的 compiled 结果覆盖。
- prepare 只负责构造训练前 workload，不负责执行对话。
- prepare 不应该清除 target-a 已经学到的 `MEMORY.md`、`notes/`、`skills/`、`policies/`、`state/`，除非显式运行清理命令。

### 4.3 对话训练后应该生成的 artifacts

这些 artifacts 是 agent 在 dialogue run 中真正学到或完成任务后写出的内容，主要写在 target agent 自己的 workspace 里。

可复用知识 artifacts：

```text
/data/minimax-dialogue/kashing/zxy/openclaw-workspace/workspaces/target-a/
├── MEMORY.md                                      # 长期偏好、稳定事实、用户工作方式
├── memory/                                       # 可选：更细粒度的长期记忆文件
├── notes/                                        # 项目地图、资料索引、研究笔记、上下文笔记
├── skills/
│   └── <skill_name>/
│       └── SKILL.md                              # 可复用操作流程、方法论、工具使用技能
├── policies/                                     # 稳定策略、主动性边界、沟通规则、研究规范
└── state/                                        # 可选：机器可读的 agent 状态、进度、索引、偏好快照
```

这类知识 artifacts 是为了后续复用，不作为每个 task 的硬性 check 目标。也就是说，任务如果只是让 target-a 学会某些偏好、流程、项目背景、政策或技能，一般不需要 `check.py`。

硬产物 artifacts：

```text
/data/minimax-dialogue/kashing/zxy/openclaw-workspace/workspaces/target-a/
└── workload/
    └── tasks/
        └── <task_id>/
            └── outputs/
                └── ...                            # 例如新表格、统计结果、报告、转换后的数据文件
```

硬产物是 task 本身要求完成的具体输出，不是长期知识。例如：

- 对一个表格做统计分析并生成新表格。
- 从输入 PDF/JSON/CSV 中抽取结构化结果。
- 生成某个任务专属报告。
- 修改或产出某个任务要求的文件。

如果 task 有硬产物，sample json 里应该给该 task 配置 `expected_outputs`，并在 compile 阶段生成该 task 的 `check.py`。dialogue run 完成这个 task 后，应立即调用对应的 `check.py` 检查，而不是等所有任务结束后统一检查。

显式清理规则：

- 对话训练后生成的学习 artifacts 默认保留，用于体现 warmup 学习效果。
- 如果要删除本轮对话生成的 artifacts，需要显式运行 `cleanup-artifacts` 或 `scripts/cleanup_dialogue_artifacts.sh`。
- 清理命令应该只清理对话后 artifacts 和 task outputs，不应该删除训练前准备的 workload、contracts、task environment。

### 4.4 对话后的运行记录 artifacts

这些文件由 warmup runtime/evaluator 生成，记录本次运行过程和评估结果。它们写在项目工程的 `runs/<run_id>/` 下，不属于 OpenClaw agent 的长期 workspace。

```text
/data/minimax-dialogue/kashing/zxy/openclaw_warmup_project/runs/<run_id>/
├── compiled/                                      # 本轮 prepare 生成的 workload 快照
├── transcript.jsonl                               # 对话逐轮记录
├── artifacts/
│   ├── client_health.json                         # OpenClaw gateway healthcheck 结果
│   ├── session_mapping.json                       # 逻辑 agent/session 到真实 OpenClaw session 的映射
│   ├── run_result.json                            # run 是否成功、失败 task、错误摘要
│   ├── prepare_result.json                        # prepare/sync 结果
│   ├── task_checks/
│   │   └── <task_id>.json                         # 可选：每个 task 的即时 check.py 结果
│   ├── skill_signals.json                         # 可选：技能/学习信号抽取结果
│   └── MEMORY.generated.md                        # 可选/兼容：旧逻辑生成的运行侧 memory 摘要
└── reports/
    ├── evaluation_report.json                     # eval 机器可读报告
    └── evaluation_report.md                       # eval 人类可读报告
```

这类运行记录 artifacts 的作用是复盘和评估一次 dialogue run：

- `transcript.jsonl` 看每个 task 的 user/target 对话过程。
- `run_result.json` 看运行是否成功、是否有失败 task。
- `task_checks/<task_id>.json` 看某个硬产物 task 的即时检查结果。
- `evaluation_report.*` 看 evaluator 汇总后的最终结果。

## 5. 当前代码的 sample 绑定点

以下文件里有与当前 `openclaw_research_workflow_sample.json` 强相关的内容。更换 sample json 时，需要优先检查这些位置。

| 文件 | 绑定程度 | 说明 |
| --- | --- | --- |
| `src/openclaw_warmup/compiler/workload_compiler.py` | 高 | `WARMUP_TASK_ENVIRONMENT_DEFAULTS` 硬编码了 `W1_preference_memory`、`W2_environment_orientation`、`W3_skill_bootstrap`、`W4_proactive_policy` 的默认环境引用。新 sample 若 task_id 不同，应该在 sample task 中显式提供 `environment_refs`，或把这段改成完全 sample-driven。 |
| `src/openclaw_warmup/compiler/workload_compiler.py` | 中 | `_artifact_subset_for_task()` 里有 `W1/W2/W3/W4` fallback 分支。新 sample 应显式提供 `learning_artifacts`，避免依赖这套旧 fallback。 |
| `src/openclaw_warmup/compiler/workload_compiler.py` | 中 | `_resolve_environment_ref()` 只支持当前 schema 的固定 ref，例如 `workspace_files:<path>`、`paper_library:visible`、`repo_snapshot`、`calendar_events`、`inbox_messages:redacted`。新 sample 如需新环境类型，要扩展 ref 解析，或使用 `tasks[*].environment.files` 显式挂载。 |
| `scripts/*.sh`、`configs/experiment.default.yaml`、`README.md` | 低 | 这些地方默认指向 `inputs/openclaw_research_workflow_sample.json`，只是示例默认值；运行时传入新的 sample 路径即可覆盖。 |
| `tests/*.py` | 测试专用 | 测试中大量断言当前 sample 的 task id、artifact path、skill 名称。它们不影响 runtime，但如果要验证“任意 sample 可用”，需要新增更通用的 synthetic sample 测试。 |

泛化原则：

- 新 sample 的每个 warmup task 都应显式写 `environment_refs`、`learning_artifacts`、`expected_outputs`。
- 不要让 runner、user-sim prompt 或 evaluator 依赖固定的 W1-W4 语义。
- task 专属资料优先放在 `tasks[*].environment.files`，由 compiler materialize 到 `workload/tasks/<task_id>/environment/files/`。
- evaluator 应读取 sample/compiled workload 中的 `should_cover` 和 session 轨迹，而不是写死具体 artifact 名或关键词。
