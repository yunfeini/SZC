package scheduler

import (
	"sync/atomic"
	"time"

	"szc/pkg/index"
	"szc/pkg/node"
)

const defaultProbeLimit = 64

// TaskRequest is the scheduling-facing view of a task.
type TaskRequest struct {
	ID        uint64
	Resources node.ResourceSpec
}

// Placement tells the scheduler where to start probing for capacity.
type Placement struct {
	StartNode  int
	ProbeLimit int
	Metrics    StrategyMetrics
}

type StrategyMetrics struct {
	FilterNanos   int64
	ScannedNodes  int64
	ScoredNodes   int64
	BitmapQueries int64
	Candidates    int64
}

// StrategyContext exposes read-only cluster state helpers to scheduling
// strategies. Capacity is still reserved by Scheduler after a strategy returns.
type StrategyContext interface {
	NodeCount() int
	FindAvailableFrom(start int) int
	IsAvailable(idx int) bool
	Fits(idx int, req node.ResourceSpec) bool
	Capacity(idx int) node.ResourceSpec
	Usage(idx int) node.ResourceUsage
}

// PlacementStrategy selects a candidate placement for a task. Implementations
// should be cheap and deterministic enough to run on the scheduler hot path.
type PlacementStrategy interface {
	Name() string
	Select(ctx StrategyContext, task TaskRequest) (Placement, bool)
}

type strategyContext struct {
	nodesCount int
	bidx       *index.BitmapIndex
}

func (c strategyContext) NodeCount() int { return c.nodesCount }

func (c strategyContext) FindAvailableFrom(start int) int {
	if c.bidx == nil {
		return -1
	}
	return c.bidx.FindSetFrom(normalizeNode(start, c.nodesCount))
}

func (c strategyContext) IsAvailable(idx int) bool {
	return idx >= 0 && idx < c.nodesCount && node.IsAvailable(idx)
}

func (c strategyContext) Fits(idx int, req node.ResourceSpec) bool {
	if idx < 0 || idx >= c.nodesCount {
		return false
	}
	cap := node.Capacity(idx)
	used := node.Usage(idx)
	return used.CPU+req.CPU <= cap.CPU &&
		used.GPU+req.GPU <= cap.GPU &&
		used.Net+req.Net <= cap.Net
}

func (c strategyContext) Capacity(idx int) node.ResourceSpec {
	return node.Capacity(idx)
}

func (c strategyContext) Usage(idx int) node.ResourceUsage {
	return node.Usage(idx)
}

// HashBitmapStrategy is the default strategy. It hashes the task ID into a
// pseudo-random start point, then lets the bitmap move that start point to the
// next probably-available node.
type HashBitmapStrategy struct {
	ProbeLimit int
}

func (HashBitmapStrategy) Name() string { return "hash-bitmap" }

func (s HashBitmapStrategy) Select(ctx StrategyContext, task TaskRequest) (Placement, bool) {
	n := ctx.NodeCount()
	if n <= 0 {
		return Placement{}, false
	}
	start := hashedStart(task.ID, n)
	metrics := StrategyMetrics{BitmapQueries: 1}
	if idx := ctx.FindAvailableFrom(start); idx >= 0 {
		start = idx
	}
	probeLimit := normalizeProbeLimit(s.ProbeLimit)
	return Placement{
		StartNode:  start,
		ProbeLimit: probeLimit,
		Metrics: StrategyMetrics{
			BitmapQueries: metrics.BitmapQueries,
			Candidates:    int64(probeLimit),
		},
	}, true
}

// RoundRobinStrategy is a simple alternative strategy useful for tests and
// baseline comparisons.
type RoundRobinStrategy struct {
	next       uint64
	ProbeLimit int
}

func (*RoundRobinStrategy) Name() string { return "round-robin" }

func (s *RoundRobinStrategy) Select(ctx StrategyContext, task TaskRequest) (Placement, bool) {
	n := ctx.NodeCount()
	if n <= 0 {
		return Placement{}, false
	}
	start := int(atomic.AddUint64(&s.next, 1)-1) % n
	metrics := StrategyMetrics{BitmapQueries: 1}
	if idx := ctx.FindAvailableFrom(start); idx >= 0 {
		start = idx
	}
	probeLimit := normalizeProbeLimit(s.ProbeLimit)
	return Placement{
		StartNode:  start,
		ProbeLimit: probeLimit,
		Metrics: StrategyMetrics{
			BitmapQueries: metrics.BitmapQueries,
			Candidates:    int64(probeLimit),
		},
	}, true
}

// KubeLikeStrategy is a comparison baseline that mimics Kubernetes' broad
// filter/score-over-nodes shape. It scans nodes from a hashed start, collects
// feasible nodes until PercentageOfNodesToScore or MaxFeasible is reached, then
// chooses the best node by a simple balanced-resource score.
type KubeLikeStrategy struct {
	PercentageOfNodesToScore int
	MaxFeasible              int
}

func (KubeLikeStrategy) Name() string { return "kube-like" }

func (s KubeLikeStrategy) Select(ctx StrategyContext, task TaskRequest) (Placement, bool) {
	n := ctx.NodeCount()
	if n <= 0 {
		return Placement{}, false
	}
	started := time.Now().UnixNano()
	limit := s.feasibleLimit(n)
	start := hashedStart(task.ID, n)
	bestNode := -1
	bestScore := int64(-1 << 62)
	scanned := int64(0)
	scored := int64(0)
	for i := 0; i < n && scored < int64(limit); i++ {
		idx := (start + i) % n
		scanned++
		if !ctx.Fits(idx, task.Resources) {
			continue
		}
		scored++
		score := balancedResourceScore(ctx.Capacity(idx), ctx.Usage(idx), task.Resources)
		if score > bestScore {
			bestScore = score
			bestNode = idx
		}
	}
	if bestNode < 0 {
		return Placement{
			StartNode:  start,
			ProbeLimit: n,
			Metrics: StrategyMetrics{
				FilterNanos:  time.Now().UnixNano() - started,
				ScannedNodes: scanned,
				ScoredNodes:  scored,
			},
		}, false
	}
	return Placement{
		StartNode:  bestNode,
		ProbeLimit: 1,
		Metrics: StrategyMetrics{
			FilterNanos:  time.Now().UnixNano() - started,
			ScannedNodes: scanned,
			ScoredNodes:  scored,
			Candidates:   scored,
		},
	}, true
}

func (s KubeLikeStrategy) feasibleLimit(nodes int) int {
	pct := s.PercentageOfNodesToScore
	if pct <= 0 {
		pct = defaultPercentageOfNodesToScore(nodes)
	}
	if pct > 100 {
		pct = 100
	}
	limit := nodes * pct / 100
	if limit < 1 {
		limit = 1
	}
	if s.MaxFeasible > 0 && limit > s.MaxFeasible {
		limit = s.MaxFeasible
	}
	return limit
}

func defaultPercentageOfNodesToScore(nodes int) int {
	if nodes <= 100 {
		return 50
	}
	if nodes >= 5000 {
		return 10
	}
	return 50 - ((nodes - 100) * 40 / 4900)
}

func balancedResourceScore(cap node.ResourceSpec, used node.ResourceUsage, req node.ResourceSpec) int64 {
	cpuLeft := int64(cap.CPU - used.CPU - req.CPU)
	gpuLeft := int64(cap.GPU - used.GPU - req.GPU)
	netLeft := int64(cap.Net - used.Net - req.Net)
	if cpuLeft < 0 || gpuLeft < 0 || netLeft < 0 {
		return -1 << 62
	}
	score := int64(0)
	score += resourceScore(cpuLeft, int64(cap.CPU), 1000)
	score += resourceScore(gpuLeft, int64(cap.GPU), 1000)
	score += resourceScore(netLeft, int64(cap.Net), 1000)
	return score
}

func resourceScore(left, cap, weight int64) int64 {
	if cap <= 0 {
		if left == 0 {
			return weight
		}
		return 0
	}
	return weight * left / cap
}

func hashedStart(taskID uint64, nodesCount int) int {
	x := taskID
	x += 0x9e3779b97f4a7c15
	x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9
	x = (x ^ (x >> 27)) * 0x94d049bb133111eb
	x = x ^ (x >> 31)
	return int(x % uint64(nodesCount))
}

func normalizeProbeLimit(n int) int {
	if n <= 0 {
		return defaultProbeLimit
	}
	return n
}

func normalizeNode(idx, nodesCount int) int {
	if nodesCount <= 0 {
		return 0
	}
	idx %= nodesCount
	if idx < 0 {
		idx += nodesCount
	}
	return idx
}
