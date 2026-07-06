package node

import (
	"sync/atomic"
)

// ResourceSpec describes capacities for a node's heterogeneous resources.
type ResourceSpec struct {
	CPU int32 // logical CPU slots (e.g., concurrent tasks)
	GPU int32 // number of GPUs
	Net int32 // network bandwidth units (abstract)
}

// ResourceUsage describes currently reserved resources for a node.
type ResourceUsage struct {
	CPU int32
	GPU int32
	Net int32
}

type ClusterSnapshot struct {
	Nodes int

	TotalCPU int64
	UsedCPU  int64
	FreeCPU  int64

	TotalGPU int64
	UsedGPU  int64
	FreeGPU  int64

	TotalNet int64
	UsedNet  int64
	FreeNet  int64

	ActiveNodes       int64
	IdleNodes         int64
	FullNodes         int64
	FragmentedNodes   int64
	GPUNodeCount      int64
	GPUActiveNodes    int64
	CPUOnlyOnGPUNodes int64
}

// Lightweight node model: compact representation of logical nodes
type LogicalNode struct {
	ID   uint64
	Addr uint32 // abstract
}

// NetworkNode models a network device (switch/router) at control-plane abstraction
type NetworkNode struct {
	ID    uint32
	Typ   string // "switch" or "router"
	Ports uint16
}

// Package-level arrays to track capacities and current usage per node.
var (
	capsCPU []int32
	capsGPU []int32
	capsNet []int32

	usedCPU []int32
	usedGPU []int32
	usedNet []int32
)

// InitNodes allocates internal tracking arrays for n nodes. Must be called
// before using Reserve/Release APIs.
func InitNodes(n int) {
	capsCPU = make([]int32, n)
	capsGPU = make([]int32, n)
	capsNet = make([]int32, n)

	usedCPU = make([]int32, n)
	usedGPU = make([]int32, n)
	usedNet = make([]int32, n)
}

// SetCapacity sets the resource capacities for a node index.
func SetCapacity(idx int, spec ResourceSpec) {
	capsCPU[idx] = spec.CPU
	capsGPU[idx] = spec.GPU
	capsNet[idx] = spec.Net
}

// Capacity returns a snapshot of a node's configured capacity.
func Capacity(idx int) ResourceSpec {
	return ResourceSpec{
		CPU: atomic.LoadInt32(&capsCPU[idx]),
		GPU: atomic.LoadInt32(&capsGPU[idx]),
		Net: atomic.LoadInt32(&capsNet[idx]),
	}
}

// Usage returns a snapshot of a node's current resource usage.
func Usage(idx int) ResourceUsage {
	return ResourceUsage{
		CPU: atomic.LoadInt32(&usedCPU[idx]),
		GPU: atomic.LoadInt32(&usedGPU[idx]),
		Net: atomic.LoadInt32(&usedNet[idx]),
	}
}

// ReserveIfAvailable attempts to reserve the requested resources atomically.
// Returns true if reservation succeeded (and usage was incremented), false otherwise.
func ReserveIfAvailable(idx int, cpuReq, gpuReq, netReq int32) bool {
	// CPU
	for {
		cur := atomic.LoadInt32(&usedCPU[idx])
		cap := atomic.LoadInt32(&capsCPU[idx])
		if cur+cpuReq > cap {
			return false
		}
		if atomic.CompareAndSwapInt32(&usedCPU[idx], cur, cur+cpuReq) {
			break
		}
	}
	// GPU
	for {
		cur := atomic.LoadInt32(&usedGPU[idx])
		cap := atomic.LoadInt32(&capsGPU[idx])
		if cur+gpuReq > cap {
			// rollback CPU
			atomic.AddInt32(&usedCPU[idx], -cpuReq)
			return false
		}
		if atomic.CompareAndSwapInt32(&usedGPU[idx], cur, cur+gpuReq) {
			break
		}
	}
	// Net
	for {
		cur := atomic.LoadInt32(&usedNet[idx])
		cap := atomic.LoadInt32(&capsNet[idx])
		if cur+netReq > cap {
			// rollback GPU and CPU
			atomic.AddInt32(&usedGPU[idx], -gpuReq)
			atomic.AddInt32(&usedCPU[idx], -cpuReq)
			return false
		}
		if atomic.CompareAndSwapInt32(&usedNet[idx], cur, cur+netReq) {
			break
		}
	}
	return true
}

// Release subtracts the given resource amounts from usage (can be negative-safe).
func Release(idx int, cpuDelta, gpuDelta, netDelta int32) {
	if cpuDelta != 0 {
		atomic.AddInt32(&usedCPU[idx], -cpuDelta)
	}
	if gpuDelta != 0 {
		atomic.AddInt32(&usedGPU[idx], -gpuDelta)
	}
	if netDelta != 0 {
		atomic.AddInt32(&usedNet[idx], -netDelta)
	}
}

// IsFull returns true if the node has no remaining capacity in any resource.
func IsFull(idx int) bool {
	return !IsAvailable(idx)
}

// IsAvailable returns true if at least one primary resource has free capacity.
func IsAvailable(idx int) bool {
	if atomic.LoadInt32(&usedCPU[idx]) < atomic.LoadInt32(&capsCPU[idx]) {
		return true
	}
	if atomic.LoadInt32(&usedGPU[idx]) < atomic.LoadInt32(&capsGPU[idx]) {
		return true
	}
	if atomic.LoadInt32(&usedNet[idx]) < atomic.LoadInt32(&capsNet[idx]) {
		return true
	}
	return false
}

func Snapshot() ClusterSnapshot {
	n := len(capsCPU)
	s := ClusterSnapshot{Nodes: n}
	for i := 0; i < n; i++ {
		cpuCap := int64(atomic.LoadInt32(&capsCPU[i]))
		gpuCap := int64(atomic.LoadInt32(&capsGPU[i]))
		netCap := int64(atomic.LoadInt32(&capsNet[i]))
		cpuUsed := int64(atomic.LoadInt32(&usedCPU[i]))
		gpuUsed := int64(atomic.LoadInt32(&usedGPU[i]))
		netUsed := int64(atomic.LoadInt32(&usedNet[i]))

		s.TotalCPU += cpuCap
		s.UsedCPU += cpuUsed
		s.TotalGPU += gpuCap
		s.UsedGPU += gpuUsed
		s.TotalNet += netCap
		s.UsedNet += netUsed

		active := cpuUsed > 0 || gpuUsed > 0 || netUsed > 0
		if active {
			s.ActiveNodes++
		} else {
			s.IdleNodes++
		}
		if cpuUsed >= cpuCap && gpuUsed >= gpuCap && netUsed >= netCap {
			s.FullNodes++
		}
		if gpuCap > 0 {
			s.GPUNodeCount++
			if active {
				s.GPUActiveNodes++
			}
			if cpuUsed > 0 && gpuUsed == 0 {
				s.CPUOnlyOnGPUNodes++
			}
		}
		if active && (cpuCap-cpuUsed > 0 || gpuCap-gpuUsed > 0 || netCap-netUsed > 0) {
			s.FragmentedNodes++
		}
	}
	s.FreeCPU = s.TotalCPU - s.UsedCPU
	s.FreeGPU = s.TotalGPU - s.UsedGPU
	s.FreeNet = s.TotalNet - s.UsedNet
	return s
}
