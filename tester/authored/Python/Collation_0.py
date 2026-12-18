#!/usr/bin/env -S python3 -B
# -*- mode: python; coding: utf-8; python-indent-offset: 2; indent-tabs-mode: nil -*-
"""
Collation_0

Tests of Collation.py, library order.

  character__class      punctuation and space 0, digits 1, letters 2, in any script
  library_order         one list; punctuation together, then digits, then
                        letters; case folded, a capital before its small letter

Run from the tester role: Collation_0.py run.
"""

import sys ,os

sys.path.insert(0 ,os.path.join(os.environ.get("REPO_HOME" ,os.path.join(os.path.dirname(os.path.realpath(__file__)) ,"../../.."))
                                ,"consumer" ,"Account_Tree"))

import Mosaic
from Mosaic import Quantifier
import Collation

def test_character__class_0(io):
  "the class of each kind of character"
  c = Collation.character__class
  return Quantifier.all([
    [c(x) for x in "-_.· "] == [0 ,0 ,0 ,0 ,0]
    ,[c(x) for x in "09٣"] == [1 ,1 ,1]
    ,[c(x) for x in "aZé名ア"] == [2 ,2 ,2 ,2 ,2]
  ])

def test_library_order_0(io):
  "names sorted in library order"
  names = ["banana" ,"Apple" ,"apple" ,"2026 move" ,"_draft" ,"-x" ,"b·c" ,"bc" ,"Zed" ,"名前" ,"a-b" ,"a_b" ,"ab" ,"a1"]
  return Quantifier.all([
    sorted(names ,key=Collation.library_order)
      == ["-x" ,"_draft" ,"2026 move" ,"a-b" ,"a_b" ,"a1" ,"ab" ,"Apple" ,"apple" ,"b·c" ,"banana" ,"bc" ,"Zed" ,"名前"]
    # a capital before the small letter of the same letter, never before another letter
    ,sorted(["b" ,"B" ,"a" ,"A"] ,key=Collation.library_order) == ["A" ,"a" ,"B" ,"b"]
  ])

if __name__ == "__main__":
  sys.exit(Mosaic.Testbench.CLI(sys.modules[__name__]))
