"""
Generates the benchmark chart used in the README.

It compares difflib, cdifflib and CyDifflib on real edits: the Python files of the standard library
which changed between two CPython releases. All libraries are used with their default arguments and
have to return the same results.

cdifflib only provides a SequenceMatcher, so for both it and difflib the functions of difflib are
used, with difflib.SequenceMatcher replaced in the case of cdifflib.

Usage::

    pip install cydifflib cdifflib matplotlib
    python bench/benchmark.py [--output bench/CyDifflib.svg]
"""

from __future__ import annotations

import argparse
import difflib
import io
import platform
import random
import re
import string
import tarfile
import urllib.request
from contextlib import contextmanager
from functools import partial
from importlib.metadata import version
from pathlib import Path
from timeit import default_timer

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
from cdifflib import CSequenceMatcher

import cydifflib

OLD_TAG = "v3.13.0"
NEW_TAG = "v3.14.0"
SEED = 18
N_QUERIES = 20
REPEATS = 3

COLORS = {"difflib": "xkcd:coral", "cdifflib": "#6495ed", "CyDifflib": "#2e5cb8"}


def load_sources(tag: str) -> dict[str, str]:
    """the Python files of the standard library of a CPython release, without its tests"""
    url = f"https://github.com/python/cpython/archive/refs/tags/{tag}.tar.gz"
    with urllib.request.urlopen(url) as response:
        archive = io.BytesIO(response.read())

    sources = {}
    with tarfile.open(fileobj=archive, mode="r:gz") as tar:
        for member in tar:
            path = member.name.split("/", 1)[-1]
            parts = path.split("/")
            if not member.isfile() or parts[0] != "Lib" or not path.endswith(".py"):
                continue
            if {"test", "tests", "idle_test"} & set(parts):
                continue
            sources[path] = tar.extractfile(member).read().decode("utf-8", errors="replace")

    return sources


def changed_files() -> list[tuple[list[str], list[str]]]:
    old = load_sources(OLD_TAG)
    new = load_sources(NEW_TAG)
    return [
        (old[path].splitlines(keepends=True), new[path].splitlines(keepends=True))
        for path in sorted(old.keys() & new.keys())
        if old[path] != new[path]
    ]


def changed_lines(files) -> list[tuple[str, str]]:
    pairs = []
    for a, b in files:
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b).get_opcodes():
            if tag == "replace":
                pairs.extend(zip(a[i1:i2], b[j1:j2], strict=False))

    return pairs


def misspelled_identifiers(files) -> tuple[list[str], list[str]]:
    identifiers = sorted({name for a, _ in files for line in a for name in re.findall(r"[A-Za-z_]\w{2,}", line)})

    rng = random.Random(SEED)
    queries = []
    for name in rng.sample([name for name in identifiers if len(name) >= 5], N_QUERIES):
        pos = rng.randrange(len(name))
        replacement = rng.choice(["", rng.choice(string.ascii_lowercase), name[pos] * 2])
        queries.append(name[:pos] + replacement + name[pos + 1 :])

    return queries, identifiers


@contextmanager
def replaced_matcher(matcher):
    original = difflib.SequenceMatcher
    difflib.SequenceMatcher = matcher
    try:
        yield
    finally:
        difflib.SequenceMatcher = original


def tasks():
    files = changed_files()
    lines = changed_lines(files)
    queries, identifiers = misspelled_identifiers(files)

    def line_diff(module):
        return [list(module.unified_diff(a, b)) for a, b in files]

    def intraline_diff(module):
        return [module.SequenceMatcher(None, a, b).get_opcodes() for a, b in lines]

    def ndiff(module):
        return [list(module.ndiff(a, b)) for a, b in files]

    def close_matches(module):
        return [module.get_close_matches(query, identifiers) for query in queries]

    return [
        (f"unified_diff\n{len(files)} changed files", line_diff),
        (f"get_opcodes\n{len(lines):,} changed lines", intraline_diff),
        (f"ndiff\n{len(files)} changed files", ndiff),
        (f"get_close_matches\n{N_QUERIES} typos in {len(identifiers):,} identifiers", close_matches),
    ]


def best_time(func):
    times = []
    for _ in range(REPEATS):
        start = default_timer()
        result = func()
        times.append(default_timer() - start)

    return min(times), result


def run() -> list[tuple[str, dict[str, float]]]:
    implementations = [
        ("difflib", difflib, difflib.SequenceMatcher),
        ("cdifflib", difflib, CSequenceMatcher),
        ("CyDifflib", cydifflib, difflib.SequenceMatcher),
    ]

    results = []
    for title, task in tasks():
        print(title)
        times = {}
        expected = None
        for name, module, matcher in implementations:
            with replaced_matcher(matcher):
                times[name], result = best_time(partial(task, module))

            # cdifflib returns matches as plain tuples
            result = [[tuple(x) if isinstance(x, tuple) else x for x in part] for part in result]
            if expected is None:
                expected = result
            elif result != expected:
                msg = f"{name} returns different results than difflib"
                raise RuntimeError(msg)

            print(f"{name:>12}: {times[name] * 1000:10.1f} ms")

        results.append((title, times))

    return results


def format_time(seconds: float) -> str:
    if seconds >= 1:
        return f"{seconds:.1f} s"
    return f"{seconds * 1000:.0f} ms"


def plot(results: list[tuple[str, dict[str, float]]], output) -> None:
    plt.rc("font", size=12)
    fig, axes = plt.subplots(2, 2, figsize=(10, 7))

    for ax, (title, times) in zip(axes.flat, results, strict=True):
        names = list(times)
        values = [times[name] for name in names]
        bars = ax.bar(names, values, color=[COLORS[name] for name in names], width=0.6)

        for bar, name in zip(bars, names, strict=True):
            label = format_time(times[name])
            if name != "difflib":
                label = f"{times['difflib'] / times[name]:.1f}x\n{label}"
            ax.annotate(
                label,
                xy=(bar.get_x() + bar.get_width() / 2, bar.get_height()),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
            )

        ax.set_title(title, fontsize=13, pad=10)
        ax.set_ylim(top=max(values) * 1.3)
        ax.set_yticks([])
        ax.tick_params(bottom=False)
        ax.spines[["top", "right", "left"]].set_visible(False)

    fig.suptitle("Time per task, the shorter the better (speedup over difflib)", fontsize=15)
    footer = (
        f"Changes to the standard library from CPython {OLD_TAG} to {NEW_TAG}; "
        f"Python {platform.python_version()} on {platform.system()} ({platform.machine()}), "
        f"cdifflib {version('cdifflib')}"
    )
    fig.text(0.99, 0.008, footer, ha="right", va="bottom", fontsize=8, color="gray")
    fig.tight_layout(rect=(0, 0.02, 1, 0.98), h_pad=2.5, w_pad=3)
    fig.savefig(output, format="svg")
    print(f"saved {output}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", default=Path(__file__).parent / "CyDifflib.svg", help="path of the generated SVG")
    args = parser.parse_args()

    plot(run(), args.output)


if __name__ == "__main__":
    main()
