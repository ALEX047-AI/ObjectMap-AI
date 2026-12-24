"""Вопросы обычными словами: разбор фраз и ответы только из данных пространства."""

import pytest

from objectmap.domain.questions import listed, stem, understand


@pytest.mark.parametrize(
    ("text", "intent", "subjects"),
    [
        ("Где красная краска?", "find", ("красная краска",)),
        ("где лежит кисть", "find", ("кисть",)),
        ("найди мне, пожалуйста, кабель", "find", ("кабель",)),
        ("P-014", "find", ("p-014",)),
        ("отвёртка", "find", ("отвертка",)),
        ("как пройти к дрели", "route", ("дрели",)),
        ("проведи меня к паяльной станции", "route", ("паяльной станции",)),
        ("сколько осталось саморезов", "count", ("саморезов",)),
        ("собери краску, кисть и перчатки", "collect", ("краску", "кисть", "перчатки")),
        ("1. кисть\n2. валик", "collect", ("кисть", "валик")),
        ("что давно не проверяли", "stale", ()),
        ("предметы без места", "unplaced", ()),
        ("что ждёт проверки", "pending", ()),
        ("где свободное место", "free", ()),
        ("где", "find", ()),
    ],
)
def test_intents(text, intent, subjects):
    found = understand(text)
    assert (found.intent, found.subjects) == (intent, subjects)


def test_details_of_a_phrase():
    assert understand("как проехать к дрели с тележкой").profile == "cart"
    assert understand("что изменилось за неделю").days == 7
    assert (understand("что на полке 3 стеллажа 2").rack, understand("что на полке 3 стеллажа 2").level) == ("2", "3")
    assert understand("что лежит в шкафу А").rack == "a"  # кириллическая «А» и латинская A выглядят одинаково
    assert listed("краска; кисть\n- валик") == ("краска", "кисть", "валик")


def test_stem_joins_word_forms_and_keeps_codes():
    assert {stem(w) for w in ("краска", "краску", "краски", "краской")} == {"краск"}
    assert stem("p-014") == "p-014"
    assert stem("лак") == "лак"


def ask(world, text):
    reply = world.http.get(f"/api/v1/spaces/{world.sid}/ask", params={"q": text})
    assert reply.status_code == 200, reply.text
    return reply.json()


@pytest.mark.parametrize("text", ["Где красная краска?", "где лежит красную краску", "как пройти к красной краске", "rhfcyfz rhfcrf"])
def test_one_item_is_named_with_its_place(world, text):
    found = ask(world, text)
    assert [p["sku"] for p in found["products"]] == ["P-014"]
    assert "Стеллаж R2, полка 3, место 4" in found["text"]


def test_several_matches_ask_to_choose(world):
    found = ask(world, "где краска")
    assert len(found["products"]) == 4 and "Выберите" in found["text"]


def test_counts_come_from_placements(world):
    assert ask(world, "сколько белой краски")["text"] == "Краска белая: 12 шт."
    total = sum(p["total_quantity"] for p in ask(world, "сколько саморезов")["products"])
    assert f"всего {total} шт." in ask(world, "сколько саморезов")["text"]


def test_contents_and_free_places(world):
    shelf = ask(world, "что на полке 3 стеллажа 2")
    assert {p["sku"] for p in shelf["products"]} == {"P-014", "P-016", "P-017"}
    free = ask(world, "где свободное место на стеллаже R2")
    taken = {
        x["cell_id"]
        for p in world.http.get("/api/v1/search", params={"space_id": world.sid, "limit": 200}).json()["items"]
        for x in p["placements"]
    }
    assert free["cells"] and not taken & {c["cell_id"] for c in free["cells"]}
    assert "нет" in ask(world, "что лежит на стеллаже 99")["text"]


def test_list_is_collected_and_doubts_are_told(world):
    found = ask(world, "собери красную краску, перчатки, краску и единорога")
    assert [p["sku"] for p in found["products"]][:2] == ["P-014", "S-301"]
    assert found["missing"] == ["единорога"]
    assert "Проверьте выбор" in found["text"]


def test_nothing_is_invented(world):
    found = ask(world, "где телепорт")
    assert found["products"] == [] and "нет ничего похожего" in found["text"]


def test_state_questions(world):
    assert "есть подтверждённое место" in ask(world, "что без места")["text"]
    assert ask(world, "что ждёт проверки")["products"] == []
    world.observe(product_id=world.product("P-014")["id"], cell_id=world.cells["R2/S1/L3/C4"])
    assert [p["sku"] for p in ask(world, "что ждёт проверки")["products"]] == ["P-014"]
    assert ask(world, "что изменилось сегодня")["products"]
    assert "не раньше" in ask(world, "что давно не проверяли")["text"]
