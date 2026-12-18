"""#2352 PD-rc-a-2-F5/F6: every request goes through ``TWSClient._send``, so a send on a socket the gateway closed is
a ``TWSError`` (a reconnect) and never a raw ``OSError`` (a crash). No socket is opened."""
from __future__ import annotations

import pytest

from revenuechaser.core.providers import ibkr_tws


class _Dead:
    def sendall(self, data):
        raise BrokenPipeError(32, "Broken pipe")


def _client():
    c = ibkr_tws.TWSClient("127.0.0.1", 1)
    c._sock = _Dead()
    return c


@pytest.mark.parametrize("call", [
    lambda c: c.history(1, ibkr_tws.contract_for("AAPL")),
    lambda c: c.con_id(1, ibkr_tws.contract_for("AAPL")),
    lambda c: c.option_params(1, "AAPL", "STK", 265598),
    lambda c: c.news(1, 265598, "BRFG", "", "", 10),
    lambda c: c.option_contracts(1, "SPX", "20261218", "SPXW"),
])
def test_a_send_on_a_closed_socket_is_a_tws_error(call):
    with pytest.raises(ibkr_tws.TWSError, match="went away"):
        call(_client())
