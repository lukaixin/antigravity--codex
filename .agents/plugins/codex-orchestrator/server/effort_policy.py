"""Deterministic, explainable reasoning-effort recommendation for Astra tasks."""
from __future__ import annotations

import re


LEVELS = {
    "simple": ("medium", "任务范围小且边界清楚"),
    "standard": ("high", "常规工程任务，需要实现并验证"),
    "complex": ("xhigh", "任务包含多个相互影响的工程约束"),
    "architecture": ("max", "涉及关键架构或数据安全，需要系统推演"),
    "creative": ("ultra", "高质量创意工程需要兼顾审美、实现与性能"),
    "long_running": ("persistent", "用户明确要求长时间自主持续推进"),
}
TASK_LEVELS = frozenset({"auto", *LEVELS})


def _contains(text: str, phrases: tuple[str, ...]) -> bool:
    return any(phrase in text for phrase in phrases)


def _hits(text: str, phrases: tuple[str, ...]) -> int:
    return sum(phrase in text for phrase in phrases)


def recommend(prompt: str, task_level: str = "auto") -> tuple[str, str]:
    """Return ``(effort, Chinese reason)`` without network or model calls.

    ``task_level`` is the reliable caller decision. ``auto`` is a conservative
    fallback which looks for combinations describing the actual goal. Long
    prompts, test boilerplate and generic quality words do not raise effort by
    themselves.
    """
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")
    if task_level not in TASK_LEVELS:
        raise ValueError(f"task_level must be one of {sorted(TASK_LEVELS)}")
    if task_level != "auto":
        return LEVELS[task_level]

    text = re.sub(r"\s+", " ", prompt.casefold()).strip()

    creative_medium = (
        "html 动画", "html动画", "动画 html", "html 作品", "日系动画",
        "canvas", "webgl", "three.js", "threejs",
        "shader", "着色器", "procedural animation", "生成式动画",
    )
    creative_high = (
        "电影质感", "电影级", "cinematic", "高质量动画", "艺术总监",
        "无缝循环", "60 fps", "60fps", "关键帧", "分镜", "视差",
        "光影", "粒子系统", "真实帧率", "高分辨率动画",
    )
    # Creative engineering earns Ultra only when a substantial rendering goal
    # is paired with several quality/animation constraints. A CSS micro-effect
    # or a long generic specification therefore stays below Ultra.
    if _hits(text, creative_medium) >= 1 and _hits(text, creative_high) >= 2:
        return LEVELS["creative"]

    algorithm_core = (
        "复杂算法", "算法设计", "algorithm design", "复杂优化", "优化算法",
        "路径规划", "ranking algorithm", "调度算法", "约束求解",
    )
    algorithm_quality = (
        "性能目标", "性能预算", "真实数据", "基准测试", "benchmark", "p95",
        "吞吐", "latency", "最优解", "近似比", "复杂度分析", "大规模",
    )
    if _hits(text, algorithm_core) >= 1 and _hits(text, algorithm_quality) >= 1:
        return ("ultra", "复杂算法包含明确的真实性能或优化目标")

    architecture_core = (
        "架构重构", "核心架构", "系统架构", "architecture redesign",
        "architectural refactor", "database migration", "数据库迁移",
        "数据迁移", "schema migration", "权限模型", "授权模型",
    )
    architecture_risk = (
        "不能丢失", "不丢失历史", "零数据丢失", "不能破坏既有数据",
        "向后兼容", "backward compat", "zero data loss", "审计记录",
        "事务一致性", "回滚方案", "权限", "authorization", "authentication",
    )
    architecture_breadth = (
        "前端", "后端", "数据库", "frontend", "backend", "database",
        "跨模块", "多个服务", "distributed", "分布式",
    )
    strong_architecture = (
        "架构重构", "核心架构", "architecture redesign", "architectural refactor",
    )
    if (_hits(text, strong_architecture) >= 1
            or _hits(text, architecture_core) >= 2
            or (_hits(text, architecture_core) >= 1
                and _hits(text, architecture_risk) >= 1
                and _hits(text, architecture_breadth) >= 2)):
        return LEVELS["architecture"]

    complex_signals = (
        "跨模块", "并发", "concurrency", "竞态", "race condition", "死锁",
        "性能优化", "performance optimization", "复杂算法", "algorithm",
        "迁移", "migration", "兼容旧版本", "多阶段", "端到端",
        "前后端联动", "多个模块", "多模块", "worktree", "swarm",
    )
    if _hits(text, complex_signals) >= 2:
        return LEVELS["complex"]

    simple_signals = (
        "改文案", "修改文案", "修正错别字", "typo", "rename one",
        "只改一行", "one-line", "颜色微调", "css 按钮动效", "css button",
        "简单查询", "解释这段", "read only", "只读检查",
    )
    broad_engineering = (
        "实现", "开发", "修复", "重构", "测试", "build", "implement",
        "fix", "refactor", "api", "组件", "功能", "页面", "脚本",
    )
    if _contains(text, simple_signals) and _hits(text, complex_signals + architecture_core) == 0:
        return LEVELS["simple"]
    if _contains(text, broad_engineering):
        return LEVELS["standard"]
    return LEVELS["simple"]
