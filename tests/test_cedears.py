"""Tests for the CEDEAR whitelist and ticker resolution."""

import pytest

from orquestacion.cedears import is_supported, list_supported_tickers, resolve_ticker


class TestResolveTicker:
    """Mapping CEDEAR tickers to US underlyings."""

    def test_meta_resolves_to_META(self) -> None:
        us, name = resolve_ticker("META")
        assert us == "META"
        assert "Meta" in name

    def test_case_insensitive(self) -> None:
        us, name = resolve_ticker("meta")
        assert us == "META"

    def test_tsla_resolves_to_TSLA(self) -> None:
        us, name = resolve_ticker("TSLA")
        assert us == "TSLA"
        assert "Tesla" in name

    def test_ko_resolves_to_KO(self) -> None:
        us, name = resolve_ticker("KO")
        assert us == "KO"

    def test_aapl_resolves_to_AAPL(self) -> None:
        us, name = resolve_ticker("AAPL")
        assert us == "AAPL"

    def test_lowercase_with_spaces(self) -> None:
        us, name = resolve_ticker("  aapl  ")
        assert us == "AAPL"

    def test_unknown_ticker_raises(self) -> None:
        with pytest.raises(ValueError, match="No tengo datos para XYZ"):
            resolve_ticker("XYZ")

    def test_unknown_ticker_shows_available(self) -> None:
        with pytest.raises(ValueError) as exc:
            resolve_ticker("ZZZZ")
        assert "Tickers disponibles" in str(exc.value)

    def test_argentine_cedears(self) -> None:
        us, name = resolve_ticker("GGAL")
        assert us == "GGAL"
        assert "Galicia" in name

        us, name = resolve_ticker("YPFD")
        assert us == "YPF"

    def test_metc_alternative(self) -> None:
        us, name = resolve_ticker("METC")
        assert us == "META"  # maps to same underlying


class TestIsSupported:
    """Quick yes/no ticker support check."""

    def test_supported_returns_true(self) -> None:
        assert is_supported("META") is True
        assert is_supported("ko") is True

    def test_unsupported_returns_false(self) -> None:
        assert is_supported("NOTATICKER") is False
        assert is_supported("") is False


class TestListSupported:
    """Listing all supported CEDEARs."""

    def test_returns_sorted_list(self) -> None:
        tickers = list_supported_tickers()
        assert len(tickers) > 30
        assert tickers == sorted(tickers)
        assert "META" in tickers
        assert "SPY" in tickers

    def test_all_entries_are_valid(self) -> None:
        for ticker in list_supported_tickers():
            assert is_supported(ticker)
            resolve_ticker(ticker)  # should not raise
