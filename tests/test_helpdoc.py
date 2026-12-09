import helpdoc


def test_every_topic_fits_one_telegram_message():
    for key in helpdoc.KEY_ORDER:
        assert len(helpdoc.topic_html(key)) < 4096, key


def test_commands_topic_lists_every_command():
    import bot
    text = helpdoc.topic_html("commands")
    missing = [name for name, _ in bot.COMMANDS if name not in ("menu",) and f"/{name}" not in text]
    assert not missing, missing
