package metrics

import (
	"sync"
	"time"
)

// ShardedReservoir provides per-shard reservoirs and a periodic merge for
// global quantile queries. Adds have low contention (per-shard locks only).
type ShardedReservoir struct {
	shards       []*Reservoir
	mergeMu      sync.RWMutex
	merged       []int64
	mergeTicker  *time.Ticker
	stopCh       chan struct{}
	mergeBufSize int
}

// NewShardedReservoir creates a sharded reservoir. shardCount shards, each
// with sample size "size". mergeInterval controls periodic merging cadence.
func NewShardedReservoir(shardCount int, size int, mergeInterval time.Duration) *ShardedReservoir {
	if shardCount <= 0 {
		shardCount = 1
	}
	sr := &ShardedReservoir{
		shards:       make([]*Reservoir, shardCount),
		merged:       make([]int64, 0, size*shardCount),
		mergeTicker:  time.NewTicker(mergeInterval),
		stopCh:       make(chan struct{}),
		mergeBufSize: size * shardCount,
	}
	for i := 0; i < shardCount; i++ {
		sr.shards[i] = NewReservoir(size)
	}
	go sr.mergeLoop()
	return sr
}

// AddShard adds a sample to a particular shard. shard must be in range.
func (sr *ShardedReservoir) AddShard(shard int, v int64) {
	if shard < 0 || shard >= len(sr.shards) {
		// out of range: fallback to first shard
		shard = 0
	}
	sr.shards[shard].Add(v)
}

// Quantile returns approximate quantile computed from last merged snapshot.
// This is lock-free for writers and uses a read lock against merged snapshot.
func (sr *ShardedReservoir) Quantile(q float64) float64 {
	sr.ensureMerged()
	sr.mergeMu.RLock()
	defer sr.mergeMu.RUnlock()
	if len(sr.merged) == 0 {
		return 0
	}
	s := make([]int64, len(sr.merged))
	copy(s, sr.merged)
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

func (sr *ShardedReservoir) ensureMerged() {
	sr.mergeMu.RLock()
	hasMerged := len(sr.merged) > 0
	sr.mergeMu.RUnlock()
	if !hasMerged {
		sr.doMerge()
	}
}

func (sr *ShardedReservoir) mergeLoop() {
	for {
		select {
		case <-sr.mergeTicker.C:
			sr.doMerge()
		case <-sr.stopCh:
			sr.mergeTicker.Stop()
			return
		}
	}
}

func (sr *ShardedReservoir) doMerge() {
	buf := make([]int64, 0, sr.mergeBufSize)
	for _, sh := range sr.shards {
		s := sh.Snapshot()
		if len(s) > 0 {
			buf = append(buf, s...)
		}
	}
	// cap merged size to mergeBufSize
	if len(buf) > sr.mergeBufSize {
		buf = buf[:sr.mergeBufSize]
	}
	sr.mergeMu.Lock()
	sr.merged = buf
	sr.mergeMu.Unlock()
}

// Stop stops the merge goroutine.
func (sr *ShardedReservoir) Stop() {
	close(sr.stopCh)
}
