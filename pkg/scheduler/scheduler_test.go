package scheduler

import (
	"testing"
	"time"

	"szc/pkg/node"
)

func waitFor(t *testing.T, timeout time.Duration, ok func() bool) {
	t.Helper()
	deadline := time.Now().Add(timeout)
	for time.Now().Before(deadline) {
		if ok() {
			return
		}
		time.Sleep(time.Millisecond)
	}
	t.Fatal("condition was not met before timeout")
}

func TestSchedulerReleasesFullResourceRequest(t *testing.T) {
	s := New(1, 1, 1, 8)
	node.SetCapacity(0, node.ResourceSpec{CPU: 4, GPU: 1, Net: 20})
	s.Start()
	defer s.Stop()

	if !s.Submit(1, time.Now(), 5*time.Millisecond, 3, 1, 9) {
		t.Fatal("expected task to be accepted")
	}

	waitFor(t, time.Second, func() bool {
		return s.Stats().Scheduled == 1
	})
	if got := node.Usage(0); got != (node.ResourceUsage{CPU: 3, GPU: 1, Net: 9}) {
		t.Fatalf("unexpected usage while task is running: %+v", got)
	}

	waitFor(t, time.Second, func() bool {
		return node.Usage(0) == (node.ResourceUsage{})
	})

	st := s.Stats()
	if st.Submitted != 1 || st.Count != 1 || st.Scheduled != 1 || st.Failed != 0 || st.Dropped != 0 {
		t.Fatalf("unexpected stats: %+v", st)
	}
}

func TestSchedulerReportsDrops(t *testing.T) {
	s := New(1, 1, 0, 1)
	defer s.Stop()

	if !s.Submit(1, time.Now(), time.Millisecond, 1, 0, 1) {
		t.Fatal("first submit should fill the queue")
	}
	if s.Submit(2, time.Now(), time.Millisecond, 1, 0, 1) {
		t.Fatal("second submit should be dropped before workers start")
	}

	st := s.Stats()
	if st.Submitted != 2 || st.Accepted != 1 || st.Dropped != 1 {
		t.Fatalf("unexpected drop stats: %+v", st)
	}
}

func TestSchedulerBlockingSubmitWaitsForQueueSpace(t *testing.T) {
	s := New(1, 1, 1, 1)
	s.SetBatchSize(1)
	s.Start()
	defer s.Stop()

	if !s.SubmitBlocking(1, time.Now(), time.Millisecond, 1, 0, 1) {
		t.Fatal("first submit should be accepted")
	}
	if !s.SubmitWithTimeout(2, time.Now(), time.Millisecond, 1, 0, 1, time.Second) {
		t.Fatal("blocking submit should eventually be accepted")
	}

	waitFor(t, time.Second, func() bool {
		return s.Stats().Count == 2
	})
	st := s.Stats()
	if st.Submitted != 2 || st.Accepted != 2 || st.Dropped != 0 {
		t.Fatalf("unexpected blocking stats: %+v", st)
	}
}

type fixedStrategy struct {
	placement Placement
}

func (s fixedStrategy) Name() string { return "fixed" }

func (s fixedStrategy) Select(ctx StrategyContext, task TaskRequest) (Placement, bool) {
	return s.placement, true
}

func TestSchedulerUsesCustomStrategy(t *testing.T) {
	s := New(3, 1, 1, 8)
	s.SetStrategy(fixedStrategy{placement: Placement{StartNode: 2, ProbeLimit: 1}})
	s.Start()
	defer s.Stop()

	if !s.Submit(1, time.Now(), 20*time.Millisecond, 1, 0, 1) {
		t.Fatal("expected task to be accepted")
	}

	waitFor(t, time.Second, func() bool {
		return s.Stats().Scheduled == 1
	})
	if got := node.Usage(2); got.CPU != 1 {
		t.Fatalf("expected custom strategy to place on node 2, usage=%+v", got)
	}
	if got := node.Usage(0); got.CPU != 0 {
		t.Fatalf("node 0 should not have been used, usage=%+v", got)
	}
}

func TestSchedulerReportsHashBitmapStrategyMetrics(t *testing.T) {
	s := New(4, 1, 1, 8)
	s.Start()
	defer s.Stop()

	if !s.Submit(1, time.Now(), time.Millisecond, 1, 0, 1) {
		t.Fatal("expected task to be accepted")
	}

	waitFor(t, time.Second, func() bool {
		return s.Stats().Count == 1
	})
	st := s.Stats()
	if st.Strategy.BitmapQueries == 0 {
		t.Fatalf("expected bitmap query metrics, got %+v", st.Strategy)
	}
	if st.Strategy.ReserveProbes == 0 {
		t.Fatalf("expected reserve probe metrics, got %+v", st.Strategy)
	}
}

func TestKubeLikeStrategyScansAndScoresNodes(t *testing.T) {
	s := New(10, 1, 1, 8)
	s.SetStrategy(KubeLikeStrategy{PercentageOfNodesToScore: 50})
	s.Start()
	defer s.Stop()

	if !s.Submit(1, time.Now(), time.Millisecond, 1, 0, 1) {
		t.Fatal("expected task to be accepted")
	}

	waitFor(t, time.Second, func() bool {
		return s.Stats().Count == 1
	})
	st := s.Stats()
	if st.Strategy.ScannedNodes == 0 {
		t.Fatalf("expected kube-like scan metrics, got %+v", st.Strategy)
	}
	if st.Strategy.ScoredNodes == 0 {
		t.Fatalf("expected kube-like score metrics, got %+v", st.Strategy)
	}
}

func TestBitmapSearchStrategyScoresCandidates(t *testing.T) {
	s := New(4, 1, 1, 8)
	s.SetStrategy(BitmapSearchStrategy{Params: SearchParams{K: 2}})
	node.SetCapacity(0, node.ResourceSpec{CPU: 4, GPU: 0, Net: 10})
	node.SetCapacity(1, node.ResourceSpec{CPU: 4, GPU: 1, Net: 10})
	s.Start()
	defer s.Stop()

	if !s.Submit(1, time.Now(), time.Millisecond, 1, 0, 1) {
		t.Fatal("expected task to be accepted")
	}

	waitFor(t, time.Second, func() bool {
		return s.Stats().Count == 1
	})
	st := s.Stats()
	if st.Strategy.BitmapQueries == 0 || st.Strategy.Candidates == 0 {
		t.Fatalf("expected bitmap-search candidate metrics, got %+v", st.Strategy)
	}
	if st.Strategy.ScoredNodes == 0 {
		t.Fatalf("expected bitmap-search scoring metrics, got %+v", st.Strategy)
	}
}
