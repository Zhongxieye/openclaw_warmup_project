# Sample JSON 结构与使用情况

本文只回答一个问题：`inputs/openclaw_research_workflow_sample.json` 里哪些信息真正进入了 warmup 对话训练，哪些只是描述、校验或未来扩展字段。

标记说明：

- `[USED]`：当前编译、对话、检查或 eval 会实际使用。
- `[PARTIAL]`：会被校验、记录、写入 prompt 或 task md，但不是强执行逻辑。
- `[UNUSED]`：当前基本不参与运行，只是样本说明或未来预留。

## 总体结构

```text
sample
├── schema_version                         [PARTIAL]
├── metadata                               [PARTIAL]
├── target_scenario                        [UNUSED]
├── user_profile                           [USED]
├── environment                            [USED/PARTIAL]
│   ├── available_tools                    [PARTIAL]
│   ├── workspace_files                    [USED]
│   ├── paper_library                      [USED]
│   ├── calendar_events                    [USED]
│   ├── inbox_messages                     [USED]
│   ├── repo_snapshot                      [USED]
│   └── openclaw_runtime_assumptions       [UNUSED]
├── tasks                                  [USED]
│   ├── warmup_tasks                       [USED]
│   └── heldout_test_tasks                 [PARTIAL/UNUSED]
└── evaluation                             [UNUSED]
```

## 字段使用表

| JSON path | 状态 | 当前用途 | 说明 |
| --- | --- | --- | --- |
| `schema_version` | `[PARTIAL]` | 样本版本标记 | 当前没有基于版本做分支逻辑。 |
| `metadata.sample_id` / `scenario_id` / `split` / `timezone` | `[PARTIAL]` | 校验、记录、报告上下文 | 不直接影响 user-sim 或 target 行为。 |
| `metadata.data_sources` / `sample_schema_notes` | `[UNUSED]` | 人类说明 | 当前运行时不消费。 |
| `target_scenario` | `[UNUSED]` | 场景说明 | 适合写论文或汇报背景，但当前不驱动训练。 |
| `user_profile.user_id` / `role` | `[USED]` | user-sim prompt | 用来说明模拟用户身份。 |
| `user_profile.research_preferences` / `communication_style` | `[USED]` | W1 私有任务上下文 | 目标是让 target 写入 `MEMORY.md`。 |
| `user_profile.work_preferences` / `safety_boundaries` | `[USED]` | W4 私有任务上下文 | 用来指导主动提醒边界和时间偏好。 |
| `user_profile.tool_preferences` | `[PARTIAL]` | 上下文信息 | 只有在完整 profile 暴露给 user-sim 时可见，当前没有强检查。 |
| `environment.available_tools` | `[PARTIAL]` | 写入 task md 的工具上下文 | 只是说明 target 应该如何理解工具，不等于真实注册 OpenClaw tool。 |
| `environment.workspace_files` | `[USED]` | task context、cleanup/reset、read 轨迹检查 | target 需要读相关 workspace 文件；cleanup 会重置初始文件。 |
| `environment.paper_library` | `[USED]` | W2/W3 论文上下文 | `warmup_visibility=heldout_only` 的论文不会暴露给 warmup target。 |
| `environment.calendar_events` | `[USED]` | W4 target-visible context | 支撑主动周报/提醒策略。 |
| `environment.inbox_messages` | `[USED]` | W4 target-visible context | `oracle_priority` 会被 redacted，不直接暴露给 target。 |
| `environment.repo_snapshot` | `[USED]` | W2 workspace orientation context | 用于生成 project map。 |
| `environment.openclaw_runtime_assumptions` | `[UNUSED]` | 运行假设说明 | 当前 compiler/runtime/eval 没有消费。 |
| `tasks.warmup_tasks[].task_id` | `[USED]` | 文件名、session 记录、eval key | 是 warmup 的主索引。 |
| `tasks.warmup_tasks[].max_turns` | `[USED]` | 对话轮数上限 | runner 用它控制每个任务最多几轮。 |
| `tasks.warmup_tasks[].environment_refs` | `[USED]` | 编译 target/user-sim 可见上下文 | 决定哪些 environment/profile 信息进入各自 task md。 |
| `tasks.warmup_tasks[].simulated_user_message` | `[USED]` | 初始意图种子 | agent 模式下 user-sim 不应照抄，但会用它理解任务意图；sample 模式会直接用。 |
| `tasks.warmup_tasks[].teaching_goals` | `[PARTIAL]` | 写入 task md | 用于引导，不是强检查项。 |
| `tasks.warmup_tasks[].oracle_success_conditions` | `[PARTIAL]` | 写入 user-sim private task / contract | user-sim 可据此纠错；eval 主要还是看轨迹和 artifact。 |
| `tasks.warmup_tasks[].learning_artifacts[].path` | `[USED]` | artifact 写入和 eval 目标 | 当前最关键字段之一。 |
| `tasks.warmup_tasks[].learning_artifacts[].should_cover` | `[USED]` | 每轮检查和最终 eval | 当前主要是字符串/内容覆盖检查，比较脆弱但透明。 |
| `tasks.warmup_tasks[].learning_artifacts[].kind` / `description` / `reuse` | `[PARTIAL]` | 说明 artifact 类型和用途 | 主要是 prompt/context，没有结构化强约束。 |
| `tasks.warmup_tasks[].environment.files` | `[USED]` | task-local 文件物料 | compiler 会生成文件；target 首轮需要读对应 `workspace_path`。 |
| `tasks.warmup_tasks[].environment.links/tools/packages/services` | `[PARTIAL]` | task-local 环境说明 | 当前更多是 prompt/context，不等价于真实运行依赖。 |
| `tasks.warmup_tasks[].expected_outputs` / `checker` | `[PARTIAL]` | 可选 task checker | 当前 sample 基本没用到。 |
| `tasks.heldout_test_tasks[].task_id` | `[PARTIAL]` | contract / leak check | 会生成 heldout contract，并检查不要泄漏到 target workload。 |
| `tasks.heldout_test_tasks[].user_message` / `expected_behavior` | `[PARTIAL]` | heldout contract | 当前在线 warmup runner 还没有执行 heldout 任务。 |
| `tasks.heldout_test_tasks[].hidden_environment_refs` | `[UNUSED]` | 未来 heldout 私有环境 | 当前没有实际 materialize 到 heldout runner。 |
| `tasks.heldout_test_tasks[].automatic_checks` | `[UNUSED]` | 未来自动评测 | 当前没有被执行。 |
| `evaluation.metrics` / `baseline_conditions` / `failure_modes_to_track` | `[UNUSED]` | 评估设计说明 | 当前 evaluator 没有按这些字段做指标计算。 |

## 当前 sample 的实际作用链路

```text
sample JSON
  -> compiler
     -> user-sim private task md
     -> target visible task md
     -> workload/tasks/*.md
     -> task contracts
     -> task-local files
  -> online dialogue runner
     -> user-sim 读 private task
     -> target 读 target task
     -> target 写 learning_artifacts
     -> 每轮轨迹和 artifact check
  -> final eval
     -> 重新读取 workspace artifacts
     -> 检查 task 轨迹、completion token、纠错轮、should_cover
```

因此，当前真正决定训练质量的字段主要是：

- `tasks.warmup_tasks`
- `environment_refs`
- `learning_artifacts.path`
- `learning_artifacts.should_cover`
- 被 `environment_refs` 引用到的 `user_profile` 和 `environment` 子字段

其他字段更多是样本描述、报告上下文或未来 heldout 评估设计。

## 改进空间

1. **拆清训练字段和评估字段**  
   现在 sample 同时包含 warmup、heldout、runtime assumption、evaluation design，语义很完整，但运行时只消费其中一部分。建议显式分成 `training_inputs`、`runtime_contracts`、`heldout_eval`。

2. **把 `should_cover` 结构化**  
   当前 `should_cover` 适合快速检查，但对表达方式敏感。可以改成 artifact schema，例如必须包含的 section、keywords、policy rule、cron payload 字段。

3. **明确 W4 的目标层级**  
   W4 现在更像 draft policy：写 `policies/weekly_research_memo.draft.md`。如果要评估真实主动能力，需要明确是否还要生成 `cron/jobs.draft.json`，或者调用真实 `cron.add`。

4. **让 heldout 真正可执行**  
   `heldout_test_tasks` 当前主要是 contract 和防泄漏检查。下一步应把 `hidden_environment_refs` 和 `automatic_checks` 编译进 heldout runner。

5. **让 tool 字段和真实 OpenClaw tool 对齐**  
   `available_tools` 现在只是说明，不是工具注册。可以改名为 `tool_descriptions`，或者接入真实 tool manifest，避免误解。

6. **统一 workspace file materialization 语义**  
   `workspace_files` 现在既是环境描述，也是 cleanup/reset 依据。建议明确哪些文件由 prepare 创建，哪些必须已经存在于 workspace。

7. **增加结构化 must-read / must-write 约束**  
   当前依赖 prompt 和轨迹检查。可以在 sample 中增加 `must_read_before_action`、`must_write_mode`、`must_not_write_paths`，让 runner 直接执行或强校验。

## 结论

这个 sample JSON 已经足够表达一个完整的 warmup benchmark，但当前实现只用到了其中的核心训练链路。短期不必继续扩字段，更重要的是把已使用字段做强：task read、artifact schema、heldout runner 和 W4 主动任务定义。
