package topology

import (
    "encoding/json"
    "io/ioutil"
    "math/rand"
    "os"
    "time"
)

type Topology struct {
    nodes int
    links int
    Neighbors [][]int `json:"neighbors,omitempty"`
    // Groups is optional — logical grouping (e.g., racks) for nodes
    Groups []int `json:"groups,omitempty"`
}

func New() *Topology { return &Topology{} }

// GenerateNetwork creates a simple random topology with n network nodes.
// links will be approx n*2
func (t *Topology) GenerateNetwork(n int) {
    rand.Seed(time.Now().UnixNano())
    t.nodes = n
    // simple random links with undirected edges
    t.Neighbors = make([][]int, n)
    links := 0
    for i := 0; i < n; i++ {
        // each node connects to 1-3 others
        k := 1 + rand.Intn(3)
        for j := 0; j < k; j++ {
            other := rand.Intn(n)
            if other == i {
                continue
            }
            t.Neighbors[i] = append(t.Neighbors[i], other)
            links++
        }
    }
    t.links = links
}

func (t *Topology) NodeCount() int { return t.nodes }
func (t *Topology) LinkCount() int { return t.links }

func (t *Topology) ExportJSON(path string) error {
    data, err := json.Marshal(t)
    if err != nil {
        return err
    }
    return ioutil.WriteFile(path, data, 0644)
}

func (t *Topology) LoadJSON(path string) error {
    f, err := os.Open(path)
    if err != nil {
        return err
    }
    defer f.Close()
    data, err := ioutil.ReadAll(f)
    if err != nil {
        return err
    }
    return json.Unmarshal(data, t)
}

// GenerateGroups assigns each of `n` logical nodes to one of `groups` groups.
// Returns a slice of length n with group IDs [0, groups-1].
func (t *Topology) GenerateGroups(n int, groups int) []int {
    if groups <= 0 {
        groups = 1
    }
    res := make([]int, n)
    // distribute nodes evenly into groups
    for i := 0; i < n; i++ {
        res[i] = i % groups
    }
    // record groups for optional export
    t.Groups = make([]int, len(res))
    copy(t.Groups, res)
    return res
}
