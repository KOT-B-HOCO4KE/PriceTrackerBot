from bot.asyncio_utils import is_ignorable_connection_reset


def test_windows_connection_reset_is_ignored():
    error = ConnectionResetError(10054, "connection reset")
    assert is_ignorable_connection_reset({"exception": error})


def test_windows_connection_abort_is_ignored():
    error = ConnectionAbortedError(10053, "connection aborted")
    assert is_ignorable_connection_reset({"exception": error})


def test_other_errors_are_not_ignored():
    assert not is_ignorable_connection_reset({})
    assert not is_ignorable_connection_reset(
        {"exception": ValueError("real error")}
    )
    assert not is_ignorable_connection_reset(
        {"exception": ConnectionResetError(10060, "timeout")}
    )
    assert not is_ignorable_connection_reset(
        {"exception": ConnectionResetError(104, "linux reset")}
    )
