"""AI 工作流生成功能的单元测试。

覆盖：AI 生成成功、JSON 解析失败重试、schema 验证失败重试、
全部失败、网络异常、认证错误、输入验证等场景。
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from rich.console import Console

from novaforge.utils.workflow_generator import (
    WorkflowGenerator,
    _build_ai_retry_prompt,
    _build_ai_user_prompt,
    _GeneratorMode,
)

# ---------- 测试数据工厂 ----------


def _make_valid_workflow_data() -> dict:
    """创建一份有效的工作流 dict（v2.0 格式）。"""
    return {
        "schema_version": "2.0",
        "metadata": {
            "id": "ai-test-workflow",
            "name": "AI 生成测试工作流",
            "description": "用于测试 AI 生成的工作流",
            "version": "2.0.0",
        },
        "roles": {
            "proposer_a": {
                "system_prompt": "你是提案者 A。",
                "temperature": 0.8,
                "max_tokens": 4096,
            },
            "proposer_b": {
                "system_prompt": "你是提案者 B。",
                "temperature": 0.7,
                "max_tokens": 4096,
            },
            "critic_a": {
                "system_prompt": "你是审查者 A。",
                "temperature": 0.5,
                "max_tokens": 4096,
            },
            "critic_b": {
                "system_prompt": "你是审查者 B。",
                "temperature": 0.5,
                "max_tokens": 4096,
            },
            "writer": {
                "system_prompt": "你是撰稿者。",
                "temperature": 0.6,
                "max_tokens": 4096,
            },
        },
        "stages": {
            "proposal": {
                "proposer_a_instruction": "请为{topic}撰写{doc_type}提案（视角 A）。",
                "proposer_b_instruction": "请为{topic}撰写{doc_type}提案（视角 B）。",
            },
            "review": {
                "instruction": "请审查提案。{proposal_a} {proposal_b}",
            },
            "draft": {
                "instruction": "请综合撰写{doc_type}初稿。{latest_reviews}",
            },
            "debate": {
                "instruction": "请对{doc_type}草稿辩论。",
            },
            "rewrite": {
                "instruction": "辩论意见：{latest_debate}\n请修改{doc_type}。",
            },
        },
    }


def _mock_openai_client() -> MagicMock:
    """创建 mock OpenAI client。"""
    client = MagicMock()
    return client


# ---------- TestAiGenerate ----------


class TestAiGenerate:
    """AI 生成工作流的核心逻辑测试。"""

    def test_ai_generate_success_first_attempt(self) -> None:
        """成功生成：首次尝试成功。"""
        console = Console()
        openai_client = _mock_openai_client()

        # Mock API 返回有效 JSON
        valid_data = _make_valid_workflow_data()
        response_mock = MagicMock()
        response_mock.choices[0].message.content = json.dumps(valid_data)
        openai_client.chat.completions.create.return_value = response_mock

        generator = WorkflowGenerator(console=console, openai_client=openai_client)
        result = generator._step1b_ai_generate("我需要一个法律合同审查工作流")

        assert result is not None
        assert result["metadata"]["id"] == "ai-test-workflow"
        openai_client.chat.completions.create.assert_called_once()

    def test_ai_generate_retry_on_json_error(self) -> None:
        """JSON 解析失败重试成功。"""
        console = Console()
        openai_client = _mock_openai_client()

        # 第一次返回非法 JSON，第二次返回有效 JSON
        valid_data = _make_valid_workflow_data()
        responses = [
            MagicMock(choices=[MagicMock(message=MagicMock(content="not a json"))]),
            MagicMock(choices=[MagicMock(message=MagicMock(content=json.dumps(valid_data)))]),
        ]
        openai_client.chat.completions.create.side_effect = responses

        generator = WorkflowGenerator(console=console, openai_client=openai_client)
        result = generator._step1b_ai_generate("我需要一个工作流")

        assert result is not None
        assert result["metadata"]["id"] == "ai-test-workflow"
        assert openai_client.chat.completions.create.call_count == 2

    def test_ai_generate_retry_on_schema_error(self) -> None:
        """schema 验证失败重试成功。"""
        console = Console()
        openai_client = _mock_openai_client()

        # 第一次返回缺少必填字段，第二次返回有效 JSON
        invalid_data = {"metadata": {"id": "test"}}  # 缺少 schema_version 等
        valid_data = _make_valid_workflow_data()

        responses = [
            MagicMock(choices=[MagicMock(message=MagicMock(content=json.dumps(invalid_data)))]),
            MagicMock(choices=[MagicMock(message=MagicMock(content=json.dumps(valid_data)))]),
        ]
        openai_client.chat.completions.create.side_effect = responses

        generator = WorkflowGenerator(console=console, openai_client=openai_client)
        result = generator._step1b_ai_generate("我需要一个工作流")

        assert result is not None
        assert result["metadata"]["id"] == "ai-test-workflow"
        assert openai_client.chat.completions.create.call_count == 2

    def test_ai_generate_fail_all_retries(self) -> None:
        """全部重试失败返回 None。"""
        console = Console()
        openai_client = _mock_openai_client()

        # 所有尝试都返回非法 JSON
        responses = [
            MagicMock(choices=[MagicMock(message=MagicMock(content="invalid"))]),
            MagicMock(choices=[MagicMock(message=MagicMock(content="invalid"))]),
        ]
        openai_client.chat.completions.create.side_effect = responses

        generator = WorkflowGenerator(console=console, openai_client=openai_client)
        result = generator._step1b_ai_generate("我需要一个工作流")

        assert result is None
        assert openai_client.chat.completions.create.call_count == 2

    def test_ai_generate_network_error_retry(self) -> None:
        """网络错误重试后失败。"""
        console = Console()
        openai_client = _mock_openai_client()

        # 两次尝试都抛出网络异常
        openai_client.chat.completions.create.side_effect = Exception("Network error")

        generator = WorkflowGenerator(console=console, openai_client=openai_client)
        result = generator._step1b_ai_generate("我需要一个工作流")

        assert result is None
        assert openai_client.chat.completions.create.call_count == 2

    def test_ai_generate_authentication_error_no_retry(self) -> None:
        """认证错误不重试，立即返回 None。"""
        console = Console()
        openai_client = _mock_openai_client()

        # 第一次抛出认证异常，不应该重试
        openai_client.chat.completions.create.side_effect = Exception(
            "Authentication failed: invalid api_key"
        )

        generator = WorkflowGenerator(console=console, openai_client=openai_client)
        result = generator._step1b_ai_generate("我需要一个工作流")

        assert result is None
        # 应该只调用一次（不重试）
        assert openai_client.chat.completions.create.call_count == 1

    def test_call_openai_for_workflow_uses_correct_model(self) -> None:
        """验证 API 调用使用正确的模型和参数。"""
        console = Console()
        openai_client = _mock_openai_client()

        response_mock = MagicMock()
        response_mock.choices[0].message.content = "{}"
        openai_client.chat.completions.create.return_value = response_mock

        generator = WorkflowGenerator(console=console, openai_client=openai_client)
        generator._call_openai_for_workflow("system prompt", "user prompt")

        # 验证调用参数
        call_args = openai_client.chat.completions.create.call_args
        assert call_args.kwargs["model"] == "gpt-4o-mini"
        assert call_args.kwargs["temperature"] == 0.3
        assert call_args.kwargs["max_tokens"] == 4096
        assert call_args.kwargs["response_format"]["type"] == "json_object"


# ---------- TestValidateAiOutput ----------


class TestValidateAiOutput:
    """AI 输出验证逻辑测试。"""

    def test_validate_valid_json(self) -> None:
        """有效 JSON 通过验证。"""
        console = Console()
        generator = WorkflowGenerator(console=console)

        valid_data = _make_valid_workflow_data()
        json_str = json.dumps(valid_data)
        error = generator._validate_ai_output(json_str)

        assert error is None

    def test_validate_invalid_json(self) -> None:
        """非法 JSON 返回错误信息。"""
        console = Console()
        generator = WorkflowGenerator(console=console)

        error = generator._validate_ai_output("not a json")

        assert error is not None
        assert "JSON 解析失败" in error

    def test_validate_missing_required_fields(self) -> None:
        """缺少必填字段返回错误信息。"""
        console = Console()
        generator = WorkflowGenerator(console=console)

        invalid_data = {"metadata": {"id": "test"}}  # 缺少顶层字段
        json_str = json.dumps(invalid_data)
        error = generator._validate_ai_output(json_str)

        assert error is not None
        assert "工作流验证失败" in error or "缺少" in error

    def test_validate_invalid_template_vars(self) -> None:
        """非法模板变量返回错误信息。"""
        console = Console()
        generator = WorkflowGenerator(console=console)

        data = _make_valid_workflow_data()
        # 添加非法模板变量
        data["stages"]["proposal"]["proposer_a_instruction"] = "请为{invalid_var}撰写提案"
        json_str = json.dumps(data)
        error = generator._validate_ai_output(json_str)

        assert error is not None
        assert "工作流验证失败" in error or "invalid_var" in error


# ---------- TestStep1ChooseMode ----------


class TestStep1ChooseMode:
    """步骤 1 模式选择逻辑测试。"""

    def test_step1_without_client_no_ai_option(self) -> None:
        """无 OpenAI client 时不展示 AI 选项。"""
        console = Console()
        generator = WorkflowGenerator(console=console, openai_client=None)

        # Mock IntPrompt 的行为
        with patch("novaforge.utils.workflow_generator.IntPrompt.ask") as mock_ask:
            mock_ask.return_value = 1
            result = generator._step1_choose_mode()

            assert result.mode == _GeneratorMode.SCRATCH
            # 验证 choices 不包含 "3"
            call_args = mock_ask.call_args
            assert "3" not in call_args.kwargs.get("choices", [])

    def test_step1_with_client_shows_ai_option(self) -> None:
        """有 OpenAI client 时展示 AI 选项。"""
        console = Console()
        openai_client = _mock_openai_client()
        generator = WorkflowGenerator(console=console, openai_client=openai_client)

        # Mock IntPrompt 的行为
        with patch("novaforge.utils.workflow_generator.IntPrompt.ask") as mock_ask:
            mock_ask.return_value = 1
            result = generator._step1_choose_mode()

            assert result.mode == _GeneratorMode.SCRATCH
            # 验证 choices 包含 "3"
            call_args = mock_ask.call_args
            assert "3" in call_args.kwargs.get("choices", [])

    def test_step1_choose_scratch_mode(self) -> None:
        """选择模式 1：从头创建。"""
        console = Console()
        generator = WorkflowGenerator(console=console)

        with patch("novaforge.utils.workflow_generator.IntPrompt.ask") as mock_ask:
            mock_ask.return_value = 1
            result = generator._step1_choose_mode()

            assert result.mode == _GeneratorMode.SCRATCH
            assert result.data is None
            assert result.user_description == ""

    def test_step1_choose_ai_mode(self) -> None:
        """选择模式 3：AI 生成。"""
        console = Console()
        openai_client = _mock_openai_client()
        generator = WorkflowGenerator(console=console, openai_client=openai_client)

        with patch("novaforge.utils.workflow_generator.IntPrompt.ask") as mock_ask, \
             patch.object(generator, "_prompt_nonempty") as mock_prompt:
            mock_ask.return_value = 3
            mock_prompt.return_value = "我需要一个测试工作流"
            result = generator._step1_choose_mode()

            assert result.mode == _GeneratorMode.AI
            assert result.user_description == "我需要一个测试工作流"


# ---------- TestPromptBuilders ----------


class TestPromptBuilders:
    """Prompt 构造函数测试。"""

    def test_build_ai_user_prompt(self) -> None:
        """首次 user prompt 包含用户描述。"""
        description = "我需要一个法律合同审查工作流"
        prompt = _build_ai_user_prompt(description)

        assert description in prompt
        assert "生成完整的工作流配置 JSON" in prompt

    def test_build_ai_retry_prompt(self) -> None:
        """重试 prompt 包含上一次输出和错误信息。"""
        description = "我需要一个工作流"
        prev_output = "invalid json"
        error = "JSON 解析失败"

        prompt = _build_ai_retry_prompt(description, prev_output, error)

        assert description in prompt
        assert prev_output in prompt
        assert error in prompt
        assert "第二次尝试" in prompt
