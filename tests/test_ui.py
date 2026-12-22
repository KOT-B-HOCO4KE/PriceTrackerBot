import asyncio

from bot import ui


class FakeMessage:
    def __init__(self, text: str = "", markup=None) -> None:  # noqa: ANN001
        self.text = text
        self.reply_markup = markup
        self.answers: list[FakeMessage] = []

    async def edit_text(self, text: str, reply_markup=None):  # noqa: ANN001
        self.text = text
        self.reply_markup = reply_markup
        return self

    async def answer(self, text: str, reply_markup=None):  # noqa: ANN001
        message = FakeMessage(text, reply_markup)
        self.answers.append(message)
        return message


class FakeCallback:
    def __init__(self, message: FakeMessage) -> None:
        self.message = message


def test_single_page_keeps_keyboard(monkeypatch):
    monkeypatch.setattr(ui, "Message", FakeMessage)
    callback = FakeCallback(FakeMessage("menu"))
    markup = object()

    asyncio.run(ui.send_pages(callback, ["only page"], markup))

    assert callback.message.text == "only page"
    assert callback.message.reply_markup is markup
    assert callback.message.answers == []


def test_keyboard_is_on_last_page_of_long_report(monkeypatch):
    monkeypatch.setattr(ui, "Message", FakeMessage)
    callback = FakeCallback(FakeMessage("menu"))
    markup = object()

    asyncio.run(
        ui.send_pages(callback, ["page 1", "page 2", "page 3"], markup)
    )

    assert callback.message.text == "page 1"
    assert callback.message.reply_markup is None
    assert [message.text for message in callback.message.answers] == [
        "page 2",
        "page 3",
    ]
    assert callback.message.answers[0].reply_markup is None
    assert callback.message.answers[-1].reply_markup is markup
