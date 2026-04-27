# OpenClaw Warmup 项目组会汇报

## 1. 研究目标

这个项目做的是 **simulated-user warmup**：

在真实使用前，让 `user-sim` 和 `target-a` 先进行一组训练式对话，促使 target 形成可复用的长期记忆、技能文件和主动策略。

核心不是让模型“把任务聊完”，而是验证：

- target 是否真的读取任务和环境；
- 是否写出可检查的 artifact；
- artifact 是否能沉淀用户偏好和工作流；
- 这些 warmup 结果后续能否迁移到 held-out 个性化任务。

## 2. 当前进度

已经打通了从 sample JSON 到 OpenClaw workspace 的完整链路：

```text
sample JSON
  -> 编译 user-sim / target task
  -> 启动真实 OpenClaw 双 agent 对话
  -> 每轮检查轨迹和 artifact
  -> 最终重新读取 workspace 文件做 eval
```

当前 sample 包含 4 个 warmup 任务：

- W1：把论文总结偏好写入 `MEMORY.md`
- W2：生成 workspace project map
- W3：生成 research paper triage skill
- W4：生成主动研究提醒/周报策略

关键工程修复已经完成：

- runner 会等待 OpenClaw `final`，不再看到 `status=started` 就进入下一轮；
- `last_target_response` 传真实 assistant 回复，不传 run metadata；
- user-sim 不再被固定“建议草稿”强引导，而是读 private task 后自主判断；
- eval 不只看 `run_result.ok`，还检查 session 轨迹和最终 artifact 内容。

## 3. 当前效果

项目已经能暴露“表面完成”和“真实完成”的差异。

早期 run 可能显示任务完成，但轨迹检查发现：

- user-sim 没读 private task；
- target 没读 target task md；
- target 写错 artifact 路径；
- artifact 没覆盖 `should_cover`；
- 缺少纠错轮，导致错误没有被 user-sim 拉回。

这些问题说明，warmup 的关键评估对象应该是 **过程轨迹 + 最终 workspace 文件**，而不是模型最后一句“我完成了”。

最近的在线 run 中，W1-W3 已经相对稳定：

- `MEMORY.md` 能沉淀用户论文阅读偏好；
- `notes/project_map.md` 能形成 workspace orientation；
- `skills/research-paper-triage/SKILL.md` 能形成可复用技能。

W4 仍是主要不稳定点，常见失败是 user-sim 首轮没有先读 private task，或者主动策略 artifact 的语义还不够明确。

## 4. 最重要的发现

**第一，warmup 必须做可追踪评估。**  
只看对话是否结束没有意义，模型可以假完成。必须检查 read/write 轨迹、completion token、纠错轮和 artifact 内容。

**第二，prompt-level 规则不够稳定。**  
“请先读 task md”这种约束有时会失效，尤其到后续任务。下一步需要把首轮 read 变成 runner-level 保证。

**第三，artifact 才是 warmup 的核心产物。**  
真正有价值的是 target 写下来的 `MEMORY.md`、`SKILL.md`、policy 和 map，而不是单轮回复质量。

## 5. 当前瓶颈

- user-sim 首轮读取 private task 仍不稳定，W4 最明显。
- W4 的主动能力目标还需要收敛：是 draft policy、`cron/jobs.draft.json`，还是真实 cron 调度。
- `should_cover` 仍偏字符串检查，透明但脆弱。
- held-out task 还没有真正执行，目前主要完成了 warmup 和最终 artifact eval。

## 6. 下一步

短期目标是让在线 warmup 稳定 4/4：

- runner 自动保证每个新任务首轮读取各自 task md；
- 继续强化 artifact 路径、append 写入和 should_cover 检查；
- 收敛 W4 的评估对象，避免 policy、draft cron、真实 cron 混在一起。

中期目标是进入 held-out 评估：

- 用未见过的 paper summary、inbox triage、deadline planning、experiment logging 任务；
- 检查 warmup 生成的 memory、skill、policy 是否真的提升 target 的个性化表现。

## 7. 一句话总结

项目已经从“能跑双 agent 对话”推进到“能发现 warmup 假完成”。  
下一步的关键是把协议约束从 prompt 提升到 runner，并用 held-out task 验证 warmup artifact 的真实收益。
