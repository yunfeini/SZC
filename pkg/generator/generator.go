package generator

import (
	"math/rand"
	"time"
)

type Task struct {
	ID         uint64
	SubmitTime time.Time
	Duration   time.Duration

	// resource requests
	CPUReq int32
	GPUReq int32
	NetReq int32
}

type SubmitFunc func(Task) bool

type Stats struct {
	Generated int64
	Accepted  int64
	Rejected  int64
	Elapsed   time.Duration
}

type Generator struct {
	submit  SubmitFunc
	defDur  time.Duration
	rnd     *rand.Rand
	maxCPU  int32
	gpuProb int // 0-100 percentage
	maxNet  int32
}

// New creates a generator. maxCPU is max CPU slots per task (>=1).
// gpuProb is percent chance (0-100) a task requests 1 GPU.
// maxNet is maximum network units requested (>=1).
func New(sub SubmitFunc, defDur time.Duration, maxCPU int32, gpuProb int, maxNet int32) *Generator {
	return &Generator{submit: sub, defDur: defDur, rnd: rand.New(rand.NewSource(time.Now().UnixNano())), maxCPU: maxCPU, gpuProb: gpuProb, maxNet: maxNet}
}

// Generate `count` tasks. rate=0 means as-fast-as-possible.
func (g *Generator) Generate(count int, ratePerSec int) {
	_ = g.GenerateN(count, ratePerSec)
}

func (g *Generator) GenerateN(count int, ratePerSec int) Stats {
	return g.generate(count, 0, ratePerSec)
}

func (g *Generator) GenerateFor(duration time.Duration, ratePerSec int) Stats {
	return g.generate(0, duration, ratePerSec)
}

func (g *Generator) generate(count int, duration time.Duration, ratePerSec int) Stats {
	start := time.Now()
	deadline := time.Time{}
	if duration > 0 {
		deadline = start.Add(duration)
	}
	stats := Stats{}
	var nextTick <-chan time.Time
	batchRemaining := 0
	batchSize := 0
	if ratePerSec > 0 {
		tick := 10 * time.Millisecond
		batchSize = ratePerSec / int(time.Second/tick)
		if batchSize < 1 {
			batchSize = 1
			tick = time.Second / time.Duration(ratePerSec)
		}
		ticker := time.NewTicker(tick)
		defer ticker.Stop()
		nextTick = ticker.C
		batchRemaining = batchSize
	}
	for {
		if count > 0 && stats.Generated >= int64(count) {
			break
		}
		if !deadline.IsZero() && time.Now().After(deadline) {
			break
		}
		if ratePerSec > 0 && batchRemaining == 0 {
			<-nextTick
			batchRemaining = batchSize
		}
		t := g.nextTask(uint64(stats.Generated + 1))
		if g.submit(t) {
			stats.Accepted++
		} else {
			stats.Rejected++
		}
		stats.Generated++
		if ratePerSec > 0 {
			batchRemaining--
		}
	}
	stats.Elapsed = time.Since(start)
	return stats
}

func (g *Generator) nextTask(id uint64) Task {
	cpu := int32(1)
	if g.maxCPU > 1 {
		cpu = int32(g.rnd.Intn(int(g.maxCPU))) + 1
	}
	gpu := int32(0)
	if g.rnd.Intn(100) < g.gpuProb {
		gpu = 1
	}
	net := int32(1)
	if g.maxNet > 1 {
		net = int32(g.rnd.Intn(int(g.maxNet))) + 1
	}
	return Task{ID: id, SubmitTime: time.Now(), Duration: g.defDur, CPUReq: cpu, GPUReq: gpu, NetReq: net}
}
