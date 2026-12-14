# 协作套件工作区

按工作区插件中的 [.agents/plugins/codex-orchestrator/rules/AGENTS.md](.agents/plugins/codex-orchestrator/rules/AGENTS.md) 分工。优先服从用户明确的执行者选择。插件安装在业务项目之外，独立 Codex 使用方式保持不变。

本仓库专用于维护插件。发布时只提交源码、说明和复现测试，严禁提交任务日志、个人项目知识、浏览器截图和本机配置。不得从本目录再向业务项目复制整套规则或同名插件。

## 本仓库派单与复核

- 普通改动自行完成。未指定执行者的复杂工程先用 `ask_question` 让用户选；当前任务明确选单个 Astra 就直接派单。开发本插件时确保命令指向正确的版本，避免重复启动全局和工作区两个同名服务。
- 用 `codex_wait` 等待。只在 `has_new_progress` 为真且有实质变化时更新，持续 90 秒没有进展时检查 `codex_status` 并提醒，不要自行重复派单。
- 对照 `git_diff_excerpt`、`untracked_files` 和真实命令核实范围。摘要截断时直接读相关文件。工程通过后再做实际桌面复测。返工使用原 `session_id`，最多两轮。
- 仓库带有可选写保护 Hook，默认允许 Gemini 直接实现。如果用户已设置 `ENFORCE_ORCHESTRATOR_STRICT=1` 或 `.codex/strict_mode.lock`，遵守对应写入边界，不擅自关闭。
