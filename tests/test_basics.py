import pytest

from fantasyguru import state as st
from fantasyguru.posts import BASES, Builder, provisional_bonus, themes
from fantasyguru.render import html


def test_bonus_ties_share_the_higher_award():
    bps = [{"element": 1, "value": 40}, {"element": 2, "value": 40}, {"element": 3, "value": 30}, {"element": 4, "value": 20}]
    assert [(b["element"], b["value"]) for b in provisional_bonus(bps)] == [(1, 3), (2, 3), (3, 1)]


def test_theme_setting_is_one_look_or_a_list():
    assert themes({"theme": "guru"}) == ["guru"]
    assert themes({"theme": ["comic", "guru"]}) == ["comic", "guru"]
    assert themes({}) == ["comic"]
    with pytest.raises(ValueError):
        themes({"theme": ["comic", "nope"]})


def test_theme_pick_is_stable_per_post_and_uses_every_look():
    b = Builder.__new__(Builder)
    b.cfg, b.themes = {}, ["comic", "guru"]
    keys = [f"buy_sell:2026-12-{d:02d}" for d in range(1, 29)]
    picks = [b.pick_theme(k) for k in keys]
    assert picks == [b.pick_theme(k) for k in keys]
    assert set(picks) == {"comic", "guru"}


def test_state_apply_adds_done_keys_and_replaces_the_rest():
    state = {"done": {"a": "1"}, "prices": {"1": 50}}
    st.apply(state, {"done": {"b": "2"}, "prices": {"1": 51}})
    assert state == {"done": {"a": "1", "b": "2"}, "prices": {"1": 51}}


@pytest.mark.parametrize("base", sorted(set(BASES.values())))
def test_every_look_renders_a_page(base):
    row = {"name": "Haaland", "pos": "FWD", "own": "77.1", "price": "15.8", "change": "+£0.1m", "crest": ""}
    page = html("price_changes.html.j2", brand={"name": "Fantasy Guru", "handle": "@x"}, base=base,
                title_html="Power <em>surge</em>", gw=15, when="Thu 10 Dec", risers=[row], fallers=[])
    assert "Haaland" in page and "No changes" in page
