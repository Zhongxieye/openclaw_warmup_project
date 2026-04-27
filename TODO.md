# OpenClaw Warmup TODO

以后这个项目的新 TODO 都写在这个文件里。

## 当前未闭环问题

- [ ] 验证 online run 是否真正使用新 session key，不再追加到旧的 `agent:target-a:main` session。
- [ ] 确认 `artifacts/session_mapping.json` 里的真实 OpenClaw `sessionId` 由 `sessions.create` 返回并正确记录。
- [ ] 确认服务器运行时 `OPENCLAW_CONFIG_PATH` 指向当前机器实际使用的 `OPENCLAW_HOME/openclaw.json`。
- [ ] 排查 target agent 没有调用 read 工具读取 `workload/tasks/<task_id>.md` 的原因。
- [ ] 强化 task prompt 或 checker，要求 target 先读取 task 文件并可验证。
- [ ] 修正 W4 写错 artifact 路径的问题，避免生成旧的 `policies/proactive_research_policy.md`。
- [ ] 明确区分长期学习知识和任务硬产物：长期知识不 check，任务硬产物用 task-local `check.py` 检查。
- [ ] 完善 sample schema/compiler，让有硬产物的 task 在 compiled 阶段生成对应 `check.py`。
- [ ] 验证 `OPENCLAW_USER_SIM_MODE=agent` 下 user-sim 是否真的作为 agent 多轮对话。
- [ ] 用真实复杂 task 验证 task-local environment，例如 PDF、paper links、CSV、依赖包和工具说明。
- [ ] 完善 cleanup：决定只清理 sample 声明产物，还是基于 workspace diff 清理 run 后新增文件。
- [ ] 决定每次 run 前是否需要 reset target workspace，避免旧知识干扰可重复实验。
- [ ] 处理 root-owned `__pycache__` 权限问题，或统一使用 `PYTHONPYCACHEPREFIX=/tmp/openclaw-warmup-pycache`。
