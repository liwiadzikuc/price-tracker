import pytest

from app.models import PriceAlert, PriceHistory


@pytest.mark.parametrize("model", [PriceHistory, PriceAlert])
def test_product_fk_cascades_on_delete(model):
    """Usuniecie produktu bezposrednio w bazie (nie przez ORM) musi usunac jego historie/alerty."""
    fks = list(model.__table__.c.product_id.foreign_keys)
    assert len(fks) == 1
    assert fks[0].target_fullname == "products.id"
    assert fks[0].ondelete == "CASCADE"
