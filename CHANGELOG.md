# Changelog

## [2.0.0] - 2026-12-27
### Changed
- drop support for Python 3.9 and 3.10
- drop 32 bit x86 linux wheels
- upgrade to `Cython>=3.1.6`
- match the behavior of the latest version of `difflib`. In particular `Differ`, `ndiff` and `HtmlDiff` produce
  different output for replaced blocks, and `HtmlDiff` generates HTML5
- rewrite the matching algorithm, which makes it a lot faster for long sequences
- speed up `get_close_matches` for strings

### Added
- add support for Python 3.14 and 3.15
- add android, ios, pyodide, armv7l and riscv64 wheels
- add support for free-threaded Python without enabling the GIL
- add the `autojunk` and `color` arguments of newer `difflib` versions

## [1.2.0] - 2025-04-11
### Changed
- drop support for Python 3.8
- drop support for Python 3.9
- add support for Python 3.13
- switch from `scikit-build` to `scikit-build-core`

## [1.1.0] - 2024-02-03
### Changed
- drop support for Python 3.6
- drop support for Python 3.7
- add support for Python 3.12
