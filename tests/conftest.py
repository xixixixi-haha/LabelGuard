"""Offline collection must neither load the private dotenv nor contact a provider."""

import socket

import pytest

from app import config


# Executed before test module imports (including app.main's ASGI singleton).
# Explicit synthetic dotenv paths/environments used by config tests are preserved.
_load_settings = config.load_settings


def offline_settings(env_file=None, environ=None):
    return _load_settings(env_file=env_file, environ={} if environ is None else environ)


config.load_settings = offline_settings


@pytest.fixture(autouse=True)
def prevent_provider_network(monkeypatch):
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex

    def allowed(address):
        return isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}

    def connect(sock, address):
        if allowed(address):
            return original_connect(sock, address)
        raise AssertionError("Offline tests cannot contact external services")

    def connect_ex(sock, address):
        if allowed(address):
            return original_connect_ex(sock, address)
        raise AssertionError("Offline tests cannot contact external services")

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
