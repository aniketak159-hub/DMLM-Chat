#!/usr/bin/env python3
"""
Simple regex-based tokenizer utility
Splits text into words and punctuation tokens
"""

import re


def tokenize(text: str) -> list[str]:
    """
    Split text into word and punctuation tokens.

    Args:
        text: Input string to tokenize

    Returns:
        List of tokens (words and punctuation as separate tokens)

    Example:
        >>> tokenize("Hello, world!")
        ['Hello', ',', 'world', '!']
    """
    return re.findall(r"\w+|[^\w\s]", text, flags=re.UNICODE)


def token_count(text: str) -> int:
    """Return the number of tokens in text."""
    return len(tokenize(text))


if __name__ == "__main__":
    # Demo
    text = "Hello, world! This is a simple tokenizer."
    tokens = tokenize(text)
    print(tokens)
    print("Token count:", token_count(text))