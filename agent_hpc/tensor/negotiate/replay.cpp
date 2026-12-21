// Reuse the tested maximum-matching solver; do not link the original CLI.
#define SZC_SOLVER_ONLY
#include "../scale/bounded.cpp"
#include <cmath>
using Bundle = vector<Key>;
struct Record {
  bool fresh;
  double cpu;
  int cpuMask;
  double cpuEst;
  double first;
  int sliceMask;
  double sliceEst;
  double tail;
  int actual;
};
Record measured[3][2][13][3];
enum Phase { DIRECT, FILTER, CPU, SLICE, RESERVE, STATICCPU, SHORTLIST };
const string methods[] = {"direct", "filter", "cpu", "slice", "reserve", "staticcpu", "shortlist"};
struct Update {
  Key k;
  int mask;
  double remaining;
  double spent;
};
struct Proposal {
  Bundle keys;
  int predicted = 0;
};
bool same(Key a, Key b) { return a.id == b.id && a.q == b.q; }
string code(Bundle b) {
  string out;
  for (auto k : b)
    out += (out.empty() ? "" : "|") + to_string(k.id) + "@" + to_string(k.q);
  return out;
}
struct Batch {
  const Queue &z;
  int m;
  Network net;
  vector<Probe> pool;
  Batch(const Queue &z, int m) : z(z), m(m) {
    net.init(z, m);
    Controller c{net};
    c.prepare(z, m);
    pool = move(c.opts);
  }
  Probe replace(Key k, int mask, double cost) {
    assert(!(mask & pub[m][z.profile[k.id]][k.q].base));
    Probe p;
    p.id = k.id;
    p.q = k.q;
    p.cost = cost;
    for (int i : net.owners[k.id]) {
      Bits edges;
      for (int j = z.a[i]; j <= z.b[i]; ++j)
        if (mask & (1 << z.slot[j]))
          edges.set(j);
      if (!edges.any())
        continue;
      p.updates.emplace_back(i, edges);
      p.volume += edges.count();
      p.enter |= net.reached[i];
      p.leave |= (edges & net.canExit).any();
    }
    return p;
  }
  Proposal solve(bool greedy, double ttl, const vector<Update> &received = {},
                 const Bundle &exclude = {}, const Bundle *permit = nullptr) {
    // Never read the hidden table here. An unseen tenant still uses the old forecast.
    Bounded c{{net}};
    for (const auto &p : pool) {
      if (permit && none_of(permit->begin(), permit->end(), [&](Key k) { return same(p, k); }))
        continue;
      if (any_of(exclude.begin(), exclude.end(), [&](Key k) { return k.id == p.id; }))
        continue;
      auto it =
          find_if(received.begin(), received.end(), [&](const Update &u) { return same(u.k, p); });
      if (it == received.end()) {
        if (p.cost <= ttl)
          c.opts.push_back(p);
      } else if (it->mask && it->remaining <= ttl) {
        auto a = replace(p, it->mask, it->remaining);
        if (a.volume)
          c.opts.push_back(move(a));
      }
    }
    c.run(greedy);
    Proposal pick;
    for (int i : {c.joint.a, c.joint.b})
      if (i >= 0)
        pick.keys.push_back(c.opts[i]);
    pick.predicted = c.joint.g;
    return pick;
  }
  Update check(int r, Key k, Phase phase) const {
    auto &f = measured[r][m][z.profile[k.id]][k.q];
    auto &pred = pub[m][z.profile[k.id]][k.q];
    assert(f.cpu > 0);
    if (!f.fresh)
      return {k, 0, 0, f.cpu};
    if (phase == SLICE)
      return {k, f.sliceMask, f.sliceEst, f.cpu + f.first};
    if (phase == CPU || phase == STATICCPU || phase == SHORTLIST)
      return {k, f.cpuMask, f.cpuEst, f.cpu};
    return {k, pred.pred, pred.forecast, f.cpu};
  }
  static double work(const Record &a) { return a.cpu + a.first + a.tail; }
  // Offline upper bound over all publicly registered quota classes, after settlement.
  pair<int, int> limit(int r, double ttl) {
    Bounded b{{net}};
    for (int i = 0; i < z.n; i++)
      for (int q = 0; q < 3; q++) {
        auto &f = measured[r][m][z.profile[i]][q];
        if (f.actual && work(f) <= ttl) {
          auto p = replace({i, q}, f.actual, work(f));
          if (p.volume)
            b.opts.push_back(move(p));
        }
      }
    b.run(false);
    int single = 0;
    for (auto &p : b.opts)
      single = max(single, p.gain);
    return {single, b.joint.g};
  }
  void evaluate(ostream &out, int r, double horizon, double rtt, bool greedy, Phase phase,
                const Proposal &initial, const Proposal &backup, pair<int, int> best) {
    double paid = 0, head = 0, elapsed = 0, ttl = horizon - rtt;
    int refused = 0, expired = 0, discard = 0, kept = 0;
    vector<Update> received;
    Proposal pick = initial;
    if (phase != DIRECT && !initial.keys.empty()) {
      for (Key k : initial.keys) {
        auto u = check(r, k, phase);
        head += min(ttl, u.spent);
        elapsed = max(elapsed, u.spent);
        refused += !u.mask;
        received.push_back(u);
      }
      ttl = max(0., ttl - elapsed - rtt);
      paid = head;
      if (!ttl)
        pick = {};
      else if (phase == SHORTLIST) {
        auto allowed = initial.keys;
        allowed.insert(allowed.end(), backup.keys.begin(), backup.keys.end());
        pick = solve(greedy, ttl, received, {}, &allowed);
      } else if (phase == RESERVE || phase == STATICCPU) {
        // Backup order was computed before seeing the answers; no re-ranking here.
        pick = {};
        for (auto u : received)
          if (u.mask && u.remaining <= ttl && (phase != STATICCPU || replace(u.k, u.mask, 0).volume))
            pick.keys.push_back(u.k);
        for (Key k : backup.keys)
          if (pick.keys.size() < initial.keys.size() && pub[m][z.profile[k.id]][k.q].forecast <= ttl)
            pick.keys.push_back(k);
        pick.predicted = -1;
      } else
        pick = solve(greedy, ttl, received);
    }
    // No use of a pilot or an actual execution result until the respective decision is fixed.
    for (auto u : received) {
      bool continued =
          any_of(pick.keys.begin(), pick.keys.end(), [&](Key k) { return same(k, u.k); });
      kept += continued;
      auto &f = measured[r][m][z.profile[u.k.id]][u.k.q];
      if (!continued && f.actual && work(f) <= horizon - rtt && replace(u.k, f.actual, 0).volume)
        ++discard;
    }
    Probe responses[2];
    int l = 0;
    for (Key k : pick.keys) {
      auto &a = measured[r][m][z.profile[k.id]][k.q];
      double due = work(a);
      for (auto &u : received)
        if (same(k, u.k))
          due -= u.spent;
      assert(a.cpu > 0 && due >= -1e-8);
      paid += min(ttl, due);
      if (due > ttl) {
        expired++;
        continue;
      }
      if (a.actual)
        responses[l++] = replace(k, a.actual, 0);
    }
    int value = net.value(responses[0], responses[1]);
    assert(value <= best.second && paid <= 2 * horizon + 1e-8 && l <= 2);
    out << z.t << ',' << r << ',' << (m ? 5 : 2) << ',' << horizon << ',' << rtt << ','
        << (greedy ? "greedy" : "joint") << ',' << methods[phase] << ',' << net.start.score << ','
        << best.first << ',' << best.second << ',' << code(initial.keys) << ',' << code(pick.keys)
        << ',' << received.size() << ',' << pick.keys.size() << ',' << refused << ',' << kept << ','
        << discard << ',' << expired << ',' << head << ',' << paid << ',' << pick.predicted << ','
        << value << '\n';
  }
};
#ifndef SZC_BATCH_ONLY
int main(int argc, char **argv) {
  assert(argc == 6);
  ifstream table(argv[1]), in(argv[2]), input(argv[3]);
  ofstream out(argv[4]);
  assert(table && in && input && out);
  for (auto &m : pub)
    for (auto &t : m)
      for (auto &p : t) {
        int ignored;
        double unused;
        table >> p.base >> p.pred >> p.forecast >> ignored >> unused;
        assert(table);
      }
  int r, m, j, q;
  while (in >> r >> m >> j >> q) {
    auto &f = measured[r][m][j][q];
    in >> f.fresh >> f.cpu >> f.cpuMask >> f.cpuEst >> f.first >> f.sliceMask >> f.sliceEst >>
        f.tail >> f.actual;
    assert(in);
  }
  out << "epoch,trial,menu,horizon,rtt,solver,phase,base,best1,best2,initial,final,checks,asks,"
         "refused,continued,discard,late,head_s,paid_s,pred,gain\n"
      << setprecision(12);
  Queue z;
  while (z.read(input))
    for (int menu = 0; menu < 2; menu++) {
      bool validation = string(argv[5]) == "validation";
      if (validation && !menu)
        continue;
      vector<Phase> stages = validation ? vector<Phase>{DIRECT, STATICCPU, SHORTLIST, CPU}
                                        : vector<Phase>{DIRECT, FILTER, CPU, SLICE, RESERVE};
      Batch b(z, menu);
      vector<pair<double, double>> times = {{8, 0}};
      if (menu == 1 && string(argv[5]) == "sensitivity")
        times = {{8, 0}, {4, 0}, {12, 0}, {8, .25}, {8, 1}};
      for (auto [h, d] : times) {
        pair<int, int> best[3];
        for (int trial = 0; trial < 3; trial++)
          best[trial] = b.limit(trial, h - d);
        for (bool greedy : {false, true}) {
          auto first = b.solve(greedy, h - d);
          Proposal backup;
          if (!first.keys.empty())
            backup = b.solve(greedy, h - d, {}, first.keys);
          for (int trial = 0; trial < 3; trial++)
            for (Phase p : stages)
              b.evaluate(out, trial, h, d, greedy, p, first, backup, best[trial]);
        }
      }
    }
}
#endif
