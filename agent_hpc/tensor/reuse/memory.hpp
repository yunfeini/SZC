// Only bind table addresses here. Batch::check and ask retain their original observation order.
Public catalog[13][3];
Record records[3][13][3];
void snapshot() {
  for (int i = 0; i < 13; i++)
    for (int q = 0; q < 3; q++) {
      catalog[i][q] = pub[1][i][q];
      for (int t = 0; t < 3; t++)
        records[t][i][q] = measured[t][1][i][q];
    }
}
struct Memory {
  struct Entry {
    int end = 0, mask = 0, hint_end = 0, suggest = 0;
    double estimate = 0;
  };
  int ttl = 0, pos = 0, neg = 0, cached = 0, current = 0, avoided = 0;
  bool negative = true, hints = false, refresh = false;
  int retries = 0, expanded = 0;
  vector<array<Entry, 3>> memo;
  int original[128], prior[128];
  void prepare_views(Queue &z, const vector<int> &users, int tick) {
    for (int i = 0; i < z.n; i++) {
      int u = users[i], f = z.profile[i];
      if (int(memo.size()) <= u)
        memo.resize(u + 1);
      int base = catalog[f][0].base;
      original[i] = base;
      for (auto v : memo[u])
        if (v.end >= tick)
          base |= v.mask;
      prior[i] = base;
      z.profile[i] = i;
      for (int q = 0; q < 3; q++) {
        auto p = catalog[f][q];
        p.base = base;
        const auto &old = memo[u][q];
        if (hints && old.hint_end >= tick) {
          p.pred = old.suggest;
          p.forecast = old.estimate;
        }
        p.pred &= ~base;
        if (old.end >= tick && !(refresh && old.mask)) {
          if (catalog[f][q].pred)
            ++avoided;
          p.pred = 0;
        }
        pub[1][i][q] = p;
        for (int t = 0; t < 3; t++) {
          auto v = records[t][f][q];
          v.actual &= ~base;
          v.cpuMask &= ~base;
          measured[t][1][i][q] = v;
        }
      }
    }
  }
  void remember(const Action &a, const vector<int> &users, int tick, int trial) {
    if (!ttl)
      return;
    int end = ttl < 0 ? 1000000000 : tick + ttl;
    if (refresh) {
      assert(ttl == -1);
      for (auto k : a.chosen)
        if (memo[users[k.id]][k.q].mask)
          retries++;
    }
    // Only plans confirmed within the preparation window can add edges.
    for (auto k : a.valid) {
      auto &e = memo[users[k.id]][k.q];
      if (e.end >= tick) {
        assert(refresh && e.mask);
        expanded++;
      }
      e = {end, e.mask * (e.end >= tick) | measured[trial][1][k.id][k.q].actual};
      pos++;
    }
    if (!negative)
      return;
    // CPU prechecks are always paid in the tested policies, including dropped choices.
    Bundle paid = a.initial;
    for (auto k : a.chosen)
      if (none_of(paid.begin(), paid.end(), [&](Key v) { return same(v, k); }))
        paid.push_back(k);
    double barrier = 0;
    for (auto k : a.initial)
      barrier = max(barrier, measured[trial][1][k.id][k.q].cpu);
    for (auto k : paid) {
      auto &v = measured[trial][1][k.id][k.q];
      assert(v.cpu + barrier <= 8);
      if (v.fresh) {
        auto &h = memo[users[k.id]][k.q];
        if (hints && (h.end < tick || refresh)) {
          h.hint_end = end;
          h.suggest = v.cpuMask;
          h.estimate = v.cpuEst;
        }
        continue;
      }
      auto &e = memo[users[k.id]][k.q];
      assert(e.end < tick);
      e = {end, 0};
      neg++;
    }
  }
  void account(int i, int slot) {
    int bit = 1 << slot;
    if (original[i] & bit)
      return;
    if (prior[i] & bit)
      cached++;
    else
      current++;
  }
};
