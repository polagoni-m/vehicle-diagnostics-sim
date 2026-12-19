"""Shared fixtures for the diagnostic test cases (the trace plugin lives in ../conftest.py)."""

import pytest


@pytest.fixture
def make_net():
    """Factory for a started SimNetwork; every network is stopped after the test."""
    from vds.network import NetworkConfig, SimNetwork

    nets = []

    def _make(**kw):
        net = SimNetwork(NetworkConfig(**kw)).start()
        nets.append(net)
        return net

    yield _make
    for n in nets:
        n.stop()


@pytest.fixture
def net(make_net):
    return make_net()


@pytest.fixture
def tester(net):
    """Connected, routing-activated DoIP tester on the default network."""
    from vds.doip.client import DoipClient

    c = DoipClient("127.0.0.1", net.doip.tcp_port).connect()
    assert c.activate() == 0x10
    yield c
    c.close()
