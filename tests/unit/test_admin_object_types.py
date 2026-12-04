"""Admin object-types catalogue mirrors ObjectType enum."""

from app.api.masters import list_object_types
from app.models.enums import ObjectType


def test_list_object_types_includes_promoted_engine_types():
    out = list_object_types(user=None)  # type: ignore[arg-type]
    values = {item.value for item in out.items}
    assert values == {t.value for t in ObjectType}
    assert "purchase_order" in values
    assert "finance_accounts" in values
    assert "purchase" in values
    assert "engineering" in values
    labels = {item.value: item.label for item in out.items}
    assert labels["purchase_order"] == "Purchase Order"
    assert labels["finance_accounts"] == "Finance Accounts"
