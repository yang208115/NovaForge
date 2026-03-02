"""工作流定义模块的单元测试。

覆盖：JSON 解析、验证失败场景、模板变量校验、注册中心加载、内置 JSON 通过验证。
"""

from __future__ import annotations

import json
import copy
from pathlib import Path

import pytest

from novaforge.core.workflow import (
    WorkflowDefinition,
    WorkflowRegistry,
    WorkflowValidationError,
    _BUILTIN_WORKFLOWS_DIR,
    parse_workflow,
)


# ---------- 测试数据 ----------

def _minimal_valid_data() -> dict:
    """返回一份结构完整的最小有效工作流 dict。"""
    return {
        "schema_version": "1.0",
        "metadata": {
            "id": "test-workflow",
            "name": "测试工作流",
            "description": "测试用途",
            "version": "1.0.0",
        },
        "roles": {
            "proposer": {
                "system_prompt": "你是提案者。",
                "temperature": 0.8,
                "max_tokens": 2048,
            },
            "critic": {
                "system_prompt": "你是审查者。",
                "temperature": 0.5,
            },
            "writer": {
                "system_prompt": "你是撰稿人。",
            },
        },
        "stages": {
            "drafting": {
                "proposer_instruction": "请为{topic}撰写{doc_type}提案。",
                "writer_instruction": "请撰写{doc_type}初稿。",
            },
            "critique": {
                "instruction": "请审查{doc_type}草稿。",
            },
            "revise": {
                "instruction": "审查意见：{latest_critique}\n请修改{doc_type}。",
            },
            "synthesis": {
                "instruction": "请输出最终{doc_type}。",
            },
        },
    }


# ---------- 解析成功 ----------


class TestParseWorkflow:
    """parse_workflow 正常解析测试。"""

    def test_parse_minimal_valid(self) -> None:
        """最小有效数据应成功解析。"""
        data = _minimal_valid_data()
        wf = parse_workflow(data)
        assert isinstance(wf, WorkflowDefinition)
        assert wf.schema_version == "1.0"
        assert wf.metadata.id == "test-workflow"
        assert wf.metadata.name == "测试工作流"

    def test_roles_parsed_correctly(self) -> None:
        """角色配置应正确解析，包括默认值。"""
        data = _minimal_valid_data()
        wf = parse_workflow(data)

        assert wf.roles.proposer.system_prompt == "你是提案者。"
        assert wf.roles.proposer.temperature == 0.8
        assert wf.roles.proposer.max_tokens == 2048

        # critic 未指定 max_tokens，应使用默认值 4096
        assert wf.roles.critic.temperature == 0.5
        assert wf.roles.critic.max_tokens == 4096

        # writer 未指定 temperature 和 max_tokens，应使用默认值
        assert wf.roles.writer.temperature == 0.7
        assert wf.roles.writer.max_tokens == 4096

    def test_stages_parsed_correctly(self) -> None:
        """阶段指令应正确解析。"""
        data = _minimal_valid_data()
        wf = parse_workflow(data)

        assert "{topic}" in wf.stages.drafting.proposer_instruction
        assert "{doc_type}" in wf.stages.drafting.writer_instruction
        assert "{latest_critique}" in wf.stages.revise.instruction


# ---------- 验证失败 ----------


class TestValidationErrors:
    """验证失败场景测试。"""

    def test_missing_top_level_field(self) -> None:
        """缺少顶层必填字段应抛出 WorkflowValidationError。"""
        data = _minimal_valid_data()
        del data["metadata"]
        with pytest.raises(WorkflowValidationError, match="缺少顶层必填字段：metadata"):
            parse_workflow(data)

    def test_missing_metadata_field(self) -> None:
        """metadata 缺少必填字段应抛出异常。"""
        data = _minimal_valid_data()
        del data["metadata"]["id"]
        with pytest.raises(WorkflowValidationError, match="metadata 缺少必填字段：id"):
            parse_workflow(data)

    def test_empty_metadata_field(self) -> None:
        """metadata 字段为空字符串应抛出异常。"""
        data = _minimal_valid_data()
        data["metadata"]["name"] = "   "
        with pytest.raises(WorkflowValidationError, match="metadata.name 必须是非空字符串"):
            parse_workflow(data)

    def test_missing_role(self) -> None:
        """roles 缺少必填角色应抛出异常。"""
        data = _minimal_valid_data()
        del data["roles"]["critic"]
        with pytest.raises(WorkflowValidationError, match="roles 缺少必填角色：critic"):
            parse_workflow(data)

    def test_missing_system_prompt(self) -> None:
        """角色缺少 system_prompt 应抛出异常。"""
        data = _minimal_valid_data()
        del data["roles"]["proposer"]["system_prompt"]
        with pytest.raises(WorkflowValidationError, match="roles.proposer 缺少 system_prompt"):
            parse_workflow(data)

    def test_empty_system_prompt(self) -> None:
        """角色 system_prompt 为空字符串应抛出异常。"""
        data = _minimal_valid_data()
        data["roles"]["writer"]["system_prompt"] = ""
        with pytest.raises(
            WorkflowValidationError,
            match="roles.writer.system_prompt 必须是非空字符串",
        ):
            parse_workflow(data)

    def test_missing_stage(self) -> None:
        """stages 缺少必填阶段应抛出异常。"""
        data = _minimal_valid_data()
        del data["stages"]["synthesis"]
        with pytest.raises(WorkflowValidationError, match="stages 缺少必填阶段：synthesis"):
            parse_workflow(data)

    def test_missing_drafting_field(self) -> None:
        """stages.drafting 缺少必填字段应抛出异常。"""
        data = _minimal_valid_data()
        del data["stages"]["drafting"]["writer_instruction"]
        with pytest.raises(
            WorkflowValidationError,
            match="stages.drafting 缺少必填字段：writer_instruction",
        ):
            parse_workflow(data)

    def test_missing_stage_instruction(self) -> None:
        """critique/revise/synthesis 缺少 instruction 应抛出异常。"""
        data = _minimal_valid_data()
        del data["stages"]["critique"]["instruction"]
        with pytest.raises(
            WorkflowValidationError,
            match="stages.critique 缺少 instruction 字段",
        ):
            parse_workflow(data)


# ---------- 模板变量白名单校验 ----------


class TestTemplateVariableValidation:
    """模板变量白名单校验测试。"""

    def test_allowed_variables_pass(self) -> None:
        """白名单内的变量（topic, doc_type, latest_critique）应通过验证。"""
        data = _minimal_valid_data()
        # 不应抛出异常
        parse_workflow(data)

    def test_unknown_variable_rejected(self) -> None:
        """未知模板变量应被拒绝。"""
        data = _minimal_valid_data()
        data["stages"]["drafting"]["proposer_instruction"] = "请为{topic}写{unknown_var}。"
        with pytest.raises(WorkflowValidationError, match="包含未知模板变量"):
            parse_workflow(data)

    def test_unknown_variable_in_revise(self) -> None:
        """revise 阶段中的未知变量也应被拒绝。"""
        data = _minimal_valid_data()
        data["stages"]["revise"]["instruction"] = "{foo_bar}请修改。"
        with pytest.raises(WorkflowValidationError, match="包含未知模板变量"):
            parse_workflow(data)


# ---------- render_instruction ----------


class TestRenderInstruction:
    """render_instruction 模板渲染测试。"""

    def test_render_replaces_variables(self) -> None:
        """渲染应替换所有已提供的变量。"""
        wf = parse_workflow(_minimal_valid_data())
        result = wf.render_instruction(
            wf.stages.drafting.proposer_instruction,
            topic="AI 助手",
            doc_type="产品需求文档",
        )
        assert "AI 助手" in result
        assert "产品需求文档" in result
        assert "{topic}" not in result
        assert "{doc_type}" not in result

    def test_render_preserves_missing_variables(self) -> None:
        """未提供的变量占位符应保持原样。"""
        wf = parse_workflow(_minimal_valid_data())
        result = wf.render_instruction(
            wf.stages.revise.instruction,
            doc_type="技术方案",
            # 不提供 latest_critique
        )
        assert "技术方案" in result
        assert "{latest_critique}" in result


# ---------- WorkflowRegistry ----------


class TestWorkflowRegistry:
    """WorkflowRegistry 注册中心测试。"""

    def test_load_from_directory(self, tmp_path: Path) -> None:
        """应能从目录加载 JSON 文件。"""
        data = _minimal_valid_data()
        json_file = tmp_path / "test.json"
        json_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        registry = WorkflowRegistry()
        registry.load_directory(tmp_path)

        assert "测试工作流" in registry.available_names
        wf = registry.get("test-workflow")
        assert wf.metadata.name == "测试工作流"

    def test_get_by_name(self, tmp_path: Path) -> None:
        """按名称查询应返回正确的工作流。"""
        data = _minimal_valid_data()
        json_file = tmp_path / "test.json"
        json_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        registry = WorkflowRegistry()
        registry.load_directory(tmp_path)

        wf = registry.get_by_name("测试工作流")
        assert wf.metadata.id == "test-workflow"

    def test_get_missing_id_raises_key_error(self) -> None:
        """查询不存在的 id 应抛出 KeyError。"""
        registry = WorkflowRegistry()
        with pytest.raises(KeyError, match="未找到工作流"):
            registry.get("nonexistent")

    def test_get_by_name_missing_raises_key_error(self) -> None:
        """查询不存在的名称应抛出 KeyError。"""
        registry = WorkflowRegistry()
        with pytest.raises(KeyError, match="未找到工作流"):
            registry.get_by_name("不存在")

    def test_later_load_overrides_same_id(self, tmp_path: Path) -> None:
        """同 id 后加载的应覆盖先加载的。"""
        dir1 = tmp_path / "dir1"
        dir2 = tmp_path / "dir2"
        dir1.mkdir()
        dir2.mkdir()

        data1 = _minimal_valid_data()
        data1["metadata"]["description"] = "版本1"
        (dir1 / "test.json").write_text(
            json.dumps(data1, ensure_ascii=False), encoding="utf-8"
        )

        data2 = copy.deepcopy(data1)
        data2["metadata"]["description"] = "版本2"
        (dir2 / "test.json").write_text(
            json.dumps(data2, ensure_ascii=False), encoding="utf-8"
        )

        registry = WorkflowRegistry()
        registry.load_directory(dir1)
        registry.load_directory(dir2)

        wf = registry.get("test-workflow")
        assert wf.metadata.description == "版本2"

    def test_load_nonexistent_directory(self) -> None:
        """加载不存在的目录应静默跳过。"""
        registry = WorkflowRegistry()
        registry.load_directory(Path("/nonexistent/path"))
        assert registry.available_names == []

    def test_available_names_returns_list(self, tmp_path: Path) -> None:
        """available_names 应返回名称列表。"""
        data = _minimal_valid_data()
        (tmp_path / "test.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )

        registry = WorkflowRegistry()
        registry.load_directory(tmp_path)
        names = registry.available_names
        assert isinstance(names, list)
        assert len(names) == 1


# ---------- 内置 JSON 文件验证 ----------


class TestBuiltinWorkflows:
    """验证 4 个内置 JSON 工作流文件能正确加载和通过验证。"""

    def test_builtin_directory_exists(self) -> None:
        """内置工作流目录应存在。"""
        assert _BUILTIN_WORKFLOWS_DIR.is_dir()

    def test_four_builtin_json_files_exist(self) -> None:
        """应存在 4 个内置 JSON 文件。"""
        json_files = list(_BUILTIN_WORKFLOWS_DIR.glob("*.json"))
        assert len(json_files) == 4

    @pytest.mark.parametrize(
        "filename",
        [
            "business-plan.json",
            "technical-proposal.json",
            "market-analysis.json",
            "product-requirements.json",
        ],
    )
    def test_builtin_json_parses_successfully(self, filename: str) -> None:
        """每个内置 JSON 文件应能成功解析。"""
        json_path = _BUILTIN_WORKFLOWS_DIR / filename
        assert json_path.exists(), f"内置文件不存在：{filename}"

        with open(json_path, encoding="utf-8") as f:
            data = json.load(f)
        wf = parse_workflow(data)
        assert isinstance(wf, WorkflowDefinition)
        assert wf.metadata.id
        assert wf.metadata.name

    def test_create_default_loads_all_builtins(self) -> None:
        """create_default 应加载全部 4 个内置工作流。"""
        registry = WorkflowRegistry.create_default()
        names = registry.available_names
        assert len(names) == 4
        assert "商业计划书" in names
        assert "技术方案" in names
        assert "市场分析报告" in names
        assert "产品需求文档" in names

    def test_builtin_ids_are_correct(self) -> None:
        """内置工作流的 id 应与文件名对应。"""
        registry = WorkflowRegistry.create_default()
        expected_ids = [
            "business-plan",
            "technical-proposal",
            "market-analysis",
            "product-requirements",
        ]
        for wid in expected_ids:
            wf = registry.get(wid)
            assert wf.metadata.id == wid
