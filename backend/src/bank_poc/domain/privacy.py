"""Removal of personal data before transaction texts leave the computer."""

import re
from collections.abc import Iterable

from bank_poc.domain.categories import strip_accents

# Country code, check digits and a BBAN in groups of up to 4 characters. Only
# the first group (a bank code such as "BUKB") may be all letters, so words
# after the IBAN ("... DE ANA") are not swallowed.
_IBAN = re.compile(
    r"\b[A-Z]{2}\d{2} ?[A-Z0-9]{4}"
    r"(?: ?(?=[A-Z0-9]{0,3}\d)[A-Z0-9]{4}){2,6}"
    r"(?: ?(?=[A-Z0-9]{0,2}\d)[A-Z0-9]{1,3})?\b"
)
# Card, account and reference numbers (also masked ones, e.g. 5402XXXXXXXX1234)
_LONG_NUMBER = re.compile(r"\b(?=[\dX*]*\d{4})[\dX*]{8,}\b", re.IGNORECASE)


class Redactor:
    """Masks IBANs, long numbers and the given terms (e.g. the holder's name)."""

    def __init__(self, terms: Iterable[str] = ()) -> None:
        variants = {
            variant
            for term in terms
            if term.strip()
            for variant in (term.strip(), strip_accents(term.strip()))
        }
        # Longest first so "Ana María" wins over "Ana"
        alternatives = sorted(variants, key=len, reverse=True)
        self._terms = (
            re.compile(
                r"\b(?:" + "|".join(re.escape(t) for t in alternatives) + r")\b",
                re.IGNORECASE,
            )
            if alternatives
            else None
        )

    def __call__(self, text: str) -> str:
        text = _IBAN.sub("[IBAN]", text)
        text = _LONG_NUMBER.sub("[NUM]", text)
        if self._terms is not None:
            text = self._terms.sub("[TITULAR]", text)
        return " ".join(text.split())
