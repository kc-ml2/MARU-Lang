"""Rebuildable frontmatter index, independent of source files."""
from tortoise import fields
from tortoise.models import Model


class MetadataSnapshot(Model):
    storage = fields.OneToOneField("models.SourceStorage", primary_key=True,
                                  on_delete=fields.CASCADE)
    root = fields.TextField()
    indexed_at = fields.DatetimeField()
    summary = fields.JSONField()

    class Meta:
        table = "metadata_snapshot"


class MetadataEntry(Model):
    id = fields.BigIntField(primary_key=True)
    storage = fields.ForeignKeyField("models.SourceStorage", on_delete=fields.CASCADE)
    path = fields.TextField()
    size = fields.BigIntField()
    modified_at_ns = fields.BigIntField()
    status = fields.CharField(max_length=32)
    metadata = fields.JSONField()

    class Meta:
        table = "metadata_entry"
        indexes = (("storage", "status"),)
