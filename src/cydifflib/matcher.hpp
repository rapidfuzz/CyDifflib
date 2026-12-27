/* SPDX-License-Identifier: MIT */
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <vector>

#include <rapidfuzz/details/GrowingHashmap.hpp>
#include <rapidfuzz/distance/LCSseq.hpp>

enum : uint8_t {
    ELEM_INDEXED = 1, /* part of b2j */
    ELEM_JUNK = 2     /* part of bjunk */
};

struct Block {
    ptrdiff_t a;
    ptrdiff_t b;
    ptrdiff_t size;
};

/* code point -> element id + 1, 0 when missing */
using CharMap = rapidfuzz::detail::HybridGrowingHashmap<uint32_t, int32_t>;

/* data derived from b, immutable after construction */
struct BData {
    std::vector<int32_t> ids;   /* element id of b[j] */
    std::vector<int32_t> keys;  /* ids[j] when b[j] is in b2j, -2 otherwise */
    std::vector<int32_t> start; /* positions[start[id]:start[id + 1]] are the sorted indexes of id */
    std::vector<int32_t> positions;
    std::vector<uint8_t> flags; /* per element id */

    int32_t count(int32_t id) const
    {
        return start[id + 1] - start[id];
    }

    void build_positions(size_t id_count)
    {
        start.assign(id_count + 1, 0);
        flags.assign(id_count, ELEM_INDEXED);
        for (int32_t id : ids)
            start[id + 1]++;

        for (size_t i = 1; i < start.size(); ++i)
            start[i] += start[i - 1];

        std::vector<int32_t> next(start.begin(), start.end() - 1);
        positions.resize(ids.size());
        for (size_t j = 0; j < ids.size(); ++j)
            positions[next[ids[j]]++] = static_cast<int32_t>(j);
    }

    void build_keys()
    {
        keys.resize(ids.size());
        for (size_t j = 0; j < ids.size(); ++j)
            keys[j] = (flags[ids[j]] & ELEM_INDEXED) ? ids[j] : -2;
    }
};

/* (part of) a translated into element ids of b */
struct AData {
    std::vector<int32_t> ids;  /* element id of a[i], -1 when it does not appear in b */
    std::vector<int32_t> keys; /* ids[i] when a[i] is in b2j, -1 otherwise */

    void reserve(size_t size)
    {
        ids.reserve(size);
        keys.reserve(size);
    }

    void push_back(const BData& b, int32_t id)
    {
        ids.push_back(id);
        keys.push_back((id >= 0 && (b.flags[id] & ELEM_INDEXED)) ? id : -1);
    }
};

/*
 * Longest run of b2j elements with a[i:i+k] == b[j:j+k], ties broken by smallest i, then j
 * (like difflib).
 *
 * A run longer than `best` covers more than `best` rows of a, so only one seed row every
 * `best + 1` rows has to be checked. We pick the rarest element in the window, to avoid very
 * common ones like empty lines.
 */
inline Block longest_run(const AData& a, const BData& b, ptrdiff_t alo, ptrdiff_t ahi, ptrdiff_t blo,
                         ptrdiff_t bhi)
{
    const int32_t* akeys = a.keys.data();
    const int32_t* bkeys = b.keys.data();
    Block best = {alo, blo, 0};
    const ptrdiff_t limit = std::min(ahi - alo, bhi - blo);
    ptrdiff_t prev = alo - 1;

    while (best.size < limit && prev + best.size + 1 < ahi) {
        ptrdiff_t last = prev + best.size + 1;
        ptrdiff_t row = last;
        int32_t rarest = INT32_MAX;
        /* upper half only, to guarantee progress */
        for (ptrdiff_t i = last; i > prev + best.size / 2; --i) {
            int32_t id = akeys[i];
            int32_t count = (id < 0) ? 0 : b.count(id);
            if (count < rarest) {
                rarest = count;
                row = i;
                if (count == 0) break;
            }
        }
        prev = row;
        if (rarest == 0) continue;

        int32_t id = akeys[row];
        const int32_t* first = b.positions.data() + b.start[id];
        const int32_t* end = b.positions.data() + b.start[id + 1];
        if (*first < blo) first = std::lower_bound(first, end, static_cast<int32_t>(blo));

        for (; first != end && *first < bhi; ++first) {
            ptrdiff_t j = *first;
            ptrdiff_t back = 0;
            ptrdiff_t max_back = std::min(row - alo, j - blo);
            while (back < max_back && akeys[row - back - 1] == bkeys[j - back - 1])
                back++;

            ptrdiff_t s = row - back;
            ptrdiff_t t = j - back;
            bool wins_tie = s < best.a || (s == best.a && t < best.b);
            ptrdiff_t needed = std::max<ptrdiff_t>(wins_tie ? best.size : best.size + 1, 1);
            if (s + needed > ahi || t + needed > bhi) continue;
            /* cheaply reject most short candidates */
            if (akeys[s + needed - 1] != bkeys[t + needed - 1]) continue;

            ptrdiff_t size = back + 1;
            ptrdiff_t max_size = std::min(ahi - s, bhi - t);
            while (size < max_size && akeys[s + size] == bkeys[t + size])
                size++;

            if (size >= needed) best = {s, t, size};
        }
    }

    return best;
}

/* difflib.SequenceMatcher.find_longest_match */
inline Block find_longest_match_impl(const AData& a, const BData& b, ptrdiff_t alo, ptrdiff_t ahi, ptrdiff_t blo,
                                     ptrdiff_t bhi)
{
    Block m = longest_run(a, b, alo, ahi, blo, bhi);

    auto extend = [&](bool junk) {
        auto matches = [&](ptrdiff_t i, ptrdiff_t j) {
            return a.ids[i] == b.ids[j] && ((b.flags[b.ids[j]] & ELEM_JUNK) != 0) == junk;
        };
        while (m.a > alo && m.b > blo && matches(m.a - 1, m.b - 1)) {
            m.a--;
            m.b--;
            m.size++;
        }
        while (m.a + m.size < ahi && m.b + m.size < bhi && matches(m.a + m.size, m.b + m.size))
            m.size++;
    };

    /* first extend by popular elements, then by junk */
    extend(false);
    extend(true);
    return m;
}

/* difflib.SequenceMatcher.get_matching_blocks, without the final sentinel */
inline std::vector<Block> matching_blocks_impl(const AData& a, const BData& b)
{
    struct Range {
        ptrdiff_t alo, ahi, blo, bhi;
    };

    std::vector<Range> queue = {{0, static_cast<ptrdiff_t>(a.ids.size()), 0, static_cast<ptrdiff_t>(b.ids.size())}};
    std::vector<Block> blocks;

    while (!queue.empty()) {
        Range r = queue.back();
        queue.pop_back();

        Block m = find_longest_match_impl(a, b, r.alo, r.ahi, r.blo, r.bhi);
        if (m.size == 0) continue;

        blocks.push_back(m);
        if (r.alo < m.a && r.blo < m.b) queue.push_back({r.alo, m.a, r.blo, m.b});
        if (m.a + m.size < r.ahi && m.b + m.size < r.bhi)
            queue.push_back({m.a + m.size, r.ahi, m.b + m.size, r.bhi});
    }

    /* blocks never overlap */
    std::sort(blocks.begin(), blocks.end(), [](const Block& x, const Block& y) { return x.a < y.a; });

    /* merge adjacent blocks */
    size_t out = 0;
    for (size_t i = 1; i < blocks.size(); ++i) {
        Block& prev = blocks[out];
        if (prev.a + prev.size == blocks[i].a && prev.b + prev.size == blocks[i].b)
            prev.size += blocks[i].size;
        else
            blocks[++out] = blocks[i];
    }
    if (!blocks.empty()) blocks.resize(out + 1);

    return blocks;
}

/*
 * Upper bound for ratio() against a fixed b. The matching blocks are a common subsequence,
 * so 2 * LCS / length is never smaller than ratio().
 */
class RatioBound {
public:
    template <typename InputIt>
    RatioBound(InputIt first, InputIt last) : m_size(static_cast<size_t>(last - first)), m_lcs(first, last)
    {}

    /* returns -1 when the bound is below cutoff */
    template <typename CharT>
    double operator()(const CharT* a, size_t size, double cutoff) const
    {
        size_t total = m_size + size;
        if (!total) return 1.0;

        /* rounded down with some slack, the exact comparison happens below */
        double min_lcs = cutoff * static_cast<double>(total) / 2.0 - 1.0;
        size_t score_cutoff = (min_lcs > 0) ? static_cast<size_t>(min_lcs) : 0;
        size_t lcs = m_lcs.similarity(a, a + size, score_cutoff);
        double bound = 2.0 * static_cast<double>(lcs) / static_cast<double>(total);
        return (bound >= cutoff) ? bound : -1.0;
    }

private:
    size_t m_size;
    rapidfuzz::CachedLCSseq<uint32_t> m_lcs;
};
