from taskty.webhook import get_dispatcher


def test_get_dispatcher_reuses_router_without_reattaching():
    first = get_dispatcher()
    second = get_dispatcher()

    assert first is second
