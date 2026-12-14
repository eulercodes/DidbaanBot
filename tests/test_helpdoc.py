from didbaan import helpdoc
from didbaan.engine import router, ui


def test_every_topic_fits_one_message():
    for key in helpdoc.KEY_ORDER:
        assert len(helpdoc.topic_html(key)) < 4096, key


def test_commands_topic_lists_every_command():
    text = helpdoc.topic_html("commands")
    missing = [c for c in router.COMMANDS if c not in ("menu", "admin") and f"/{c}" not in text]
    assert not missing, missing


def test_every_menu_button_is_explained_somewhere():
    everything = " ".join(helpdoc.topic_html(k) for k in helpdoc.KEY_ORDER).lower()
    labels = {item[0] for rows in (ui.MENU, ui.MORE, ui.VIEWER_MENU) for row in rows for item in row}
    skip = {"Back to menu", "More", "Help", "Insights"}
    missing = [x for x in labels if x not in skip and x.lower() not in everything]
    assert not missing, missing


def test_no_page_talks_about_the_old_sheet():
    for key in helpdoc.KEY_ORDER:
        text = helpdoc.topic_html(key).lower()
        assert "google sheet" not in text and "the sheet" not in text, key


def test_topics_resolve():
    for k in helpdoc.KEY_ORDER:
        assert helpdoc.find_topic(k) == k
    assert helpdoc.find_topic("invite") == "share"
