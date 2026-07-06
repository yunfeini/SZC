package node

import "testing"

func TestReserveRollbackAndRelease(t *testing.T) {
	InitNodes(1)
	SetCapacity(0, ResourceSpec{CPU: 2, GPU: 0, Net: 10})

	if ReserveIfAvailable(0, 1, 1, 1) {
		t.Fatal("expected GPU reservation to fail")
	}
	if got := Usage(0); got != (ResourceUsage{}) {
		t.Fatalf("failed reservation should roll back usage, got %+v", got)
	}

	if !ReserveIfAvailable(0, 2, 0, 7) {
		t.Fatal("expected reservation to succeed")
	}
	if got := Usage(0); got != (ResourceUsage{CPU: 2, GPU: 0, Net: 7}) {
		t.Fatalf("unexpected usage after reserve: %+v", got)
	}
	if IsFull(0) {
		t.Fatal("node should still be available because network capacity remains")
	}

	Release(0, 2, 0, 7)
	if got := Usage(0); got != (ResourceUsage{}) {
		t.Fatalf("expected usage to return to zero, got %+v", got)
	}
}

func TestSnapshotReportsFragmentationAndGPUCPUOnlyUse(t *testing.T) {
	InitNodes(3)
	SetCapacity(0, ResourceSpec{CPU: 4, GPU: 1, Net: 10})
	SetCapacity(1, ResourceSpec{CPU: 2, GPU: 0, Net: 5})
	SetCapacity(2, ResourceSpec{CPU: 1, GPU: 0, Net: 1})

	if !ReserveIfAvailable(0, 2, 0, 3) {
		t.Fatal("expected gpu-node cpu-only reservation")
	}
	if !ReserveIfAvailable(1, 2, 0, 5) {
		t.Fatal("expected full reservation")
	}

	s := Snapshot()
	if s.Nodes != 3 || s.TotalCPU != 7 || s.UsedCPU != 4 || s.FreeCPU != 3 {
		t.Fatalf("unexpected cpu snapshot: %+v", s)
	}
	if s.GPUNodeCount != 1 || s.CPUOnlyOnGPUNodes != 1 || s.GPUActiveNodes != 1 {
		t.Fatalf("unexpected gpu snapshot: %+v", s)
	}
	if s.ActiveNodes != 2 || s.IdleNodes != 1 || s.FullNodes != 1 || s.FragmentedNodes != 1 {
		t.Fatalf("unexpected node state snapshot: %+v", s)
	}
}
