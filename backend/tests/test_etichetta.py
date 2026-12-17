"""L'etichetta di un prodotto diventa la sua composizione (`recipes.apply_label`).

Il modello stima i confezionati a memoria e sbaglia di decine di calorie (il roll al
cacao, lo yogurt greco intero): con i valori per 100 g dell'etichetta il conto torna,
e le ricette che usano quel prodotto si ricalcolano subito.
"""

import pytest

from app.models import Ingredient, Recipe
from app.services import macros
from app.services.macros import apply_catalog_composition
from app.services.recipes import apply_label, create_recipe
from tests.test_mcp import mcp, strumento  # noqa: F401  (fixture)

ROLL = {"kcal": 385, "protein_g": 6.2, "carbs_g": 51, "fat_g": 17,
        "fiber_g": 1.9, "sugar_g": 35, "saturated_fat_g": 12}
YOGURT = {"kcal": 133, "protein_g": 3.9, "carbs_g": 10.6, "fat_g": 8.3,
          "fiber_g": 0.1, "sugar_g": 9.9, "saturated_fat_g": 5.7}


@pytest.fixture(autouse=True)
def calcolo_acceso(monkeypatch):
    monkeypatch.setattr(macros, "ATTIVO", True)


def colazione(db, user_id=1):
    return create_recipe(db, user_id, {
        "title": "Roll e yogurt", "instructions": "x",
        "nutrition": {"calories": 400, "protein_g": 10, "carbs_g": 50, "fat_g": 15},
        "ingredients": [
            {"name": "roll al cacao selex", "quantity": 50, "unit": "g"},
            {"name": "yogurt greco pesca e maracuja lidl", "quantity": 200, "unit": "g"},
        ],
    }, is_custom=True, computed=True)


def test_le_ricette_che_lo_usano_si_ricalcolano(db, client):
    r = colazione(db)
    apply_label(db, 1, "roll al cacao selex", ROLL)
    esito = apply_label(db, 1, "yogurt greco pesca e maracuja lidl", YOGURT)

    r = db.get(Recipe, r.id)
    # 50 g di roll (192,5 kcal) + 200 g di yogurt (266 kcal)
    assert r.calories == 458 or r.calories == 459
    assert r.fat_g == pytest.approx(0.5 * 17 + 2 * 8.3, abs=0.1)
    assert r.saturated_fat_g == pytest.approx(0.5 * 12 + 2 * 5.7, abs=0.1)
    assert r.nutrition_source == "calcolata"
    assert [x["id"] for x in esito["recipes_recomputed"]] == [r.id]
    assert esito["ingredient"]["composition_source"] == "utente"


@pytest.mark.parametrize("nome", ["pasta", "Pasta Barilla"])
def test_un_alimento_generico_del_catalogo_non_si_tocca(db, client, nome):
    """L'anagrafica è condivisa e il seed non riscrive ciò che è "utente": l'etichetta
    di una pasta proteica sulla riga «pasta» varrebbe per sempre, per tutti."""
    with pytest.raises(ValueError, match="generico"):
        apply_label(db, 1, nome, {"kcal": 360, "protein_g": 25, "carbs_g": 55, "fat_g": 2})
    pasta = db.query(Ingredient).filter_by(name="pasta").first()
    assert pasta is None or pasta.composition_source != "utente"


def test_il_seed_non_la_riscrive(db, client):
    apply_label(db, 1, "roll al cacao selex", ROLL)
    roll = db.query(Ingredient).filter_by(name="roll al cacao selex").one()
    roll.name = "pasta"  # come se un giorno entrasse nel catalogo
    assert apply_catalog_composition(roll) is False
    assert roll.kcal_100g == 385


def test_un_valore_vecchio_fuori_dai_macro_nuovi_non_si_tiene(db, client):
    from app.services.ingredients import get_or_create_ingredient

    roll = get_or_create_ingredient(db, "roll al cacao selex")
    roll.sugar_100g, roll.saturated_fat_100g, roll.fiber_100g = 60.0, 3.0, 2.0
    apply_label(db, 1, "roll al cacao selex",
                {"kcal": 385, "protein_g": 6.2, "carbs_g": 51, "fat_g": 17})
    assert roll.sugar_100g is None  # 60 g di zuccheri in 51 di carboidrati: non si sa più
    assert roll.saturated_fat_100g == 3.0 and roll.fiber_100g == 2.0


def test_finche_manca_un_ingrediente_il_conto_non_si_chiude(db, client):
    """Con l'etichetta di uno solo dei due prodotti la ricetta non si dice «calcolata»."""
    r = colazione(db)
    esito = apply_label(db, 1, "roll al cacao selex", ROLL)
    assert esito["recipes_recomputed"] == []
    assert esito["recipes_unchanged"] == [{"id": r.id, "title": "Roll e yogurt"}]


def test_le_ricette_coi_numeri_scritti_a_mano_restano(db, client):
    r = create_recipe(db, 1, {
        "title": "Mio roll", "instructions": "x",
        "nutrition": {"calories": 999, "protein_g": 1, "carbs_g": 1, "fat_g": 1},
        "ingredients": [{"name": "roll al cacao selex", "quantity": 50, "unit": "g"}],
    }, is_custom=True)
    esito = apply_label(db, 1, "roll al cacao selex", ROLL)
    assert db.get(Recipe, r.id).calories == 999
    assert esito["recipes_unchanged"] == [{"id": r.id, "title": "Mio roll"}]


def test_le_ricette_dell_altro_account_non_si_toccano(db, client):
    r = colazione(db)
    esito = apply_label(db, 2, "roll al cacao selex", ROLL)
    assert esito["recipes_recomputed"] == []
    assert db.get(Recipe, r.id).calories != 458


@pytest.mark.parametrize(
    "valori",
    [
        {"kcal": 385, "protein_g": 6.2, "carbs_g": 51},  # manca un macro
        {"kcal": 38.5, "protein_g": 6.2, "carbs_g": 51, "fat_g": 17},  # non per 100 g
        {**ROLL, "sugar_g": 60},  # zuccheri oltre i carboidrati
    ],
)
def test_valori_che_non_tornano_si_rifiutano(db, client, valori):
    with pytest.raises(ValueError):
        apply_label(db, 1, "roll al cacao selex", valori)


def test_dallo_strumento_mcp(db, mcp):  # noqa: F811
    r = colazione(db)
    apply_label(db, 1, "yogurt greco pesca e maracuja lidl", YOGURT)
    errore, esito = strumento(
        mcp, "etichetta", nome="Roll al cacao Selex",
        kcal=385, proteine=6.2, carboidrati=51, grassi=17, fibre=1.9, zuccheri=35, saturi=12,
    )
    assert not errore, esito
    assert esito["ingredient"]["name"] == "roll al cacao selex"
    assert esito["recipes_recomputed"][0]["id"] == r.id
    assert esito["recipes_recomputed"][0]["calories"] in (458, 459)

    errore, testo = strumento(mcp, "etichetta", nome="roll al cacao selex",
                              kcal=38.5, proteine=6.2, carboidrati=51, grassi=17)
    assert errore
    assert "non tornano" in testo
