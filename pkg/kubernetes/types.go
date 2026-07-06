package kubernetes

import "time"

const (
	ResourceCPU = "cpu"
	ResourceGPU = "nvidia.com/gpu"
	ResourceNet = "szc.io/net"

	DefaultSchedulerName = "szc-scheduler"
)

// TypeMeta mirrors the common Kubernetes apiVersion/kind envelope.
type TypeMeta struct {
	APIVersion string `json:"apiVersion,omitempty"`
	Kind       string `json:"kind,omitempty"`
}

// ObjectMeta is the subset of Kubernetes metadata needed by the simulator.
type ObjectMeta struct {
	Name      string            `json:"name,omitempty"`
	Namespace string            `json:"namespace,omitempty"`
	UID       string            `json:"uid,omitempty"`
	Labels    map[string]string `json:"labels,omitempty"`
}

// ResourceList uses Kubernetes resource names with simulator integer units.
type ResourceList map[string]int64

type ResourceRequirements struct {
	Requests ResourceList `json:"requests,omitempty"`
	Limits   ResourceList `json:"limits,omitempty"`
}

type Container struct {
	Name      string               `json:"name,omitempty"`
	Resources ResourceRequirements `json:"resources,omitempty"`
}

type PodSpec struct {
	SchedulerName      string        `json:"schedulerName,omitempty"`
	NodeName           string        `json:"nodeName,omitempty"`
	Containers         []Container   `json:"containers,omitempty"`
	SimulationDuration time.Duration `json:"-"`
	DurationMillis     int64         `json:"durationMillis,omitempty"`
}

type PodStatus struct {
	Phase  string `json:"phase,omitempty"`
	Reason string `json:"reason,omitempty"`
}

// Pod is a Kubernetes-shaped scheduling request.
type Pod struct {
	TypeMeta   `json:",inline"`
	ObjectMeta `json:"metadata,omitempty"`
	Spec       PodSpec   `json:"spec,omitempty"`
	Status     PodStatus `json:"status,omitempty"`
}

type NodeStatus struct {
	Capacity    ResourceList `json:"capacity,omitempty"`
	Allocatable ResourceList `json:"allocatable,omitempty"`
}

// Node is a Kubernetes-shaped node capacity update.
type Node struct {
	TypeMeta   `json:",inline"`
	ObjectMeta `json:"metadata,omitempty"`
	Status     NodeStatus `json:"status,omitempty"`
}

func NewPod(namespace, name string, requests ResourceList) Pod {
	return Pod{
		TypeMeta: TypeMeta{APIVersion: "v1", Kind: "Pod"},
		ObjectMeta: ObjectMeta{
			Name:      name,
			Namespace: namespace,
		},
		Spec: PodSpec{
			SchedulerName: DefaultSchedulerName,
			Containers: []Container{{
				Name: "main",
				Resources: ResourceRequirements{
					Requests: requests,
				},
			}},
		},
	}
}

func NewNode(name string, capacity ResourceList) Node {
	return Node{
		TypeMeta:   TypeMeta{APIVersion: "v1", Kind: "Node"},
		ObjectMeta: ObjectMeta{Name: name},
		Status: NodeStatus{
			Capacity:    capacity,
			Allocatable: capacity,
		},
	}
}
