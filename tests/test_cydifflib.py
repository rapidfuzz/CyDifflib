"""
Tests specific to cydifflib. The behaviour of difflib itself is tested by
test_difflib.py, which is copied from CPython.
"""

from __future__ import annotations

import copy
import doctest
import pickle
import unittest

import cydifflib


def is_space(x):
    # module level, since lambdas can not be pickled
    return x == " "


class TestCyDifflib(unittest.TestCase):
    def test_copy_and_pickle(self):
        sm = cydifflib.SequenceMatcher(is_space, "private Thread;", "private volatile Thread;")
        expected = sm.get_matching_blocks()
        for other in (copy.copy(sm), copy.deepcopy(sm), pickle.loads(pickle.dumps(sm))):
            self.assertEqual(other.get_matching_blocks(), expected)

    def test_pickle_match(self):
        match = cydifflib.Match(1, 2, 3)
        self.assertEqual(pickle.loads(pickle.dumps(match)), match)

    def test_regression_issue3(self):
        a = "计算:[小题]根号81+-273+-3分之22;[小题]-273+根号9-4分之1×根号0.16."
        b = "已知3x+1的算术平方根是4,x+2y的立方根是-1,(1)求x、y的值；(2)求2x-5y的平方根."
        self.assertEqual(cydifflib.SequenceMatcher(None, a, b).ratio(), 0.12)


def test_doctests():
    """pytest does not run the load_tests hook of test_difflib.py"""
    result = doctest.testmod(cydifflib._difflib)
    assert result.failed == 0
    assert result.attempted


if __name__ == "__main__":
    unittest.main()
