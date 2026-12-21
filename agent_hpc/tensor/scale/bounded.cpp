// Same visible graph and tie breaks as search.cpp. No access to the reply table.
#define SZC_BOUNDED
#include "search.cpp"
#include <sstream>

struct Bounded : Controller {
  struct Cap {
    int rows = 0, entry = 0, exit = 0;
  };
  vector<Cap> caps;
  int ceiling;
  long long tested = 0;
  // Unsuccessful roots without an intervening augmentation can share a visited set.
  int gain() {
    Matching m = net.start;
    net.seen.reset();
    for (int i = 0; i < net.r && m.free.any(); i++)
      if (m.left[i] < 0 && net.dfs(i, m)) {
        m.score++;
        net.seen.reset();
      }
    return m.score - net.start.score;
  }
  void setup() {

    Bits old[Max];
    copy_n(net.base, net.r, old);
    for (auto &p : opts) {
      Cap c;
      for (const auto &z : p.updates) {
        ++c.rows;
        c.entry += net.reached[z.first];
        c.exit += (z.second & net.canExit).any();
        net.base[z.first] |= z.second;
      }
      caps.push_back(c);
    }
    ceiling = gain();
    copy_n(old, net.r, net.base);
    if (!ceiling)
      return;
    for (int i = 0; i < (int)opts.size(); ++i) {
      auto &a = opts[i];
      if (a.enter && a.leave) {
        net.flip(a);
        a.gain = gain();
        net.flip(a);
        auto p = single(i);
        if (p.score() > joint.score())
          joint = p;
      }
    }
  }
  void run(bool greedy_only) {
    setup();
    if (joint.g == ceiling || (greedy_only && joint.a < 0))
      return;
    int fixed = joint.a;
    for (int i = greedy_only ? fixed : 0; i < (greedy_only ? fixed + 1 : (int)opts.size()); ++i)
      for (int j = greedy_only ? 0 : i + 1; j < (int)opts.size(); ++j) {
        auto &a = opts[i], &b = opts[j];
        if (a.id == b.id)
          continue;
        auto x = caps[i], y = caps[j];
        // An augmenting path using only i (or j) is covered by that singleton gain.
        // Each remaining path consumes >=2 distinct changed rows.
        int bound = min({ceiling, x.entry + y.entry, x.exit + y.exit, a.gain + y.rows,
                         b.gain + x.rows, (x.rows + y.rows + a.gain + b.gain) / 2});
        auto p = combine(i, j, bound);
        if (p.score() <= joint.score())
          continue;
        ++tested;
        net.flip(a);
        net.flip(b);
        p.g = gain();
        net.flip(a);
        net.flip(b);
        assert(p.g <= bound);
        if (p.score() > joint.score())
          joint = p;
      }
  }
};
#ifndef SZC_SOLVER_ONLY
int main(int argc, char **argv) {
  assert(argc == 4);
  ifstream table(argv[1]), input(argv[2]);
  ofstream out(argv[3]);
  assert(table && input && out);
  for (auto &m : pub)
    for (auto &row : m)
      for (auto &p : row) {
        int ignored;
        double unused;
        table >> p.base >> p.pred >> p.forecast >> ignored >> unused;
        assert(table);
      }
  out << "epoch,n,menu,keys,pred,tests,decision_us,fast_greedy_keys,fast_greedy_pred,fast_greedy_"
         "tests,fast_greedy_us\n"
      << setprecision(12);
  Queue z;
  while (z.read(input))
    for (int m = 0; m < 2; ++m) {
      auto evaluate = [&](bool greedy_only) {
        auto a = Clock::now();
        Network net;
        net.init(z, m);
        Bounded c{{net}};
        c.prepare(z, m);
        c.run(greedy_only);
        auto b = Clock::now();
        string keys;
        for (int i : {c.joint.a, c.joint.b})
          if (i >= 0) {
            auto &p = c.opts[i];
            keys += (keys.empty() ? "" : "|") + to_string(p.id) + "@" + to_string(p.q);
          }
        ostringstream record;
        record << setprecision(12) << keys << ',' << c.joint.g << ',' << c.tested << ',' << us(a, b);
        return record.str();
      };
      string greedy, exact;
      if (z.t % 2) {
        greedy = evaluate(true);
        exact = evaluate(false);
      } else {
        exact = evaluate(false);
        greedy = evaluate(true);
      }
      out << z.t << ',' << z.n << ',' << (m ? 5 : 2) << ',' << exact << ',' << greedy << '\n';
    }
}
#endif
