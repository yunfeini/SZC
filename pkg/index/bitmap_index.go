package index

import (
    "sync/atomic"
)

type BitmapIndex struct {
    words []uint64
    n     int
}

func NewBitmapIndex(n int) *BitmapIndex {
    w := (n + 63) / 64
    b := &BitmapIndex{words: make([]uint64, w), n: n}
    // set all bits
    for i := range b.words {
        b.words[i] = ^uint64(0)
    }
    // clear unused bits in last word
    rem := n % 64
    if rem != 0 {
        b.words[len(b.words)-1] = (uint64(1)<<rem - 1)
    }
    return b
}

func (b *BitmapIndex) SetBit(i int) {
    wi := i / 64
    off := uint(i % 64)
    mask := uint64(1) << off
    for {
        old := atomic.LoadUint64(&b.words[wi])
        newv := old | mask
        if atomic.CompareAndSwapUint64(&b.words[wi], old, newv) {
            return
        }
    }
}

func (b *BitmapIndex) ClearBit(i int) {
    wi := i / 64
    off := uint(i % 64)
    for {
        old := atomic.LoadUint64(&b.words[wi])
        newv := old & ^(uint64(1) << off)
        if atomic.CompareAndSwapUint64(&b.words[wi], old, newv) {
            return
        }
    }
}

// FindSetFrom tries to find a set bit starting from index start; returns -1 if none
func (b *BitmapIndex) FindSetFrom(start int) int {
    if b.n == 0 {
        return -1
    }
    w := start / 64
    off := start % 64
    // check starting word with mask
    nwords := len(b.words)
    for i := 0; i < nwords; i++ {
        wi := (w + i) % nwords
        word := atomic.LoadUint64(&b.words[wi])
        if i == 0 && off != 0 {
            word &= ^uint64(0) << uint(off)
        }
        if word != 0 {
            // find least significant set bit
            tz := bitsTrailingZeros64(word)
            idx := wi*64 + tz
            if idx >= b.n {
                return -1
            }
            return idx
        }
    }
    return -1
}

func bitsTrailingZeros64(x uint64) int {
    // fallback portable impl
    if x == 0 {
        return 64
    }
    n := 0
    for (x & 1) == 0 {
        n++
        x >>= 1
    }
    return n
}
