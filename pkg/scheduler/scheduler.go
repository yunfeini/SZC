package scheduler

import (
	"container/heap"
	"sync"
	"sync/atomic"
	"time"

	"szc/pkg/index"
	"szc/pkg/metrics"
	"szc/pkg/node"
)

type Stats struct {
	Submitted    int64
	Accepted     int64
	Dropped      int64
	Count        int64
	Scheduled    int64
	Failed       int64
	TotalNano    int64
	MaxNano      int64
	QueueDepth   int64
	ReleaseDepth int64
	Strategy     StrategyStats
}

type StrategyStats struct {
	FilterNanos   int64
	ScannedNodes  int64
	ScoredNodes   int64
	BitmapQueries int64
	Candidates    int64
	ReserveProbes int64
}

type SubmitMode int

const (
	SubmitDrop SubmitMode = iota
	SubmitBlock
)

type task struct {
	id       uint64
	submitTS time.Time
	duration time.Duration
	cpuReq   int32
	gpuReq   int32
	netReq   int32
}

type shard struct {
	id int
	ch chan task
}

type Scheduler struct {
	nodesCount int

	shards     []*shard
	shardCount int

	// metrics
	submitted             int64
	accepted              int64
	dropped               int64
	totalNano             int64
	count                 int64
	scheduled             int64
	failed                int64
	maxNano               int64
	strategyFilterNanos   int64
	strategyScannedNodes  int64
	strategyScoredNodes   int64
	strategyBitmapQueries int64
	strategyCandidates    int64
	strategyReserveProbes int64
	stopped               int32
	stopCh                chan struct{}
	stopOnce              sync.Once
	submitMu              sync.RWMutex
	workersWg             sync.WaitGroup
	reaperWg              sync.WaitGroup

	batchSize   int
	workerCount int
	strategy    PlacementStrategy
	strategyMu  sync.RWMutex
	// sharded reservoir: one reservoir per scheduler shard, merged asynchronously
	sres *metrics.ShardedReservoir
	bidx *index.BitmapIndex

	// node resource tracking is delegated to pkg/node

	// release queue: release events for reserved nodes
	releasesMu   sync.Mutex
	releasesCond *sync.Cond
	releasesHeap *releaseHeap
}

type releaseEvent struct {
	at     time.Time
	node   int
	cpuReq int32
	gpuReq int32
	netReq int32
}

type releaseHeap []releaseEvent

func (h releaseHeap) Len() int            { return len(h) }
func (h releaseHeap) Less(i, j int) bool  { return h[i].at.Before(h[j].at) }
func (h releaseHeap) Swap(i, j int)       { h[i], h[j] = h[j], h[i] }
func (h *releaseHeap) Push(x interface{}) { *h = append(*h, x.(releaseEvent)) }
func (h *releaseHeap) Pop() interface{} {
	old := *h
	n := len(old)
	x := old[n-1]
	*h = old[:n-1]
	return x
}

// New creates a scheduler with explicit shard/worker/queue size controls.
func New(nodes int, shardCount int, workersPerShard int, queueSize int) *Scheduler {
	if shardCount <= 0 {
		shardCount = 16
	}
	if workersPerShard <= 0 {
		workersPerShard = 1
	}
	s := &Scheduler{
		nodesCount:  nodes,
		shardCount:  shardCount,
		batchSize:   128,
		workerCount: workersPerShard,
		strategy:    HashBitmapStrategy{ProbeLimit: defaultProbeLimit},
		// reduce per-shard sample size and increase merge interval to cut merge CPU cost
		sres:   metrics.NewShardedReservoir(shardCount, 1024, 5*time.Second),
		stopCh: make(chan struct{}),
	}
	// initialize node resource tracking
	node.InitNodes(nodes)
	for i := 0; i < nodes; i++ {
		// default capacities: 1 CPU slot, 0 GPU, 100 net-units
		node.SetCapacity(i, node.ResourceSpec{CPU: 1, GPU: 0, Net: 100})
	}
	s.bidx = index.NewBitmapIndex(nodes)
	s.shards = make([]*shard, shardCount)
	for i := 0; i < shardCount; i++ {
		s.shards[i] = &shard{id: i, ch: make(chan task, queueSize)}
	}
	s.releasesHeap = &releaseHeap{}
	s.releasesCond = sync.NewCond(&s.releasesMu)
	return s
}

func (s *Scheduler) Start() {
	for i := 0; i < s.shardCount; i++ {
		for w := 0; w < s.workerCount; w++ {
			s.workersWg.Add(1)
			go s.workerLoop(s.shards[i])
		}
	}
	// start release reaper
	s.reaperWg.Add(1)
	go s.releaseReaper()
}

func (s *Scheduler) releaseReaper() {
	defer s.reaperWg.Done()
	for {
		s.releasesMu.Lock()
		for s.releasesHeap.Len() == 0 {
			if atomic.LoadInt32(&s.stopped) == 1 {
				s.releasesMu.Unlock()
				return
			}
			s.releasesCond.Wait()
		}
		// peek earliest
		now := time.Now()
		ev := (*s.releasesHeap)[0]
		if ev.at.After(now) {
			wait := ev.at.Sub(now)
			s.releasesMu.Unlock()
			timer := time.NewTimer(wait)
			select {
			case <-timer.C:
			case <-s.stopCh:
				if !timer.Stop() {
					select {
					case <-timer.C:
					default:
					}
				}
				return
			}
			continue
		}
		// pop and release
		heap.Pop(s.releasesHeap)
		s.releasesMu.Unlock()

		idx := ev.node
		node.Release(idx, ev.cpuReq, ev.gpuReq, ev.netReq)
		if node.IsAvailable(idx) {
			s.bidx.SetBit(idx)
		}
	}
}

func (s *Scheduler) workerLoop(sh *shard) {
	defer s.workersWg.Done()
	for {
		t, ok := <-sh.ch
		if !ok {
			return
		}
		s.processTask(t, sh.id)
		// drain small batch
	drain:
		for i := 1; i < s.batchSize; i++ {
			select {
			case tt := <-sh.ch:
				s.processTask(tt, sh.id)
			default:
				break drain
			}
		}
	}
}

func (s *Scheduler) processTask(t task, shardID int) {
	placement, ok := s.selectPlacement(t)
	found := -1
	reserveProbes := int64(0)
	if ok {
		s.recordStrategyMetrics(placement.Metrics)
		probeLimit := normalizeProbeLimit(placement.ProbeLimit)
		if probeLimit > s.nodesCount {
			probeLimit = s.nodesCount
		}
		start := normalizeNode(placement.StartNode, s.nodesCount)
		for i := 0; i < probeLimit; i++ {
			idx := (start + i) % s.nodesCount
			reserveProbes++
			// attempt to reserve task-requested resources
			if node.ReserveIfAvailable(idx, t.cpuReq, t.gpuReq, t.netReq) {
				found = idx
				break
			}
		}
	}
	atomic.AddInt64(&s.strategyReserveProbes, reserveProbes)
	d := time.Since(t.submitTS).Nanoseconds()
	atomic.AddInt64(&s.totalNano, d)
	atomic.AddInt64(&s.count, 1)
	for {
		curMax := atomic.LoadInt64(&s.maxNano)
		if d <= curMax || atomic.CompareAndSwapInt64(&s.maxNano, curMax, d) {
			break
		}
	}
	if s.sres != nil {
		s.sres.AddShard(shardID, d)
	}

	// if reserved a node, simulate task duration then release
	if found >= 0 {
		atomic.AddInt64(&s.scheduled, 1)
		// update bitmap: if node became full, clear bit
		if node.IsFull(found) {
			s.bidx.ClearBit(found)
		}
		// schedule release event
		s.releasesMu.Lock()
		heap.Push(s.releasesHeap, releaseEvent{
			at:     time.Now().Add(t.duration),
			node:   found,
			cpuReq: t.cpuReq,
			gpuReq: t.gpuReq,
			netReq: t.netReq,
		})
		s.releasesCond.Signal()
		s.releasesMu.Unlock()
	} else {
		atomic.AddInt64(&s.failed, 1)
	}
}

func (s *Scheduler) recordStrategyMetrics(m StrategyMetrics) {
	if m.FilterNanos != 0 {
		atomic.AddInt64(&s.strategyFilterNanos, m.FilterNanos)
	}
	if m.ScannedNodes != 0 {
		atomic.AddInt64(&s.strategyScannedNodes, m.ScannedNodes)
	}
	if m.ScoredNodes != 0 {
		atomic.AddInt64(&s.strategyScoredNodes, m.ScoredNodes)
	}
	if m.BitmapQueries != 0 {
		atomic.AddInt64(&s.strategyBitmapQueries, m.BitmapQueries)
	}
	if m.Candidates != 0 {
		atomic.AddInt64(&s.strategyCandidates, m.Candidates)
	}
}

func (s *Scheduler) selectPlacement(t task) (Placement, bool) {
	s.strategyMu.RLock()
	strategy := s.strategy
	s.strategyMu.RUnlock()
	if strategy == nil {
		strategy = HashBitmapStrategy{ProbeLimit: defaultProbeLimit}
	}
	return strategy.Select(strategyContext{nodesCount: s.nodesCount, bidx: s.bidx}, TaskRequest{
		ID: t.id,
		Resources: node.ResourceSpec{
			CPU: t.cpuReq,
			GPU: t.gpuReq,
			Net: t.netReq,
		},
	})
}

func (s *Scheduler) Submit(id uint64, submit time.Time, duration time.Duration, cpuReq, gpuReq, netReq int32) bool {
	return s.submit(id, submit, duration, cpuReq, gpuReq, netReq, SubmitDrop, 0)
}

func (s *Scheduler) SubmitBlocking(id uint64, submit time.Time, duration time.Duration, cpuReq, gpuReq, netReq int32) bool {
	return s.submit(id, submit, duration, cpuReq, gpuReq, netReq, SubmitBlock, 0)
}

func (s *Scheduler) SubmitWithTimeout(id uint64, submit time.Time, duration time.Duration, cpuReq, gpuReq, netReq int32, timeout time.Duration) bool {
	return s.submit(id, submit, duration, cpuReq, gpuReq, netReq, SubmitBlock, timeout)
}

func (s *Scheduler) submit(id uint64, submit time.Time, duration time.Duration, cpuReq, gpuReq, netReq int32, mode SubmitMode, timeout time.Duration) bool {
	atomic.AddInt64(&s.submitted, 1)
	s.submitMu.RLock()
	defer s.submitMu.RUnlock()
	if atomic.LoadInt32(&s.stopped) == 1 {
		atomic.AddInt64(&s.dropped, 1)
		return false
	}
	idx := int(id % uint64(s.shardCount))
	t := task{id: id, submitTS: submit, duration: duration, cpuReq: cpuReq, gpuReq: gpuReq, netReq: netReq}
	if mode == SubmitBlock {
		if timeout > 0 {
			select {
			case s.shards[idx].ch <- t:
				atomic.AddInt64(&s.accepted, 1)
				return true
			default:
			}
			timer := time.NewTimer(timeout)
			defer timer.Stop()
			select {
			case s.shards[idx].ch <- t:
				atomic.AddInt64(&s.accepted, 1)
				return true
			case <-timer.C:
				atomic.AddInt64(&s.dropped, 1)
				return false
			case <-s.stopCh:
				atomic.AddInt64(&s.dropped, 1)
				return false
			}
		}
		select {
		case s.shards[idx].ch <- t:
			atomic.AddInt64(&s.accepted, 1)
			return true
		case <-s.stopCh:
			atomic.AddInt64(&s.dropped, 1)
			return false
		}
	}
	select {
	case s.shards[idx].ch <- t:
		atomic.AddInt64(&s.accepted, 1)
		return true
	default:
		// drop when queue is full
		atomic.AddInt64(&s.dropped, 1)
		return false
	}
}

func (s *Scheduler) SetBatchSize(n int) { s.batchSize = n }

// SetStrategy replaces the placement strategy used by future scheduling
// decisions. Passing nil restores the default hash-bitmap strategy.
func (s *Scheduler) SetStrategy(strategy PlacementStrategy) {
	if strategy == nil {
		strategy = HashBitmapStrategy{ProbeLimit: defaultProbeLimit}
	}
	s.strategyMu.Lock()
	s.strategy = strategy
	s.strategyMu.Unlock()
}

func (s *Scheduler) Stats() Stats {
	submitted := atomic.LoadInt64(&s.submitted)
	accepted := atomic.LoadInt64(&s.accepted)
	dropped := atomic.LoadInt64(&s.dropped)
	c := atomic.LoadInt64(&s.count)
	scheduled := atomic.LoadInt64(&s.scheduled)
	failed := atomic.LoadInt64(&s.failed)
	tot := atomic.LoadInt64(&s.totalNano)
	mx := atomic.LoadInt64(&s.maxNano)
	strategyStats := StrategyStats{
		FilterNanos:   atomic.LoadInt64(&s.strategyFilterNanos),
		ScannedNodes:  atomic.LoadInt64(&s.strategyScannedNodes),
		ScoredNodes:   atomic.LoadInt64(&s.strategyScoredNodes),
		BitmapQueries: atomic.LoadInt64(&s.strategyBitmapQueries),
		Candidates:    atomic.LoadInt64(&s.strategyCandidates),
		ReserveProbes: atomic.LoadInt64(&s.strategyReserveProbes),
	}
	queueDepth := int64(0)
	for _, sh := range s.shards {
		queueDepth += int64(len(sh.ch))
	}
	s.releasesMu.Lock()
	releaseDepth := int64(s.releasesHeap.Len())
	s.releasesMu.Unlock()
	return Stats{
		Submitted:    submitted,
		Accepted:     accepted,
		Dropped:      dropped,
		Count:        c,
		Scheduled:    scheduled,
		Failed:       failed,
		TotalNano:    tot,
		MaxNano:      mx,
		QueueDepth:   queueDepth,
		ReleaseDepth: releaseDepth,
		Strategy:     strategyStats,
	}
}

func (s *Scheduler) P99() float64 {
	if s.sres == nil {
		return 0
	}
	return s.sres.Quantile(0.99)
}

// GracefulStop closes shard channels to stop workers
func (s *Scheduler) Stop() {
	s.stopOnce.Do(func() {
		atomic.StoreInt32(&s.stopped, 1)
		close(s.stopCh)
		s.submitMu.Lock()
		for _, sh := range s.shards {
			close(sh.ch)
		}
		s.submitMu.Unlock()
		s.releasesMu.Lock()
		s.releasesCond.Broadcast()
		s.releasesMu.Unlock()
		s.workersWg.Wait()
		s.reaperWg.Wait()
		if s.sres != nil {
			s.sres.Stop()
		}
	})
}
