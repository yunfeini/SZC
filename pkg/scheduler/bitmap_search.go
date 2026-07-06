package scheduler

import "szc/pkg/node"

type SearchParams struct {
	K          int
	ProbeLimit int
	Weights    ScoreWeights
}

type ScoreWeights struct {
	Balance       int64
	Fragmentation int64
	Scarce        int64
	Hotspot       int64
	Topology      int64
}

type PolicySnapshot struct {
	QueueDepth              int64
	P99LatencyNanos         int64
	FailedRatePermille      int64
	AvgReserveProbes        int64
	FragmentedPermille      int64
	CPUOnlyGPUSharePermille int64
}

type CandidateSet struct {
	Nodes   []int
	Scanned int64
}

type CandidateSearcher interface {
	Search(ctx StrategyContext, task TaskRequest, params SearchParams) CandidateSet
}

type CandidateScorer interface {
	Score(ctx StrategyContext, task TaskRequest, candidate int, weights ScoreWeights) int64
}

type PolicyTuner interface {
	Tune(snapshot PolicySnapshot, task TaskRequest) SearchParams
}

type BitmapSearchStrategy struct {
	Searcher CandidateSearcher
	Scorer   CandidateScorer
	Tuner    PolicyTuner
	Params   SearchParams
}

func (BitmapSearchStrategy) Name() string { return "bitmap-search" }

func (s BitmapSearchStrategy) Select(ctx StrategyContext, task TaskRequest) (Placement, bool) {
	n := ctx.NodeCount()
	if n <= 0 {
		return Placement{}, false
	}
	params := s.Params
	if s.Tuner != nil {
		params = s.Tuner.Tune(PolicySnapshot{}, task)
	}
	params = normalizeSearchParams(params)

	searcher := s.Searcher
	if searcher == nil {
		searcher = NextKSearcher{}
	}
	scorer := s.Scorer
	if scorer == nil {
		scorer = BalancedCandidateScorer{}
	}

	candidates := searcher.Search(ctx, task, params)
	if len(candidates.Nodes) == 0 {
		start := hashedStart(task.ID, n)
		if idx := ctx.FindAvailableFrom(start); idx >= 0 {
			start = idx
		}
		return Placement{
			StartNode:  start,
			ProbeLimit: params.ProbeLimit,
			Metrics: StrategyMetrics{
				BitmapQueries: 1,
				Candidates:    0,
				ScannedNodes:  candidates.Scanned,
			},
		}, true
	}

	best := candidates.Nodes[0]
	bestScore := int64(-1 << 62)
	for _, candidate := range candidates.Nodes {
		score := scorer.Score(ctx, task, candidate, params.Weights)
		if score > bestScore {
			bestScore = score
			best = candidate
		}
	}
	return Placement{
		StartNode:  best,
		ProbeLimit: 1,
		Metrics: StrategyMetrics{
			BitmapQueries: 1,
			Candidates:    int64(len(candidates.Nodes)),
			ScannedNodes:  candidates.Scanned,
			ScoredNodes:   int64(len(candidates.Nodes)),
		},
	}, true
}

type NextKSearcher struct{}

func (NextKSearcher) Search(ctx StrategyContext, task TaskRequest, params SearchParams) CandidateSet {
	n := ctx.NodeCount()
	if n <= 0 {
		return CandidateSet{}
	}
	k := params.K
	start := hashedStart(task.ID, n)
	nodes := make([]int, 0, k)
	scanned := int64(0)
	cursor := start
	for scanned < int64(n) && len(nodes) < k {
		idx := ctx.FindAvailableFrom(cursor)
		scanned++
		if idx < 0 {
			break
		}
		if ctx.Fits(idx, task.Resources) {
			nodes = append(nodes, idx)
		}
		cursor = normalizeNode(idx+1, n)
		if cursor == start {
			break
		}
	}
	return CandidateSet{Nodes: nodes, Scanned: scanned}
}

type BalancedCandidateScorer struct{}

func (BalancedCandidateScorer) Score(ctx StrategyContext, task TaskRequest, candidate int, weights ScoreWeights) int64 {
	capacity := ctx.Capacity(candidate)
	usage := ctx.Usage(candidate)
	score := balancedResourceScore(capacity, usage, task.Resources) * weights.Balance
	score += scarceResourceScore(capacity, usage, task.Resources) * weights.Scarce
	score += fragmentationScore(capacity, usage, task.Resources) * weights.Fragmentation
	return score
}

type StaticPolicyTuner struct {
	Params SearchParams
}

func (t StaticPolicyTuner) Tune(snapshot PolicySnapshot, task TaskRequest) SearchParams {
	return normalizeSearchParams(t.Params)
}

type DRLPolicyTuner interface {
	PolicyTuner
	PolicyName() string
}

func normalizeSearchParams(params SearchParams) SearchParams {
	if params.K <= 0 {
		params.K = 8
	}
	if params.K > 64 {
		params.K = 64
	}
	if params.ProbeLimit <= 0 {
		params.ProbeLimit = defaultProbeLimit
	}
	if params.Weights.Balance == 0 && params.Weights.Fragmentation == 0 && params.Weights.Scarce == 0 &&
		params.Weights.Hotspot == 0 && params.Weights.Topology == 0 {
		params.Weights = ScoreWeights{
			Balance:       1,
			Fragmentation: 1,
			Scarce:        1,
		}
	}
	return params
}

func scarceResourceScore(cap node.ResourceSpec, used node.ResourceUsage, req node.ResourceSpec) int64 {
	if cap.GPU <= 0 {
		return 0
	}
	if req.GPU > 0 {
		return resourceScore(int64(cap.GPU-used.GPU-req.GPU), int64(cap.GPU), 1000)
	}
	if used.GPU == 0 {
		return -500
	}
	return 0
}

func fragmentationScore(cap node.ResourceSpec, used node.ResourceUsage, req node.ResourceSpec) int64 {
	cpuLeft := int64(cap.CPU - used.CPU - req.CPU)
	netLeft := int64(cap.Net - used.Net - req.Net)
	if cpuLeft < 0 || netLeft < 0 {
		return -1 << 30
	}
	score := int64(0)
	if req.CPU <= 1 && cap.CPU > 8 {
		score -= 200
	}
	if cpuLeft == 0 {
		score += 100
	}
	if netLeft == 0 {
		score += 50
	}
	return score
}
