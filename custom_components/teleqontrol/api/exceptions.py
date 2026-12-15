"""Exception hierarchy of the TeleQontrol protocol core."""

from __future__ import annotations


class TeleQontrolError(Exception):
    """Base class for all errors raised by the protocol core."""


class TvUnreachableError(TeleQontrolError):
    """The TV cannot be reached (powered off, network down, ADB timeout)."""


class TvAuthError(TeleQontrolError):
    """The TV rejected the ADB key (authorization pending or denied)."""


class BinderTransactionError(TeleQontrolError):
    """A Binder ``service call`` returned an exception header or garbage."""


class UnsupportedFeatureError(TeleQontrolError):
    """The feature is not supported (or not verified) for this device profile."""
