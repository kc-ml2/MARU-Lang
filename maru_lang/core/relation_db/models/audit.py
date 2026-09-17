"""Operator-only MCP audit events; identifiers intentionally survive user deletion."""
from tortoise import fields
from tortoise.models import Model


class McpAuditEvent(Model):
    id = fields.BigIntField(primary_key=True)
    occurred_at = fields.DatetimeField(auto_now_add=True)
    request_id = fields.CharField(max_length=32)
    event = fields.CharField(max_length=40)
    user_id = fields.IntField(null=True)
    api_token_id = fields.IntField(null=True)
    tool_name = fields.CharField(max_length=64, null=True)
    duration_ms = fields.IntField(null=True)
    error_code = fields.CharField(max_length=64, null=True)
    result_summary = fields.JSONField()

    class Meta:
        table = 'mcp_audit_event'
        indexes = (('user_id', 'occurred_at'), ('occurred_at',))
