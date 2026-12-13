from handlers.callbacks import EXPIRED_TEXT, on_callback
from handlers.common import SESSION_KEY
from handlers.search import on_text
from handlers.start import start
from tests.conftest import FakeProvider, make_callback_update, make_message_update


def buttons(markup):
    return [[(b.text, b.callback_data or b.url) for b in row] for row in markup.inline_keyboard]


def last_markup(mock):
    return mock.call_args.kwargs["reply_markup"]


async def test_start_greets_user(make_context, fake_provider):
    update = make_message_update("/start")
    await start(update, make_context(fake_provider))
    assert "Hi Ann" in update.message.reply_text.call_args.args[0]


async def test_search_shows_first_page(make_context, fake_provider):
    ctx = make_context(fake_provider, per_page=5)
    update = make_message_update("dune")
    await on_text(update, ctx)

    rows = buttons(last_markup(update.message.reply_text))
    assert [r[0][1] for r in rows[:5]] == [f"m:1:{i}" for i in range(5)]
    assert rows[5] == [("1/2", "noop"), ("Next ▶", "p:1:1")]
    assert "7</b> results" in update.message.reply_text.call_args.args[0]
    update.message.chat.send_action.assert_awaited()


async def test_search_no_results(make_context):
    update = make_message_update("<zzz>")
    await on_text(update, make_context(FakeProvider()))
    assert "No results for “&lt;zzz&gt;”" in update.message.reply_text.call_args.args[0]


async def test_search_provider_error(make_context):
    update = make_message_update("x")
    await on_text(update, make_context(FakeProvider(fail=True)))
    assert "unavailable" in update.message.reply_text.call_args.args[0]


async def test_search_cooldown(make_context, fake_provider):
    ctx = make_context(fake_provider)
    await on_text(make_message_update("a"), ctx)
    second = make_message_update("b")
    await on_text(second, ctx)
    assert "Slow down" in second.message.reply_text.call_args.args[0]


async def test_pagination_and_bounds(make_context, fake_provider):
    ctx = make_context(fake_provider, per_page=5)
    await on_text(make_message_update("dune"), ctx)

    upd = make_callback_update("p:1:1")
    await on_callback(upd, ctx)
    rows = buttons(last_markup(upd.callback_query.edit_message_text))
    assert [r[0][1] for r in rows[:2]] == ["m:1:5", "m:1:6"]
    assert rows[2] == [("◀ Prev", "p:1:0"), ("2/2", "noop")]

    upd = make_callback_update("p:1:99")  # out of range is clamped to the last page
    await on_callback(upd, ctx)
    assert ctx.user_data[SESSION_KEY].page == 1


async def test_select_title_shows_links_and_back(make_context, fake_provider):
    ctx = make_context(fake_provider)
    await on_text(make_message_update("dune"), ctx)

    upd = make_callback_update("m:1:6")
    await on_callback(upd, ctx)
    assert fake_provider.link_calls == ["id6"]
    edit = upd.callback_query.edit_message_text
    assert "Movie 6" in edit.call_args.args[0]
    assert buttons(last_markup(edit)) == [
        [("4K", "https://example.com/4k")],
        [("1080p", "https://example.com/1080")],
        [("⬅ Back to results", "b:1")],
    ]

    back = make_callback_update("b:1")
    await on_callback(back, ctx)
    assert buttons(last_markup(back.callback_query.edit_message_text))[0][0][1] == "m:1:0"


async def test_links_error_offers_back(make_context, fake_provider):
    ctx = make_context(fake_provider)
    await on_text(make_message_update("dune"), ctx)
    fake_provider.fail = True
    upd = make_callback_update("m:1:0")
    await on_callback(upd, ctx)
    edit = upd.callback_query.edit_message_text
    assert "Couldn't fetch" in edit.call_args.args[0]
    assert buttons(last_markup(edit)) == [[("⬅ Back to results", "b:1")]]


async def test_stale_buttons_are_expired(make_context, fake_provider):
    ctx = make_context(fake_provider)
    # no session at all (e.g. after restart)
    upd = make_callback_update("m:1:0")
    await on_callback(upd, ctx)
    upd.callback_query.answer.assert_awaited_with(EXPIRED_TEXT, show_alert=True)

    # buttons from an older search after a newer one
    await on_text(make_message_update("a"), ctx)
    ctx.user_data["last_search_at"] = 0
    await on_text(make_message_update("b"), ctx)
    old = make_callback_update("m:1:0")
    await on_callback(old, ctx)
    old.callback_query.answer.assert_awaited_with(EXPIRED_TEXT, show_alert=True)
    assert fake_provider.link_calls == []
