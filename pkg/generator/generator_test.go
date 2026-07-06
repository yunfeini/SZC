package generator

import (
	"testing"
	"time"
)

func TestGenerateNReturnsSubmitStats(t *testing.T) {
	g := New(func(t Task) bool {
		return t.ID%2 == 0
	}, time.Millisecond, 1, 0, 1)

	st := g.GenerateN(4, 0)
	if st.Generated != 4 || st.Accepted != 2 || st.Rejected != 2 {
		t.Fatalf("unexpected generator stats: %+v", st)
	}
}

func TestGenerateForStopsByDuration(t *testing.T) {
	g := New(func(t Task) bool { return true }, time.Millisecond, 1, 0, 1)

	st := g.GenerateFor(20*time.Millisecond, 1000)
	if st.Generated == 0 {
		t.Fatal("expected some generated tasks")
	}
	if st.Elapsed < 20*time.Millisecond {
		t.Fatalf("expected elapsed duration to reach target, got %s", st.Elapsed)
	}
}
