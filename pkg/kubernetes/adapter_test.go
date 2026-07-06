package kubernetes

import (
	"testing"
	"time"

	"szc/pkg/node"
	"szc/pkg/scheduler"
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

func TestAdapterAppliesNodeAndSubmitsPod(t *testing.T) {
	s := scheduler.New(1, 1, 1, 8)
	defer s.Stop()

	a := NewAdapter(s)
	a.ApplyNode(0, NewNode("node-a", ResourceList{
		ResourceCPU: 4,
		ResourceGPU: 1,
		ResourceNet: 20,
	}))

	if got := node.Capacity(0); got != (node.ResourceSpec{CPU: 4, GPU: 1, Net: 20}) {
		t.Fatalf("unexpected node capacity: %+v", got)
	}
	if idx, ok := a.NodeIndex("node-a"); !ok || idx != 0 {
		t.Fatalf("expected node-a to resolve to index 0, got idx=%d ok=%v", idx, ok)
	}

	s.Start()
	pod := NewPod("default", "demo", ResourceList{
		ResourceCPU: 2,
		ResourceGPU: 1,
		ResourceNet: 5,
	})
	pod.Spec.DurationMillis = 5
	if !a.SubmitPod(pod) {
		t.Fatal("expected pod submit to be accepted")
	}

	waitFor(t, time.Second, func() bool {
		return s.Stats().Scheduled == 1
	})
	if got := node.Usage(0); got != (node.ResourceUsage{CPU: 2, GPU: 1, Net: 5}) {
		t.Fatalf("unexpected usage from pod request: %+v", got)
	}
}

func TestPodRequestsSumsContainers(t *testing.T) {
	pod := Pod{
		ObjectMeta: ObjectMeta{Name: "multi", Namespace: "default"},
		Spec: PodSpec{Containers: []Container{
			{Resources: ResourceRequirements{Requests: ResourceList{ResourceCPU: 1, ResourceNet: 3}}},
			{Resources: ResourceRequirements{Requests: ResourceList{ResourceCPU: 2, ResourceGPU: 1}}},
		}},
	}

	if got := PodRequests(pod); got != (node.ResourceSpec{CPU: 3, GPU: 1, Net: 4}) {
		t.Fatalf("unexpected summed pod requests: %+v", got)
	}
}
