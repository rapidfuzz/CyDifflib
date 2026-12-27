# Native parts of difflib, included by _difflib.pyx.
# A BIndex is immutable once built (vocab is created under a lock), so threads can share it.

cimport cython
from cpython.object cimport Py_EQ, PyObject_RichCompare
from cpython.unicode cimport (
    PyUnicode_1BYTE_KIND,
    PyUnicode_2BYTE_KIND,
    PyUnicode_DATA,
    PyUnicode_KIND,
)
from libc.stdint cimport int32_t, uint8_t, uint16_t, uint32_t
from libcpp.vector cimport vector


cdef extern from "matcher.hpp" nogil:
    cdef uint8_t ELEM_INDEXED
    cdef uint8_t ELEM_JUNK

    cdef cppclass Block:
        Py_ssize_t a
        Py_ssize_t b
        Py_ssize_t size

    cdef cppclass CharMap:
        int32_t get(uint32_t)
        int32_t& operator[](uint32_t)

    cdef cppclass BData:
        vector[int32_t] ids
        vector[int32_t] keys
        vector[int32_t] start
        vector[int32_t] positions
        vector[uint8_t] flags
        int32_t count(int32_t)
        void build_positions(size_t) except +
        void build_keys() except +

    cdef cppclass AData:
        void reserve(size_t) except +
        void push_back(const BData&, int32_t) except +

    Block find_longest_match_impl(
        const AData&, const BData&, Py_ssize_t, Py_ssize_t, Py_ssize_t, Py_ssize_t) except +
    vector[Block] matching_blocks_impl(const AData&, const BData&) except +

    cdef cppclass CppRatioBound "RatioBound":
        CppRatioBound(const uint32_t*, const uint32_t*) except +
        double call "operator()"[CharT](const CharT*, size_t, double) except +


cdef enum:
    KIND_OBJECT
    KIND_STR
    KIND_BYTES


cdef class BIndex:
    cdef BData data
    cdef CharMap chars      # code point -> id + 1
    cdef list elements      # element object per id (only for KIND_OBJECT)
    cdef vector[uint32_t] codes  # code point per id (only for KIND_STR / KIND_BYTES)
    cdef dict vocab         # element -> id, built lazily for KIND_STR / KIND_BYTES
    cdef int kind
    cdef readonly Py_ssize_t lb
    # False when comparing element ids is not enough, so the Python code has to be used
    cdef readonly bint exact

    cdef Py_ssize_t id_count(self):
        return <Py_ssize_t>self.data.start.size() - 1

    cdef object element(self, Py_ssize_t idx):
        if self.kind == KIND_STR:
            return chr(self.codes[idx])
        if self.kind == KIND_BYTES:
            return <int>self.codes[idx]
        return self.elements[idx]

    cdef dict get_vocab(self):
        cdef Py_ssize_t i
        cdef dict vocab

        with cython.critical_section(self):
            if self.vocab is None:
                vocab = {}
                for i in range(self.id_count()):
                    vocab[self.element(i)] = i
                self.vocab = vocab

            return self.vocab

    cdef int encode(self, object a, Py_ssize_t start, Py_ssize_t end, AData& out) except -1:
        cdef Py_ssize_t i
        cdef str a_str
        cdef bytes a_bytes
        cdef const unsigned char* a_data
        cdef dict vocab

        out.reserve(end - start)
        if self.kind == KIND_STR and type(a) is str:
            a_str = <str>a
            for i in range(start, end):
                out.push_back(self.data, self.chars.get(<uint32_t>a_str[i]) - 1)
        elif self.kind == KIND_BYTES and type(a) is bytes:
            a_bytes = <bytes>a
            a_data = a_bytes
            for i in range(start, end):
                out.push_back(self.data, self.chars.get(a_data[i]) - 1)
        else:
            vocab = self.get_vocab()
            for i in range(start, end):
                out.push_back(self.data, vocab.get(a[i], -1))

        return 0

    def find_longest_match(self, a, Py_ssize_t alo, Py_ssize_t ahi, Py_ssize_t blo, Py_ssize_t bhi):
        cdef AData a_data
        cdef Block block

        if not (0 <= alo <= ahi and 0 <= blo <= bhi <= self.lb):
            raise IndexError("range out of bounds")

        # only encode the requested range, so small ranges of long sequences stay cheap
        self.encode(a, alo, ahi, a_data)
        block = find_longest_match_impl(a_data, self.data, 0, ahi - alo, blo, bhi)
        return (block.a + alo, block.b, block.size)

    def matching_blocks(self, a, Py_ssize_t la):
        """matching blocks without the final sentinel"""
        cdef AData a_data
        cdef vector[Block] blocks
        cdef Block block

        self.encode(a, 0, la, a_data)
        blocks = matching_blocks_impl(a_data, self.data)
        return [(block.a, block.b, block.size) for block in blocks]

    def quick_matches(self, a):
        """size of the intersection of a and b viewed as multisets"""
        cdef vector[int32_t] used
        cdef Py_ssize_t matches = 0
        cdef int32_t idx
        cdef Py_UCS4 ch
        cdef dict vocab

        used.resize(self.id_count(), 0)
        if self.kind == KIND_STR and type(a) is str:
            for ch in <str>a:
                idx = self.chars.get(<uint32_t>ch) - 1
                if idx >= 0 and used[idx] < self.data.count(idx):
                    used[idx] += 1
                    matches += 1
        else:
            vocab = self.get_vocab()
            for elt in a:
                idx = vocab.get(elt, -1)
                if idx >= 0 and used[idx] < self.data.count(idx):
                    used[idx] += 1
                    matches += 1

        return matches

    def b2j(self):
        cdef Py_ssize_t i, j
        cdef dict result = {}

        for i in range(self.id_count()):
            if self.data.flags[i] & ELEM_INDEXED:
                result[self.element(i)] = [
                    self.data.positions[j] for j in range(self.data.start[i], self.data.start[i + 1])
                ]

        return result

    def fullbcount(self):
        cdef Py_ssize_t i
        return {self.element(i): self.data.count(i) for i in range(self.id_count())}

    def __reduce__(self):
        cdef Py_ssize_t i
        return (
            _restore_index,
            (
                self.kind,
                self.exact,
                [self.element(i) for i in range(self.id_count())],
                list(self.data.ids),
                bytes(self.data.flags),
            ),
        )


def _restore_index(int kind, bint exact, list elements, list ids, bytes flags):
    cdef BIndex index = BIndex()
    cdef Py_ssize_t i
    cdef uint32_t code

    index.kind = kind
    index.exact = exact
    index.lb = len(ids)
    index.data.ids = ids

    if kind == KIND_OBJECT:
        index.elements = elements
        index.vocab = {elt: i for i, elt in enumerate(elements)}
    else:
        for i in range(len(elements)):
            code = ord(elements[i]) if kind == KIND_STR else elements[i]
            index.codes.push_back(code)
            index.chars[code] = <int32_t>i + 1

    index.data.build_positions(len(elements))
    index.data.flags = flags
    index.data.build_keys()
    return index


cdef int add_char(BIndex index, uint32_t code) except -1:
    cdef int32_t idx = index.chars.get(code) - 1
    if idx < 0:
        idx = <int32_t>index.codes.size()
        index.chars[code] = idx + 1
        index.codes.push_back(code)

    index.data.ids.push_back(idx)
    return 0


def build_index(b, isjunk, autojunk):
    """returns (index of b, junk elements, popular elements)"""
    cdef BIndex index = BIndex()
    cdef Py_ssize_t n = len(b)
    cdef Py_ssize_t i, idx, ntest, id_count
    cdef Py_UCS4 ch
    cdef uint8_t byte
    cdef dict vocab
    cdef set junk = set()
    cdef set popular = set()

    if n >= 0x7FFFFFFF:
        raise OverflowError("sequences with 2**31 or more elements are not supported")

    index.exact = True
    if type(b) is str:
        index.kind = KIND_STR
        for ch in <str>b:
            add_char(index, <uint32_t>ch)
        id_count = index.codes.size()
    elif type(b) is bytes:
        index.kind = KIND_BYTES
        for byte in <bytes>b:
            add_char(index, byte)
        id_count = index.codes.size()
    else:
        index.kind = KIND_OBJECT
        index.vocab = vocab = {}
        index.elements = []
        for elt in b:
            found = vocab.get(elt)
            if found is None:
                idx = len(index.elements)
                vocab[elt] = idx
                index.elements.append(elt)
                # e.g. nan: found in a dict by identity, but not equal to itself
                if not (type(elt) is str or type(elt) is bytes or type(elt) is int):
                    if not PyObject_RichCompare(elt, elt, Py_EQ):
                        index.exact = False
            else:
                idx = found
            index.data.ids.push_back(<int32_t>idx)
        id_count = len(index.elements)

    index.lb = <Py_ssize_t>index.data.ids.size()
    index.data.build_positions(id_count)

    if isjunk:
        for i in range(id_count):
            elt = index.element(i)
            if isjunk(elt):
                junk.add(elt)
                index.data.flags[i] = ELEM_JUNK

    if autojunk and n >= 200:
        ntest = n // 100 + 1
        for i in range(id_count):
            if not (index.data.flags[i] & ELEM_JUNK) and index.data.count(<int32_t>i) > ntest:
                popular.add(index.element(i))
                index.data.flags[i] = 0

    index.data.build_keys()
    return index, junk, popular


cdef class RatioBound:
    """upper bound for SequenceMatcher(None, a, word).ratio() with a fixed word"""

    cdef CppRatioBound* bound

    def __cinit__(self, str word):
        cdef vector[uint32_t] codes
        cdef Py_UCS4 ch

        codes.reserve(len(word))
        for ch in word:
            codes.push_back(<uint32_t>ch)

        self.bound = new CppRatioBound(codes.data(), codes.data() + codes.size())

    def __dealloc__(self):
        del self.bound

    cdef double get(self, str a, double cutoff) except? -2:
        """returns -1 when the bound is below cutoff"""
        cdef int kind = PyUnicode_KIND(a)
        cdef void* data = PyUnicode_DATA(a)

        if kind == PyUnicode_1BYTE_KIND:
            return self.bound.call(<const uint8_t*>data, len(a), cutoff)
        if kind == PyUnicode_2BYTE_KIND:
            return self.bound.call(<const uint16_t*>data, len(a), cutoff)
        return self.bound.call(<const uint32_t*>data, len(a), cutoff)
