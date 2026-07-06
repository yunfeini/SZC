package kubernetes

import (
	"hash/fnv"
	"time"

	"szc/pkg/node"
	"szc/pkg/scheduler"
)

// Scheduler is the subset of szc/pkg/scheduler used by the Kubernetes adapter.
type Scheduler interface {
	Submit(id uint64, submit time.Time, duration time.Duration, cpuReq, gpuReq, netReq int32) bool
}

// Adapter accepts Kubernetes-shaped objects and maps them onto the simulator.
type Adapter struct {
	scheduler Scheduler
	nodeNames map[string]int
}

func NewAdapter(s Scheduler) *Adapter {
	return &Adapter{
		scheduler: s,
		nodeNames: make(map[string]int),
	}
}

// ApplyNode registers or updates a simulator node from a Kubernetes-shaped Node.
func (a *Adapter) ApplyNode(idx int, n Node) {
	if n.Name != "" {
		a.nodeNames[n.Name] = idx
	}
	capacity := n.Status.Allocatable
	if len(capacity) == 0 {
		capacity = n.Status.Capacity
	}
	node.SetCapacity(idx, resourceSpec(capacity, false))
}

// NodeIndex resolves a Kubernetes node name to the simulator node index.
func (a *Adapter) NodeIndex(name string) (int, bool) {
	idx, ok := a.nodeNames[name]
	return idx, ok
}

// SubmitPod converts a Kubernetes-shaped Pod into a simulator task.
func (a *Adapter) SubmitPod(p Pod) bool {
	req := PodRequests(p)
	duration := p.Spec.SimulationDuration
	if duration == 0 && p.Spec.DurationMillis > 0 {
		duration = time.Duration(p.Spec.DurationMillis) * time.Millisecond
	}
	if duration == 0 {
		duration = 10 * time.Millisecond
	}
	return a.scheduler.Submit(PodID(p), time.Now(), duration, req.CPU, req.GPU, req.Net)
}

// BindPod records a simulator binding result on a Kubernetes-shaped Pod copy.
func (a *Adapter) BindPod(p Pod, nodeIndex int) Pod {
	for name, idx := range a.nodeNames {
		if idx == nodeIndex {
			p.Spec.NodeName = name
			break
		}
	}
	if p.Spec.NodeName == "" {
		p.Spec.NodeName = "szc-node-" + itoa(nodeIndex)
	}
	p.Status.Phase = "Running"
	return p
}

func PodRequests(p Pod) node.ResourceSpec {
	total := node.ResourceSpec{}
	for _, c := range p.Spec.Containers {
		req := resourceSpec(c.Resources.Requests, true)
		total.CPU += req.CPU
		total.GPU += req.GPU
		total.Net += req.Net
	}
	if len(p.Spec.Containers) == 0 {
		total = resourceSpec(nil, true)
	}
	return total
}

func PodID(p Pod) uint64 {
	key := p.UID
	if key == "" {
		key = p.Namespace + "/" + p.Name
	}
	h := fnv.New64a()
	_, _ = h.Write([]byte(key))
	return h.Sum64()
}

func resourceSpec(resources ResourceList, defaults bool) node.ResourceSpec {
	spec := node.ResourceSpec{}
	if defaults {
		spec.CPU = 1
		spec.Net = 1
	}
	if v, ok := resources[ResourceCPU]; ok {
		spec.CPU = clampInt32(v)
	}
	if v, ok := resources[ResourceGPU]; ok {
		spec.GPU = clampInt32(v)
	}
	if v, ok := resources[ResourceNet]; ok {
		spec.Net = clampInt32(v)
	}
	return spec
}

func clampInt32(v int64) int32 {
	if v <= 0 {
		return 0
	}
	if v > int64(^uint32(0)>>1) {
		return int32(^uint32(0) >> 1)
	}
	return int32(v)
}

func itoa(v int) string {
	if v == 0 {
		return "0"
	}
	buf := [20]byte{}
	i := len(buf)
	n := v
	for n > 0 {
		i--
		buf[i] = byte('0' + n%10)
		n /= 10
	}
	return string(buf[i:])
}

var _ Scheduler = (*scheduler.Scheduler)(nil)
