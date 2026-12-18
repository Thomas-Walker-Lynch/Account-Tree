# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Collation - library order, for names in listings

  library_order(name)   the key that sorts names in library order

Library order is one list: directories are among the rest, not put first.
Names compare character by character, each character first by its class,
then by its letter with case folded:

  0  punctuation, symbols and space, so -, _, · and the like keep together
  1  digits
  2  letters, of any script

When two names differ in nothing but case, a capital comes before the small
letter of the same letter, and never before another letter: Apple, apple,
Banana. Ordering by character code instead scatters punctuation: - comes
before the digits, _ after the capitals, and · after every letter of the
Latin alphabet.
"""

import unicodedata


def character__class(c):
  "0 for punctuation, symbols and space, 1 for a digit, 2 for a letter"
  category = unicodedata.category(c)
  if category.startswith("L"):
    return 2
  if category.startswith("N"):
    return 1
  return 0

def library_order(name):
  "the key that puts name in library order among other names"
  return (tuple((character__class(c) ,c.casefold()) for c in name)
          ,tuple(c.islower() for c in name))
