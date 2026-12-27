"""
Tests specific to the native implementation. The behaviour of difflib itself is tested by
test_difflib.py, which is copied from CPython.
"""

from __future__ import annotations

import copy
import difflib
import doctest
import heapq
import pickle
import random
import string
import threading
import unittest

import cydifflib


def random_case(rng):
    alphabet = rng.choice(["ab", "abc ", "abcdefgh ", string.printable, "aé€\U0001f600 "])
    length = rng.choice([0, 1, 2, 5, 20, 70, 250, 600])

    def sequence():
        return "".join(rng.choice(alphabet) for _ in range(rng.randint(0, length)))

    a = sequence()
    b = sequence()
    if rng.random() < 0.5:
        # similar sequences with long common runs
        b = list(a)
        for _ in range(rng.randint(0, 6)):
            pos = rng.randint(0, len(b))
            b[pos : pos + rng.randint(0, 10)] = sequence()[: rng.randint(0, 10)]
        b = "".join(b)

    convert = rng.choice(
        [
            lambda x: x,
            list,
            tuple,
            lambda x: x.encode(),
            lambda x: [x[i : i + 2] for i in range(0, len(x), 2)],
        ]
    )
    a, b = convert(a), convert(b)
    if isinstance(b, list) and rng.random() < 0.2:
        a = "".join(a)

    isjunk = rng.choice([None, None, lambda x: x in (" ", 32, "  "), lambda x: x in ("a", 97), lambda _: True])
    return isjunk, a, b, rng.random() < 0.7


def get_close_matches(word, possibilities, n, cutoff, autojunk):
    """difflib.get_close_matches, which only has an autojunk argument in Python 3.15+"""
    matcher = difflib.SequenceMatcher(autojunk=autojunk)
    matcher.set_seq2(word)
    result = []
    for x in possibilities:
        matcher.set_seq1(x)
        if matcher.ratio() >= cutoff:
            result.append((matcher.ratio(), x))

    return [x for _, x in heapq.nlargest(n, result)]


class TestAgainstDifflib(unittest.TestCase):
    def assertSameResults(self, isjunk, a, b, autojunk, rng):
        expected = difflib.SequenceMatcher(isjunk, a, b, autojunk)
        result = cydifflib.SequenceMatcher(isjunk, a, b, autojunk)
        msg = f"{a=!r} {b=!r} {autojunk=}"

        self.assertEqual(result.quick_ratio(), expected.quick_ratio(), msg)
        self.assertEqual(result.get_matching_blocks(), expected.get_matching_blocks(), msg)
        self.assertEqual(result.get_opcodes(), expected.get_opcodes(), msg)
        self.assertEqual(result.ratio(), expected.ratio(), msg)

        for _ in range(3):
            alo = rng.randint(0, len(a))
            blo = rng.randint(0, len(b))
            bounds = (alo, rng.randint(alo, len(a)), blo, rng.randint(blo, len(b)))
            self.assertEqual(
                result.find_longest_match(*bounds), expected.find_longest_match(*bounds), f"{msg} {bounds=}"
            )

        self.assertEqual(result.bjunk, expected.bjunk, msg)
        self.assertEqual(result.bpopular, expected.bpopular, msg)
        self.assertEqual(list(result.b2j.items()), list(expected.b2j.items()), msg)
        self.assertEqual(result.fullbcount, expected.fullbcount, msg)

    def test_random(self):
        rng = random.Random(42)
        for _ in range(3000):
            self.assertSameResults(*random_case(rng), rng)

    def test_get_close_matches(self):
        rng = random.Random(42)
        for _ in range(600):
            # short words over a small alphabet, to produce many ties and duplicates. The wide
            # characters cover all string representations
            alphabet = rng.choice(["ab", "abcde", "abé€", "ab\U0001f600"])
            length = rng.choice([3, 8, 80, 300])
            words = ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, length))) for _ in range(30)]
            word = words.pop()
            n = rng.choice([1, 2, 5, 50])
            cutoff = rng.choice([0.0, 0.3, 0.6, 2 / 3, 0.9, 1.0])
            autojunk = rng.random() < 0.5
            self.assertEqual(
                cydifflib.get_close_matches(word, iter(words), n, cutoff, autojunk=autojunk),
                get_close_matches(word, words, n, cutoff, autojunk),
                f"{word=!r} {words=!r} {n=} {cutoff=} {autojunk=}",
            )

    def test_get_close_matches_other_types(self):
        words = [["a", "b"], "abc", ("a", "b", "c", "d"), "xyz"]
        self.assertEqual(
            cydifflib.get_close_matches("ab", words, 4, 0.1),
            difflib.get_close_matches("ab", words, 4, 0.1),
        )

    def test_get_close_matches_long_word(self):
        word = "abcde€" * 60
        words = [word[1:], word[::-1], "xyz"]
        for autojunk in (True, False):
            self.assertEqual(
                cydifflib.get_close_matches(word, words, autojunk=autojunk),
                get_close_matches(word, words, 3, 0.6, autojunk),
            )

    def test_regression_issue3(self):
        a = "计算:[小题]根号81+-273+-3分之22;[小题]-273+根号9-4分之1×根号0.16."
        b = "已知3x+1的算术平方根是4,x+2y的立方根是-1,(1)求x、y的值；(2)求2x-5y的平方根."
        self.assertEqual(cydifflib.SequenceMatcher(None, a, b).ratio(), 0.12)


def is_space(x):
    # module level, since lambdas can not be pickled
    return x in (" ", 32)


class TestDropIn(unittest.TestCase):
    def test_arbitrary_elements(self):
        nan = float("nan")
        for a, b in [
            ([nan, 1, nan], [nan, 1, nan]),
            ([1, 1.0, True], [True, 1, 1.0]),
            ([(1, 2), None, "a"], [None, (1, 2), "a"]),
            (range(10), range(3, 8)),
        ]:
            self.assertEqual(
                cydifflib.SequenceMatcher(None, a, b).get_matching_blocks(),
                difflib.SequenceMatcher(None, a, b).get_matching_blocks(),
            )

    def test_characters_outside_of_latin1(self):
        # b only contains latin-1 characters, so lookups of the other ones hit an empty hashmap
        args = (lambda x: x == " ", "a€\U0001f600 b c", "a b c")
        sm = cydifflib.SequenceMatcher(*args)
        self.assertEqual(sm.get_matching_blocks(), difflib.SequenceMatcher(*args).get_matching_blocks())

    def test_unhashable_elements(self):
        for a, b in [([[1]], [1]), ([1], [[1]])]:
            with self.assertRaises(TypeError):
                cydifflib.SequenceMatcher(None, a, b).ratio()
            with self.assertRaises(TypeError):
                cydifflib.SequenceMatcher(None, a, b).quick_ratio()

    def test_out_of_range(self):
        for bounds in [(0, 10, 0, 3), (-2, 3, 0, 3), (2, 1, 0, 3), (0, 3, 0, 10)]:

            def call(module, bounds=bounds):
                try:
                    return module.SequenceMatcher(None, "abc", "abc").find_longest_match(*bounds)
                except IndexError:
                    return IndexError

            self.assertEqual(call(cydifflib), call(difflib), bounds)

    def test_b_modified_after_set_seq2(self):
        results = []
        for module in (cydifflib, difflib):
            b = ["a", "b", "c"]
            sm = module.SequenceMatcher(None, ["a", "b", "c", "d"], b)
            b.append("d")
            results.append(sm.get_matching_blocks())

        self.assertEqual(*results)

    def test_native_implementation_is_used(self):
        sm = cydifflib.SequenceMatcher(None, "abxcd", "abcd")
        sm.get_matching_blocks()
        sm.find_longest_match()
        sm.quick_ratio()
        # the Python code would have created these
        self.assertIsNone(sm._b2j)
        self.assertIsNone(sm._fullbcount)

    def test_pickle_match(self):
        match = cydifflib.Match(1, 2, 3)
        self.assertEqual(pickle.loads(pickle.dumps(match)), match)

    def test_override_find_longest_match(self):
        calls = []

        class Matcher(cydifflib.SequenceMatcher):
            def find_longest_match(self, *args):
                calls.append(args)
                return super().find_longest_match(*args)

        sm = Matcher(None, "abxcd", "abcd")
        self.assertEqual(sm.ratio(), 8 / 9)
        self.assertTrue(calls)

    def test_copy_and_pickle(self):
        for b in ["private volatile Thread currentThread;" * 10, b"abc abc", ["a", "b", " ", "a"]]:
            sm = cydifflib.SequenceMatcher(is_space, b[1:], b)
            expected = sm.get_opcodes()
            for other in (copy.copy(sm), copy.deepcopy(sm), pickle.loads(pickle.dumps(sm))):
                other.set_seq1(b[1:])
                other.matching_blocks = other.opcodes = None
                self.assertEqual(other.get_opcodes(), expected)
                self.assertEqual(other.b2j, sm.b2j)

    def test_shared_between_threads(self):
        sm = cydifflib.SequenceMatcher(None, "abcd" * 500, "abdc" * 500, autojunk=False)
        expected = sm.find_longest_match()
        errors = []

        def work():
            for i in range(200):
                if sm.find_longest_match() != expected:
                    errors.append(i)
                sm.quick_ratio()

        threads = [threading.Thread(target=work) for _ in range(8)]
        started = []
        try:
            for thread in threads:
                thread.start()
                started.append(thread)
        except RuntimeError:
            # e.g. pyodide, which can not start threads
            self.skipTest("can not start enough Python threads")
        finally:
            for thread in started:
                thread.join()

        self.assertEqual(errors, [])


def test_doctests():
    assert doctest.testmod(cydifflib._difflib).failed == 0


if __name__ == "__main__":
    unittest.main()
