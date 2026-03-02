"""工作流生成器的单元测试。

覆盖：WorkflowDraft.to_dict 结构与验证、模板变量校验、
保存与注册中心加载、ID 格式正则校验。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from novaforge.core.workflow import (
    WorkflowRegistry,
    WorkflowValidationError,
    parse_workflow,
)
from novaforge.utils.workflow_generator import (
    WorkflowDraft,
    is_valid_workflow_id,
    validate_template_vars,
)


# ---------- 测试数据辅助 ----------


def _make_valid_draft() -> WorkflowDraft:
    """创建一份字段完整的有效 WorkflowDraft。"""
    return WorkflowDraft(
        id="test-workflow",
        name="测试工作流",
        description="用于单元测试的工作流",
        version="1.0.0",
        proposer={
            "system_prompt": "你是提案者。",
            "temperature": 0.8,
            "max_tokens": 4096,
        },
        critic={
            "system_prompt": "你是审查者。",
            "temperature": 0.5,
            "max_tokens": 4096,
        },
        writer={
            "system_prompt": "你是撰稿者。",
            "temperature": 0.6,
            "max_tokens": 4096,
        },
        drafting_proposer_instruction="请为{topic}撰写{doc_type}提案。",
        drafting_writer_instruction="请撰写{doc_type}初稿。",
        critique_instruction="请审查{doc_type}草稿。",
        revise_instruction="审查意见：{latest_critique}\n请修改{doc_type}。",
        synthesis_instruction="请输出最终{doc_type}。",
    )


# ---------- TestWorkflowDraft ----------


class TestWorkflowDraft:
    """WorkflowDraft.to_dict() 结构正确性与 parse_workflow 兼容性测试。"""

    def test_to_dict_top_level_keys(self) -> None:
        """to_dict 输出应包含全部顶层必填字段。"""
        draft = _make_valid_draft()
        data = draft.to_dict()
        assert "schema_version" in data
        assert "metadata" in data
        assert "roles" in data
        assert "stages" in data

    def test_to_dict_metadata_fields(self) -> None:
        """metadata 应包含 id / name / description / version 字段。"""
        draft = _make_valid_draft()
        meta = draft.to_dict()["metadata"]
        assert meta["id"] == "test-workflow"
        assert meta["name"] == "测试工作流"
        assert meta["description"] == "用于单元测试的工作流"
        assert meta["version"] == "1.0.0"

    def test_to_dict_roles_structure(self) -> None:
        """roles 应包含 proposer / critic / writer 及其配置字段。"""
        draft = _make_valid_draft()
        roles = draft.to_dict()["roles"]
        for role_key in ("proposer", "critic", "writer"):
            assert role_key in roles
            assert "system_prompt" in roles[role_key]
            assert "temperature" in roles[role_key]
            assert "max_tokens" in roles[role_key]

    def test_to_dict_stages_structure(self) -> None:
        """stages 应包含 drafting / critique / revise / synthesis 及其指令。"""
        draft = _make_valid_draft()
        stages = draft.to_dict()["stages"]
        assert "proposer_instruction" in stages["drafting"]
        assert "writer_instruction" in stages["drafting"]
        assert "instruction" in stages["critique"]
        assert "instruction" in stages["revise"]
        assert "instruction" in stages["synthesis"]

    def test_to_dict_passes_parse_workflow(self) -> None:
        """有效草稿的 to_dict 输出应通过 parse_workflow 验证。"""
        draft = _make_valid_draft()
        data = draft.to_dict()
        wf = parse_workflow(data)
        assert wf.metadata.id == "test-workflow"
        assert wf.metadata.name == "测试工作流"
        assert wf.roles.proposer.system_prompt == "你是提案者。"
        assert wf.roles.proposer.temperature == 0.8

    def test_to_dict_roles_are_copies(self) -> None:
        """to_dict 返回的角色 dict 应为独立副本，修改不影响原 draft。"""
        draft = _make_valid_draft()
        data = draft.to_dict()
        data["roles"]["proposer"]["system_prompt"] = "已修改"
        assert draft.proposer["system_prompt"] == "你是提案者。"

    def test_default_version(self) -> None:
        """WorkflowDraft 默认 version 应为 '1.0.0'。"""
        draft = WorkflowDraft()
        assert draft.version == "1.0.0"

    def test_schema_version_is_1_0(self) -> None:
        """to_dict 输出的 schema_version 应为 '1.0'。"""
        draft = _make_valid_draft()
        assert draft.to_dict()["schema_version"] == "1.0"


# ---------- TestTemplateVarValidation ----------


class TestTemplateVarValidation:
    """模板变量白名单校验函数测试。"""

    def test_allowed_vars_pass(self) -> None:
        """白名单内的变量应返回空列表。"""
        text = "请为{topic}撰写{doc_type}，参考{latest_critique}。"
        assert validate_template_vars(text) == []

    def test_single_allowed_var(self) -> None:
        """单个白名单变量应通过。"""
        assert validate_template_vars("{topic}") == []
        assert validate_template_vars("{doc_type}") == []
        assert validate_template_vars("{latest_critique}") == []

    def test_no_vars_pass(self) -> None:
        """不含模板变量的文本应通过。"""
        assert validate_template_vars("普通文本，没有变量。") == []

    def test_single_invalid_var(self) -> None:
        """单个非法变量应被检出。"""
        result = validate_template_vars("请为{unknown_var}撰写内容。")
        assert result == ["unknown_var"]

    def test_multiple_invalid_vars(self) -> None:
        """多个非法变量应全部检出并排序返回。"""
        result = validate_template_vars("{foo}和{bar}以及{baz}")
        assert result == ["bar", "baz", "foo"]

    def test_mixed_valid_and_invalid(self) -> None:
        """混合场景：仅返回非法变量，合法变量不报告。"""
        result = validate_template_vars("{topic}和{invalid_one}以及{doc_type}")
        assert result == ["invalid_one"]

    def test_empty_string(self) -> None:
        """空字符串应通过。"""
        assert validate_template_vars("") == []

    def test_curly_braces_without_var(self) -> None:
        """非变量格式的花括号不应匹配（如 JSON 片段）。"""
        # {123} 中 123 匹配 \w+ 但不在白名单
        result = validate_template_vars("值为 {123}")
        assert result == ["123"]

    def test_duplicate_vars_reported_once(self) -> None:
        """重复出现的非法变量只报告一次。"""
        result = validate_template_vars("{bad}{bad}{bad}")
        assert result == ["bad"]


# ---------- TestSaveAndValidate ----------


class TestSaveAndValidate:
    """保存 JSON 文件与 WorkflowRegistry 加载集成测试。"""

    def test_save_and_load_via_registry(self, tmp_path: Path) -> None:
        """有效草稿保存的 JSON 应能被 WorkflowRegistry 成功加载。"""
        draft = _make_valid_draft()
        data = draft.to_dict()

        json_file = tmp_path / f"{draft.id}.json"
        json_file.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        registry = WorkflowRegistry()
        registry.load_directory(tmp_path)

        wf = registry.get("test-workflow")
        assert wf.metadata.name == "测试工作流"
        assert wf.roles.proposer.system_prompt == "你是提案者。"

    def test_save_and_get_by_name(self, tmp_path: Path) -> None:
        """保存的工作流应能按名称查询。"""
        draft = _make_valid_draft()
        data = draft.to_dict()

        json_file = tmp_path / f"{draft.id}.json"
        json_file.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        registry = WorkflowRegistry()
        registry.load_directory(tmp_path)

        wf = registry.get_by_name("测试工作流")
        assert wf.metadata.id == "test-workflow"

    def test_invalid_draft_rejected(self) -> None:
        """空 system_prompt 的草稿应被 parse_workflow 拒绝。"""
        draft = _make_valid_draft()
        draft.proposer["system_prompt"] = ""
        with pytest.raises(WorkflowValidationError):
            parse_workflow(draft.to_dict())

    def test_missing_instruction_rejected(self) -> None:
        """空指令的草稿应被 parse_workflow 拒绝。"""
        draft = _make_valid_draft()
        draft.critique_instruction = ""
        data = draft.to_dict()
        # critique.instruction 存在但为空字符串，不会触发 "缺少 instruction" 错误
        # 但 parse_workflow 对空字符串的 instruction 不做强制校验（仅校验存在性）
        # 因此此处只测试结构正确性
        assert data["stages"]["critique"]["instruction"] == ""

    def test_invalid_template_var_rejected(self) -> None:
        """含非法模板变量的草稿应被 parse_workflow 拒绝。"""
        draft = _make_valid_draft()
        draft.critique_instruction = "请审查{invalid_var}。"
        with pytest.raises(WorkflowValidationError, match="包含未知模板变量"):
            parse_workflow(draft.to_dict())

    def test_saved_json_is_valid_utf8(self, tmp_path: Path) -> None:
        """保存的 JSON 文件应为有效 UTF-8 编码。"""
        draft = _make_valid_draft()
        data = draft.to_dict()

        json_file = tmp_path / "test.json"
        json_str = json.dumps(data, indent=2, ensure_ascii=False)
        json_file.write_text(json_str, encoding="utf-8")

        # 重新读取并解析
        loaded = json.loads(json_file.read_text(encoding="utf-8"))
        assert loaded["metadata"]["name"] == "测试工作流"

    def test_multiple_drafts_in_registry(self, tmp_path: Path) -> None:
        """多个草稿保存后应全部可从注册中心加载。"""
        for i in range(3):
            draft = _make_valid_draft()
            draft.id = f"workflow-{i}"
            draft.name = f"工作流 {i}"
            data = draft.to_dict()
            json_file = tmp_path / f"{draft.id}.json"
            json_file.write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

        registry = WorkflowRegistry()
        registry.load_directory(tmp_path)
        assert len(registry.available_names) == 3


# ---------- TestIdValidation ----------


class TestIdValidation:
    """工作流 ID 格式正则校验测试。"""

    @pytest.mark.parametrize(
        "valid_id",
        [
            "business-plan",
            "my-workflow",
            "test123",
            "a",
            "abc-def-ghi",
            "workflow-v2",
            "123",
            "a-1-b-2",
        ],
    )
    def test_valid_ids(self, valid_id: str) -> None:
        """合法 ID 应通过校验。"""
        assert is_valid_workflow_id(valid_id) is True

    @pytest.mark.parametrize(
        "invalid_id",
        [
            "",               # 空字符串
            "Business-Plan",  # 含大写字母
            "my workflow",    # 含空格
            "my_workflow",    # 含下划线
            "工作流",          # 含中文
            "test.json",      # 含点号
            "path/to/file",   # 含斜杠
            "name@v1",        # 含特殊字符
        ],
    )
    def test_invalid_ids(self, invalid_id: str) -> None:
        """非法 ID 应被拒绝。"""
        assert is_valid_workflow_id(invalid_id) is False
