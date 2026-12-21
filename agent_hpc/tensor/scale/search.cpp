// Offline cohort benchmark. Input slots are announced together before picking probes.
#include <algorithm>
#include <array>
#include <cassert>
#include <bitset>
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <string>
#include <tuple>
#include <vector>
using namespace std;
using Clock = chrono::steady_clock;
using Bits = bitset<256>;
constexpr int Max = 256;
struct Public {
  int base, pred;
  double forecast;
};
struct Private {
  int extra;
  double delay;
};
Public pub[2][13][3];
Private truth[2][13][3];
struct Queue {
  int t, n, r, k;
  int profile[128], owner[Max], slot[Max], a[Max], b[Max];
  bool read(istream &f) {
    if (!(f >> t >> n >> r >> k))
      return false;
    assert(n <= 128 && r <= Max && k <= Max);
    for (int i = 0; i < n; ++i)
      f >> profile[i];
    for (int i = 0; i < r; ++i)
      f >> owner[i];
    for (int i = 0; i < k; ++i)
      f >> slot[i];
    for (int i = 0; i < r; ++i)
      f >> a[i] >> b[i];
    assert(f.good());
    return true;
  }
};
struct Key {
  int id = -1, q = -1;
};
struct Probe : Key {
  vector<pair<int, Bits>> updates;
  int volume = 0, gain = 0;
  double cost = 0;
  bool enter = false, leave = false;
};
struct Matching {
  int left[Max], right[Max], score = 0;
  Bits free;
};
struct Network {
  int r, k;
  Bits base[Max], canExit;
  Bits reached;
  Matching start;

  vector<array<Bits, 3>> pred;
  vector<array<Bits, 3>> extra;
  vector<vector<int>> owners;
  Bits seen;
  bool dfs(int i, Matching &m) {
    Bits available = base[i] & ~seen;
    auto j = (available & m.free)._Find_first();
    if (j < Max) {
      m.left[i] = j;
      m.right[j] = i;
      m.free.reset(j);
      return true;
    }
    while (available.any()) {
      j = available._Find_first();
      seen.set(j);
      if (dfs(m.right[j], m)) {
        m.left[i] = j;
        m.right[j] = i;
        return true;
      }
      available &= ~seen;
    }
    return false;
  }
  void augment(Matching &m) {
    if (m.free.none())
      return;
    for (int i = 0; i < r; ++i)
      if (m.left[i] < 0) {
        seen.reset();
        if (dfs(i, m)) {
          ++m.score;
          if (m.free.none())
            return;
        }
      }
  }
  void init(const Queue &z, int menu) {
    r = z.r;
    k = z.k;
    fill_n(start.left, Max, -1);
    fill_n(start.right, Max, -1);
    for (int j = 0; j < k; ++j)
      start.free.set(j);
    pred.resize(r);
    owners.resize(z.n);
    for (int i = 0; i < r; ++i) {
      int u = z.owner[i];
      owners[u].push_back(i);
      const auto &p = pub[menu][z.profile[u]];
      for (int j = z.a[i]; j <= z.b[i]; ++j) {
        int bit = 1 << z.slot[j];
        if (p[0].base & bit)
          base[i].set(j);
        for (int q = 0; q < 3; ++q)
          if (p[q].pred & bit)
            pred[i][q].set(j);
      }
    }
    augment(start);
    // Any augmenting path must start in reached and finish through canExit.
    Bits visited;
    for (int i = 0; i < r; ++i)
      if (start.left[i] < 0)
        reached.set(i);
    bool changed;
    do {
      changed = false;
      for (int i = 0; i < r; ++i)
        if (reached[i] && !visited[i]) {
          visited.set(i);
          changed = true;
          for (auto j = base[i]._Find_first(); j < Max; j = base[i]._Find_next(j)) {
            assert(start.right[j] >= 0);
            reached.set(start.right[j]);
          }
        }
    } while (changed);
    canExit = start.free;
    do {
      changed = false;
      for (int j = 0; j < k; ++j)
        if (!canExit[j] && (base[start.right[j]] & canExit).any()) {
          canExit.set(j);
          changed = true;
        }
    } while (changed);
  }
  void reveal(const Queue &z, int menu) {
    extra.resize(r);
    for (int i = 0; i < r; ++i)
      for (int q = 0; q < 3; ++q) {
        auto v = truth[menu][z.profile[z.owner[i]]][q];
        if (!v.extra)
          continue;
        for (int j = z.a[i]; j <= z.b[i]; ++j)
          if (v.extra & (1 << z.slot[j]))
            extra[i][q].set(j);
      }
  }
  Probe make(int u, int q, double cost, bool actual) const {
    Probe p;
    p.id = u;
    p.q = q;
    p.cost = cost;
    for (int i : owners[u]) {
      auto b = actual ? extra[i][q] : pred[i][q];
      if (b.none())
        continue;
      p.volume += b.count();
      p.enter |= reached[i];
      p.leave |= (b & canExit).any();
      p.updates.emplace_back(i, b);
    }
    return p;
  }
  void flip(const Probe &p) {
    for (auto &z : p.updates)
      base[z.first] ^= z.second;
  }
  int value(const Probe &p, const Probe &q) {
    if (!(p.enter || q.enter) || !(p.leave || q.leave))
      return 0;
    flip(p);
    flip(q);
    Matching m = start;
    augment(m);
    flip(p);
    flip(q);
    return m.score - start.score;
  }
};
const Probe emptyProbe;
struct Pick {
  int a = -1, b = -1, g = 0, vol = 0;
  double cost = 0;
  int count() const { return (a >= 0) + (b >= 0); }
  auto score() const { return make_tuple(g, -count(), vol, -cost); }
};
struct Controller {
  Network &net;
  vector<Probe> opts;
  Pick greedy, joint, local, separate, first, gate;
  long long pairs = 0, examined = 0;
  void prepare(const Queue &z, int menu) {
    bool added[128][3] = {};
    for (int i = 0; i < z.r; ++i)
      for (int q = 0; q < 3; ++q) {
        int u = z.owner[i];
        if (added[u][q] || net.pred[i][q].none())
          continue;
        added[u][q] = true;
        auto p = net.make(u, q, pub[menu][z.profile[u]][q].forecast, false);
        opts.push_back(move(p));
      }
  }
  Pick single(int a) const {
    const auto &p = opts[a];
    return {a, -1, p.gain, p.volume, p.cost};
  }
  Pick combine(int a, int b, int g) const {
    return {a, b, g, opts[a].volume + opts[b].volume, opts[a].cost + opts[b].cost};
  }
  void additive() {
    for (int i = 0; i < (int)opts.size(); ++i) {
      if (first.a < 0)
        first = single(i);
      else if (first.b < 0 && opts[first.a].id != opts[i].id)
        first = combine(first.a, i, 0);
    }
    // Keep the best quota per tenant, then order by new edges, cost, original index.
    vector<int> top;
    vector<bool> used(net.owners.size());
    for (int i = 0; i < (int)opts.size(); i++)
      top.push_back(i);
    stable_sort(top.begin(), top.end(), [&](int i, int j) {
      return make_pair(opts[i].volume, -opts[i].cost) > make_pair(opts[j].volume, -opts[j].cost);
    });
    for (int i : top)
      if (!used[opts[i].id]) {
        used[opts[i].id] = true;
        if (local.a < 0)
          local = single(i);
        else {
          local = combine(local.a, i, 0);
          break;
        }
      }
  }
  void singles() {
    for (int i = 0; i < (int)opts.size(); ++i) {
      opts[i].gain = net.value(opts[i], emptyProbe);
      auto x = single(i);
      if (x.score() > greedy.score())
        greedy = x;
    }
    joint = greedy;
    separate = greedy;
  }
  void step() {
    if (greedy.a < 0)
      return;
    int a = greedy.a;
    for (int b = 0; b < (int)opts.size(); ++b) {
      if (opts[a].id == opts[b].id)
        continue;
      auto x = combine(a, b, net.value(opts[a], opts[b]));
      if (x.score() > greedy.score())
        greedy = x;
    }
  }
  void exact() {
    for (int i = 0; i < (int)opts.size(); ++i)
      for (int j = i + 1; j < (int)opts.size(); ++j) {
        const auto &a = opts[i];
        const auto &b = opts[j];
        if (a.id == b.id)
          continue;
        ++pairs;
        auto y = combine(i, j, a.gain + b.gain);
        if (y.score() > separate.score())
          separate = y;
        if (!(a.enter || b.enter) || !(a.leave || b.leave))
          continue;
        ++examined;
        auto x = combine(i, j, net.value(a, b));
        if (x.score() > joint.score())
          joint = x;
      }
    gate = greedy.a < 0 ? joint : greedy;
  }
};
struct Oracle {
  int best1 = 0, best2 = 0, comps = 0, strong = 0;

  void inspect(Network &net, const Queue &z) {
    vector<Probe> hs;
    vector<int> best(z.n);
    for (int u = 0; u < z.n; ++u)
      for (int q = 0; q < 3; ++q) {
        auto p = net.make(u, q, 0, true);
        if (!p.volume)
          continue;
        p.gain = net.value(p, emptyProbe);
        best[u] = max(best[u], p.gain);
        best1 = max(best1, p.gain);
        hs.push_back(move(p));
      }
    best2 = best1;
    bool found[128][128] = {};
    for (int i = 0; i < (int)hs.size(); ++i)
      for (int j = i + 1; j < (int)hs.size(); ++j) {
        auto &a = hs[i];
        auto &b = hs[j];
        if (a.id == b.id)
          continue;
        int g = net.value(a, b);
        best2 = max(best2, g);
        if (g > 0 && !a.gain && !b.gain && !found[a.id][b.id]) {
          found[a.id][b.id] = true;
          ++comps;
          if (!best[a.id] && !best[b.id])
            ++strong;
        }
      }
  }
};
double us(Clock::time_point a, Clock::time_point b) {
  return chrono::duration<double, micro>(b - a).count();
}
#ifndef SZC_BOUNDED
int main(int argc, char **argv) {
  assert(argc == 4);
  ifstream table(argv[1]), input(argv[2]);
  ofstream out(argv[3]);
  assert(table && input && out);
  for (int m = 0; m < 2; ++m)
    for (int i = 0; i < 13; ++i)
      for (int q = 0; q < 3; ++q) {
        auto &p = pub[m][i][q];
        auto &t = truth[m][i][q];
        table >> p.base >> p.pred >> p.forecast >> t.extra >> t.delay;
        assert(table && !(p.base & p.pred) && !(p.base & t.extra));
      }
  out << "epoch,n,menu,base,best1,best2,comps,strong,opts,pairs,examined,common_us,local_us,single_"
         "us,greedy_us,joint_us";
  const vector<string> names = {"first", "local", "separate", "greedy", "gate", "joint"};
  for (auto name : names)
    for (string field : {"keys", "asks", "gain", "comp", "paid", "pred"})
      out << ',' << name << "_" << field;
  out << '\n' << setprecision(12);
  Queue z;
  while (z.read(input))
    for (int m = 0; m < 2; ++m) {
      auto a = Clock::now();
      Network net;
      net.init(z, m);
      Controller c{net};
      c.prepare(z, m);
      auto b = Clock::now();
      c.additive();
      auto d = Clock::now();
      c.singles();
      auto e = Clock::now();
      c.step();
      auto f = Clock::now();
      c.exact();
      auto g = Clock::now();
      net.reveal(z, m);
      Oracle oracle;
      oracle.inspect(net, z);
      out << z.t << ',' << z.n << ',' << (m ? 5 : 2) << ',' << net.start.score << ',' << oracle.best1
          << ',' << oracle.best2 << ',' << oracle.comps << ',' << oracle.strong << ','
          << c.opts.size() << ',' << c.pairs << ',' << c.examined << ',' << us(a, b) << ','
          << us(a, b) + us(b, d) << ',' << us(d, e) << ',' << us(a, b) + us(d, f) << ','
          << us(a, b) + us(d, e) + us(f, g);
      for (auto pick : {c.first, c.local, c.separate, c.greedy, c.gate, c.joint}) {
        array<Probe, 2> hidden;
        string k;
        double cost = 0;
        int j = 0;
        for (int i : {pick.a, pick.b})
          if (i >= 0) {
            auto &v = c.opts[i];
            hidden[j++] = net.make(v.id, v.q, 0, true);
            k += (k.empty() ? "" : "|") + to_string(v.id) + "@" + to_string(v.q);
            cost += min(8., truth[m][z.profile[v.id]][v.q].delay);
          }
        int gain = net.value(hidden[0], hidden[1]);
        bool comp = gain > 0 && j == 2 && !net.value(hidden[0], emptyProbe) &&
                    !net.value(hidden[1], emptyProbe);
        assert(gain <= oracle.best2);
        out << ',' << k << ',' << j << ',' << gain << ',' << comp << ',' << cost << ',' << pick.g;
      }
      out << '\n';
    }
}
#endif
