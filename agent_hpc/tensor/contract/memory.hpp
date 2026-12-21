struct Plan {
  int base, initial, extra;
  double forecast;
};
struct Sample {
  double duration;
  int mask;
};
Plan plans[13];
Sample sampled[4][2][3][13][2];
enum Contract { RETRY, LIMITED, VERIFIED };
enum Arm { WITHDRAW, ALWAYS, REAL, LAST, BACKOFF, ADAPTIVE, STEP, RETEST };
const string names[] = {"withdraw", "always",   "direct", "last",
                        "backoff",  "adaptive", "step",   "retest"};
struct TenantState {
  int suspended = 0, next[18] = {}, bad[18] = {}, last[18] = {};
  int failures = 0, exposed = 0, certified = 0, tests = 0, direct = 0, denied = 0;
  double paid = 0;
};
struct Memory {
  int card = 0, condition = 0, split = 0, cap = 2;
  Arm arm = REAL;
  vector<TenantState> state;
  int task[128], uid[128], cert[128], tentative[128], verifiedActions = 0, unverifiedActions = 0;
  int profileCount = 0, competitive = 0;
  bool must[128];
  int exposure[128];
  Contract role(int u) const { return Contract((mix(u + 83129) % 3 + split) % 3); }
  bool protect() const { return arm == LAST || arm == ADAPTIVE || arm == STEP; }
  bool backoff() const { return arm == BACKOFF || arm == ADAPTIVE || arm == STEP; }
  int phase(int tick) const { return ((tick - 1) / 32) % 3; }
  // Negative evidence is tenant- and slot-specific. Avoid doubling multiple times in a tick.
  void deny(TenantState &s, int mask, int tick) {
    s.suspended |= mask;
    for (int bits = mask; bits; bits &= bits - 1) {
      int j = __builtin_ctz(bits);
      if (s.last[j] == tick)
        continue;
      s.last[j] = tick;
      int delay = 8 << (backoff() ? min(3, s.bad[j]) : 0);
      s.next[j] = tick + delay + 1;
      s.bad[j]++;
    }
  }
  void prepare_views(Queue &z, const vector<int> &users, int tick, double balance) {
    assert(z.k == 5);
    profileCount = z.n;
    int remaining[128] = {}, overflow[128];
    fill_n(overflow, 128, -1);
    for (int i = 0; i < profileCount; i++) {
      int u = uid[i] = users[i], f = task[i] = z.profile[i];
      z.profile[i] = i;
      if (u >= int(state.size()))
        state.resize(u + 1);
      auto &s = state[u];
      auto const &p = plans[f];
      int b = role(u) == LIMITED ? cap - s.failures : 128;
      assert(b >= 0);
      remaining[i] = b;
      exposure[i] = 0;
      priorFails[i] = s.failures;
      cert[i] = tentative[i] = 0;
      must[i] = role(u) == VERIFIED || arm == ALWAYS || (protect() && role(u) == LIMITED && b == 1);
      int available = 0;
      for (int r = s.suspended; r; r &= r - 1) {
        int j = __builtin_ctz(r);
        if (s.next[j] <= tick)
          available |= 1 << j;
      }
      if (arm == WITHDRAW)
        available = 0;
      int healthy = p.extra & ~s.suspended;
      int base = p.initial & ~p.extra;
      int request = 0;
      if (b) {
        if (!must[i])
          base |= healthy;
        request = available | (must[i] ? healthy : 0);
        if ((must[i] || arm == RETEST) && balance < 16)
          request = 0;
      }
      for (auto &entry : pub[1][i])
        entry = {base, 0, 0};
      pub[1][i][f == 2 ? 2 : 0] = {base, request, p.forecast};
    }
    // At K=5 the rows of a tenant have identical neighborhoods. Reserve at most b rows.
    // Overflow rows still compete for all uncontested original options.
    for (int j = 0; j < z.r; j++) {
      assert(z.a[j] == 0 && z.b[j] == 4);
      int i = z.owner[j], f = task[i];
      if (!plans[f].extra || role(uid[i]) != LIMITED || cap == state[uid[i]].failures)
        continue;
      if (remaining[i] > 0) {
        remaining[i]--;
        continue;
      }
      if (overflow[i] < 0) {
        int v = overflow[i] = z.n++;
        assert(v < 128);
        z.profile[v] = v;
        uid[v] = uid[i];
        task[v] = f;
        cert[v] = tentative[v] = 0;
        must[v] = false;
        for (auto &entry : pub[1][v])
          entry = {plans[f].initial & ~plans[f].extra, 0, 0};
      }
      z.owner[j] = overflow[i];
    }
  }
  Action decide(Batch &b, int tick, int trial) {
    Action a;
    if (b.pool.empty() || b.net.start.free.none())
      return a;
    competitive += b.pool.size() > 2;
    a.initial = a.chosen = b.solve(arm == STEP, 8.).keys;
    if (a.chosen.empty())
      return a;
    string codes;
    for (auto k : a.chosen) {
      int i = k.id, f = task[i], u = uid[i];
      assert(i < profileCount);
      auto &s = state[u];
      int wanted = pub[1][i][k.q].pred;
      assert(wanted && !(wanted & ~plans[f].extra));
      int add = wanted;
      if (must[i] || arm == RETEST) {
        codes += "V";
        ++verifiedActions;
        auto sample = sampled[card][condition][phase(tick)][f][0];
        ++s.tests;
        double cost = min(8., sample.duration);
        a.charge += cost;
        s.paid += cost;
        a.stale += sample.duration > 8.;
        add = sample.duration <= 8 ? (wanted & sample.mask) : 0;
        if (!add)
          s.denied++;
        deny(s, wanted & ~add, tick);
        cert[i] = add;
        if (!must[i])
          s.suspended &= ~add;
      } else {
        codes += "D";
        ++unverifiedActions;
        s.direct++;
        tentative[i] = add;
      }
      if (add) {
        a.valid.push_back(k);
        measured[trial][1][i][k.q].actual = add;
      }
    }
    a.mode = codes;
    assert(a.charge <= 16);
    return a;
  }
  bool settle(int i, int j, int tick) {
    int f = task[i], u = uid[i], bit = 1 << j;
    assert(plans[f].initial & bit);
    if (!(plans[f].extra & bit))
      return true;
    assert(i < profileCount);
    auto &s = state[u];
    if (role(u) == LIMITED)
      assert(++exposure[i] <= cap - priorFails[i]);
    if (role(u) == VERIFIED || must[i])
      assert(cert[i] & bit);
    s.exposed++;
    s.certified += bool(cert[i] & bit);
    bool ok = sampled[card][condition][phase(tick)][f][1].mask & bit;
    if (ok) {
      s.bad[j] = 0;
      if ((cert[i] | tentative[i]) & bit)
        s.suspended &= ~bit;
    } else {
      ++s.failures;
      if (role(u) == LIMITED)
        assert(s.failures <= cap);
      int mask = plans[f].extra & ((1 << (j + 1)) - 1) & (63 << (j / 6 * 6));
      deny(s, mask, tick);
    }
    return ok;
  }
  int priorFails[128];
};
