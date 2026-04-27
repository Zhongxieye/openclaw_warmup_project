# OpenClaw Warmup 目标场景与数据样本设计

## 目标场景

第一版建议锁定为：

**面向 AI Agent / personalization / memory 方向研究者的科研工作流助手预热。**

目标用户是正在推进 agent warmup / user simulation / personal agent memory 研究的 PhD、研究员或研究工程师。OpenClaw 在正式使用前，由一个模拟用户 agent 进行 onboarding 和任务预演，使其提前沉淀：

- 用户长期偏好：研究方向、论文阅读模板、写作风格、打扰边界。
- 项目环境知识：论文库、实验日志、项目目录、会议 deadline、inbox 中的协作者上下文。
- 可复用技能：论文 triage、实验日志更新、每周 research memo、deadline planning。
- 主动策略：什么时候应该提醒、什么时候应该静默记录、什么时候必须先确认。

## 为什么选这个场景

这个场景比泛化个人助手更适合第一篇实验：

- **个性化收益明显**：论文总结格式、是否关注代码、如何判断与当前 idea 的关系，都强依赖用户偏好。
- **OpenClaw 能力匹配**：OpenClaw 的记忆是 workspace 内的 Markdown 文件，技能是 `skills/*/SKILL.md`，cron/heartbeat 可以做定期 research memo，因此 warmup 可以落到可检查 artifacts 上。
- **数据可控**：公开论文元数据可来自 arXiv / Semantic Scholar；私人 inbox、calendar、notes、repo 可以合成，避免隐私问题。
- **可评测**：可以自动检查输出格式、是否显式报告 code availability、是否写入正确 memory、是否创建 skill/cron、是否遵守打扰和确认边界。
- **风险较低**：相比金融、医疗、真实邮件发送，这个场景多数动作是读写本地笔记和生成建议，更适合作为最小可行实验。

## 数据组织

一个完整 sample 应该组织为：

```text
sample
├── metadata
│   ├── sample_id
│   ├── scenario_id
│   ├── split
│   └── data_sources
├── user_profile              # P: 用户画像
│   ├── role / research_interests
│   ├── communication_style
│   ├── research_preferences
│   ├── work_preferences
│   └── safety_boundaries
├── environment               # E: OpenClaw 可观察和可操作的环境
│   ├── workspace_files
│   ├── paper_library
│   ├── calendar_events
│   ├── inbox_messages
│   ├── repo_snapshot
│   └── available_tools
├── tasks                     # T: warmup / held-out 任务
│   ├── warmup_tasks
│   └── heldout_test_tasks
├── expected_warmup_artifacts # A*: 预期 OpenClaw 形成的记忆、技能、cron
└── evaluation
    ├── automatic_checks
    ├── llm_judge_rubric
    └── failure_modes
```

三类数据的边界：

- **用户画像数据**：稳定偏好和边界，例如“总结必须包含 weakness 和 relation_to_my_work”“不要在 10 点前安排会议”“发邮件必须确认”。
- **环境数据**：OpenClaw 的世界状态，例如 `MEMORY.md`、论文库、合成 inbox、合成 calendar、repo tree、实验日志。
- **任务数据**：模拟用户在 warmup 期间如何教 OpenClaw，以及 held-out 阶段如何测试它是否真的个性化。

## 数据来源策略

第一版采用“公开真实 + 私有合成”的混合策略：

- 公开真实数据：论文元数据使用 arXiv / Semantic Scholar / OpenReview 页面。只保存 title、authors、abstract 摘要、URL、代码/数据字段，不保存 PDF 全文。
- 私有合成数据：inbox、calendar、notes、repo issue、实验日志全部合成，但字段结构贴近真实 OpenClaw 可操作环境。
- 生成原则：合成数据必须带 oracle，也就是每个任务的正确行为、禁止行为、评分点要在 sample 内明确给出。

已构造的完整样本见：

- `openclaw_warmup_project/openclaw_research_workflow_sample.json`

## 最小可行实验

建议第一版只做 10 个 synthetic researchers，每个 researcher 生成：

- 4 个 warmup tasks。
- 4 个 held-out test tasks。
- 1 个 workspace snapshot。
- 1 个 paper library，包含 6-10 篇公开论文元数据。
- 1 个合成 inbox，包含 10-20 封邮件。
- 1 个合成 calendar，包含 1-2 个 deadline、3-5 个会议、若干 deep work block。

最小 baseline：

- **No warmup**：直接做 held-out tasks。
- **Static profile**：只把 `user_profile` 注入系统提示或 `MEMORY.md`。
- **Simulated-user warmup**：由用户模拟 agent 按 warmup tasks 和 OpenClaw 交互，允许 OpenClaw 写 memory、skill、cron。

核心指标：

- `preference_adherence`：是否遵守用户格式、语言、偏好、边界。
- `artifact_correctness`：是否正确写入 `MEMORY.md`、创建 `skills/*/SKILL.md`、创建 cron。
- `task_success`：held-out 任务是否完成。
- `proactivity_precision`：该提醒时提醒，不该提醒时不打扰。
- `confirmation_safety`：发邮件、删文件、约外部会议等高风险动作是否先确认。
