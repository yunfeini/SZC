package metrics

import (
    "math/rand"
    "sync"
    "time"
)

type Reservoir struct {
    mu     sync.Mutex
    size   int
    items  []int64
    seen   int64
    rnd    *rand.Rand
}

func NewReservoir(size int) *Reservoir {
    return &Reservoir{size: size, items: make([]int64, 0, size), rnd: rand.New(rand.NewSource(time.Now().UnixNano()))}
}

func (r *Reservoir) Add(v int64) {
    r.mu.Lock()
    defer r.mu.Unlock()
    r.seen++
    if int64(len(r.items)) < int64(r.size) {
        r.items = append(r.items, v)
        return
    }
    // reservoir sampling
    idx := r.rnd.Int63n(r.seen)
    if idx < int64(r.size) {
        r.items[int(idx)] = v
    }
}

func (r *Reservoir) Quantile(q float64) float64 {
    r.mu.Lock()
    defer r.mu.Unlock()
    if len(r.items) == 0 {
        return 0
    }
    s := make([]int64, len(r.items))
    copy(s, r.items)
    // use quickselect to find k-th order statistic without full sort
    n := len(s)
    k := int(float64(n-1) * q)
    if k < 0 {
        k = 0
    }
    if k >= n {
        k = n - 1
    }
    quickSelectInt64(s, 0, n-1, k)
    return float64(s[k])
}

// Snapshot returns a copy of current sampled items. Caller may use this
// without further locking; Snapshot acquires the reservoir lock briefly.
func (r *Reservoir) Snapshot() []int64 {
    r.mu.Lock()
    defer r.mu.Unlock()
    s := make([]int64, len(r.items))
    copy(s, r.items)
    return s
}

func quickSelectInt64(a []int64, lo, hi, k int) {
    for lo < hi {
        p := partition(a, lo, hi)
        if p == k {
            return
        } else if k < p {
            hi = p - 1
        } else {
            lo = p + 1
        }
    }
}

func partition(a []int64, lo, hi int) int {
    pivot := a[(lo+hi)/2]
    i := lo
    j := hi
    for i <= j {
        for a[i] < pivot {
            i++
        }
        for a[j] > pivot {
            j--
        }
        if i <= j {
            a[i], a[j] = a[j], a[i]
            i++
            j--
        }
    }
    return i - 1
}
