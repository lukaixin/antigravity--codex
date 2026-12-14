"""Focused tests for deterministic Astra effort recommendations."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from effort_policy import LEVELS, recommend


class TestEffortPolicy(unittest.TestCase):
    def test_explicit_levels_are_stable(self):
        expected = {
            "simple": "medium", "standard": "high", "complex": "xhigh",
            "architecture": "max", "creative": "ultra", "long_running": "persistent",
        }
        for level, effort in expected.items():
            with self.subTest(level=level):
                self.assertEqual(recommend("任意有效任务", level)[0], effort)
                self.assertTrue(recommend("任意有效任务", level)[1])

    def test_high_end_animation_is_ultra(self):
        prompt = (
            "创作电影质感的 HTML 动画，使用 Canvas 与 WebGL；包含艺术总监分镜、"
            "统一光影、60 FPS 实测和 90 秒无缝循环。"
        )
        self.assertEqual(recommend(prompt)[0], "ultra")

    def test_small_animation_does_not_overallocate(self):
        self.assertEqual(recommend("只做一个 CSS 按钮动效，改一个文件"), LEVELS["simple"])

    def test_critical_migration_is_max(self):
        prompt = "核心架构重构，统一前端、后端和数据库权限模型，数据库迁移不能丢失历史。"
        self.assertEqual(recommend(prompt)[0], "max")

    def test_multifactor_engineering_is_xhigh(self):
        self.assertEqual(recommend("跨模块重构并处理并发竞态和兼容旧版本"), LEVELS["complex"])

    def test_regular_implementation_is_high(self):
        self.assertEqual(recommend("实现订单导出功能并补充单元测试"), LEVELS["standard"])

    def test_long_prompt_boilerplate_does_not_raise_effort(self):
        prompt = ("请修改文案并运行测试。必须报告实际结果、遵守规范、不要提交。" * 80)
        self.assertEqual(recommend(prompt)[0], "medium")

    def test_persistent_requires_explicit_long_running_intent(self):
        self.assertNotEqual(recommend("持续集成测试并修复一个 API"), LEVELS["long_running"])
        self.assertNotEqual(recommend("请连续运行数天，长时间自主完成该专项")[0], "persistent")
        self.assertNotEqual(recommend("不需要长期自主运行，示例里写着 persistent mode")[0], "persistent")
        self.assertEqual(recommend("任意任务", "long_running")[0], "persistent")

    def test_complex_algorithm_with_real_target_is_ultra(self):
        self.assertEqual(recommend("设计复杂算法处理大规模路径规划，并用基准测试验证性能目标")[0], "ultra")

    def test_explicit_architecture_redesign_is_max(self):
        self.assertEqual(recommend("重做核心架构，先输出清晰边界和迁移计划")[0], "max")

    def test_english_prompts(self):
        self.assertEqual(
            recommend("Architectural refactor with database migration, frontend, backend, and zero data loss")[0],
            "max",
        )
        self.assertEqual(recommend("Fix a typo and run the test")[0], "medium")

    def test_invalid_inputs(self):
        for prompt in ("", "  ", None):
            with self.subTest(prompt=prompt), self.assertRaises(ValueError):
                recommend(prompt)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            recommend("任务", "ultra")


if __name__ == "__main__":
    unittest.main()
