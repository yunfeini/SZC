// Per-tenant, per-window suspended eligibility. All arms start with the same registered plans.
struct Plan {
  int base, initial, extra;
  double forecast;
};
struct Sample {
  double duration;
  int mask;
};
Plan plans[13];
Sample sampled[4][2][3][13][2]; // independent calibration (0) and service (1)
enum Arm { FROZEN, PASSIVE, TIMER, ACTIVE, STEP, OBSERVE, HYBRID, DEMAND };
const string names[] = {"frozen", "passive", "timer",  "active",
                        "step",   "observe", "hybrid", "demand"};
struct Memory {
  struct Lease {
    int disabled = 0;
    int next[18] = {};
  };
  Arm arm = FROZEN;
  int card = 0, condition = 0, span = 32, wait = 8;
  vector<Lease> lease;
  int revoked = 0, reopened = 0, by_test = 0, executed = 0, probe_ok = 0, probed_failures = 0;
  int phase_hits[3] = {}, phase_misses[3] = {};
  int task_misses[13] = {}, task_tests[13] = {};
  int profile[128];
  vector<int> owner;
  int phase_at(int tick) const { return ((tick - 1) / span) % 3; }
  bool queries() const { return arm == ACTIVE || arm == STEP || arm == HYBRID || arm == DEMAND; }
  void allow(Lease &l, int bits) {
    reopened += __builtin_popcount(bits & l.disabled);
    l.disabled &= ~bits;
  }
  void prepare_views(Queue &z, const vector<int> &users, int tick) {
    owner = users;
    for (int i = 0; i < z.n; i++) {
      int u = users[i], f = profile[i] = z.profile[i];
      z.profile[i] = i;
      if (u >= int(lease.size()))
        lease.resize(u + 1);
      auto &l = lease[u];
      const auto &p = plans[f];
      int due = 0;
      for (int r = l.disabled; r; r &= r - 1) {
        int j = __builtin_ctz(r);
        if (l.next[j] <= tick)
          due |= 1 << j;
      }
      if (arm == TIMER)
        allow(l, due);
      for (int q = 0; q < 3; q++)
        pub[1][i][q] = {p.initial & ~l.disabled, 0, 0};
      if (queries() && due) {
        assert(!(due & ~p.extra));
        pub[1][i][f == 2 ? 2 : 0].pred = due;
        pub[1][i][f == 2 ? 2 : 0].forecast = p.forecast;
      }
    }
  }
  Action restore(Batch &b, int tick, int trial, double balance) {
    Action a;
    if (!queries() || balance < 16 || b.pool.empty() || b.net.start.free.none())
      return a;
    a.initial = a.chosen = b.solve(arm == STEP, 8.).keys;
    if (a.chosen.empty())
      return a;
    a.mode = "probe";
    for (Key k : a.chosen) {
      int i = k.id, f = profile[i];
      auto &l = lease[owner[i]];
      int wanted = pub[1][i][k.q].pred;
      assert(wanted && !(wanted & ~l.disabled));
      if (arm == DEMAND) {
        // Expose only for the current match. Persist on a successful real assignment.
        a.mode = "real";
        a.valid.push_back(k);
        measured[trial][1][i][k.q].actual = wanted;
        continue;
      }
      // Reveal calibration only for a paid key, after selection. Never inspect service here.
      auto sample = sampled[card][condition][phase_at(tick)][f][0];
      ++task_tests[f];
      a.charge += min(8., sample.duration);
      a.stale += sample.duration > 8.;
      int yes = sample.duration <= 8 ? (wanted & sample.mask) : 0;
      for (int r = wanted; r; r &= r - 1)
        l.next[__builtin_ctz(r)] = tick + wait + 1;
      if (yes) {
        ++probe_ok;
        by_test += __builtin_popcount(yes);
        allow(l, yes);
        a.valid.push_back(k);
        measured[trial][1][i][k.q].actual = yes;
      }
    }
    assert(a.charge <= 16 && a.chosen.size() <= 2);
    return a;
  }
  bool settle(int i, int j, int tick, const Action &a, int trial) {
    int f = profile[i], phase = phase_at(tick);
    int bit = 1 << j;
    const Plan &p = plans[f];
    assert(p.initial & bit);
    if (!(p.extra & bit))
      return true;
    ++executed;
    // A completed assignment can update later decisions; it cannot alter the matching just committed.
    auto &l = lease[owner[i]];
    int valid = sampled[card][condition][phase][f][1].mask;
    if (valid & bit) {
      ++phase_hits[phase];
      if (arm == DEMAND)
        allow(l, bit);
      if (arm == OBSERVE || arm == HYBRID)
        allow(l, p.extra & valid);
      return true;
    }
    ++task_misses[f];
    ++phase_misses[phase];
    for (auto k : a.valid)
      if (k.id == i && (measured[trial][1][i][k.q].actual & bit))
        ++probed_failures;
    if (arm != FROZEN) {
      int bits = p.extra & ((1 << (j + 1)) - 1) & (63 << (j / 6 * 6));
      revoked += __builtin_popcount(bits & ~l.disabled);
      l.disabled |= bits;
      for (int r = bits; r; r &= r - 1)
        l.next[__builtin_ctz(r)] = tick + wait + 1;
    }
    return false;
  }
};
