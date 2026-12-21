#define SZC_STREAM_LIBRARY
#include <stream/sim.cpp>
int main(int argc, char **argv) {
  sg::Engine engine(&argc, argv);
  assert(argc == 9);
  string src = argv[1], prefix = argv[2];
  int period = stoi(argv[3]), rotation = stoi(argv[4]), gpu = stoi(argv[5]);
  int reserve = stoi(argv[6]), cap = stoi(argv[7]), split = stoi(argv[8]);
  ifstream in("drift/evidence/tables.txt"), trace("stream/evidence/" + src + ".txt");
  for (auto &p : plans)
    in >> p.base >> p.initial >> p.extra >> p.forecast;
  for (auto &g : sampled)
    for (auto &c : g)
      for (auto &ph : c)
        for (auto &f : ph)
          for (auto &v : f) {
            in >> v.duration >> v.mask;
            for (int j = 0; j < 18; j++)
              if (v.duration > (1. - reserve / 100.) * .5 * (1 << (j % 6)))
                v.mask &= ~(1 << j);
          }
  assert(in && trace);
  vector<World> worlds;
  ofstream out(prefix + ".csv"), detail, people(prefix + ".users");
  bool audit = src == "pai" && rotation == 0 && gpu == 0 && split == 0 && cap == 2;
  if (audit) {
    detail.open(prefix + ".log");
    detail << setprecision(14)
           << "priority,rule,tick,pending,users,base,action,initial,chosen,cost,credit,assignment\n";
  }
  for (int c = 0; c < 2; c++) {
    if (cap != 2 && c == 0)
      continue;
    for (auto arm : {WITHDRAW, ALWAYS, REAL, LAST, BACKOFF, ADAPTIVE, STEP, RETEST}) {
      if (cap != 2 && (arm == WITHDRAW || arm == ALWAYS || arm == RETEST || arm == STEP))
        continue;
      worlds.emplace_back(STOP, 0, 2., period);
      auto &w = worlds.back();
      w.arm = arm;
      w.condition = c;
      w.card = gpu;
      w.cap = cap;
      w.split = split;
      w.variant = (c ? "dynamic/" : "fixed/") + names[arm];
      if (audit)
        w.log = &detail;
    }
  }
  int submitted = drive(engine, trace, worlds, period, 5, rotation);
  out << setprecision(14);
  people << setprecision(14);
  for (auto &w : worlds) {
    stringstream key;
    key << src << ',' << period << ',' << rotation << ',' << gpu << ',' << reserve << ',' << cap
        << ',' << split << ',' << (w.condition ? "dynamic" : "fixed") << ',' << names[w.arm];
    int total = 0, fail = 0, blocked = 0, exposed = 0, cert = 0, tests = 0;
    double paid = 0;
    for (int u = 0; u < int(w.users.size()); u++) {
      auto &t = w.users[u];
      total += t.served + t.lost;
      auto s = u < int(w.state.size()) ? w.state[u] : TenantState{};
      auto role = w.role(u);
      assert(role != LIMITED || s.failures <= cap);
      assert(role != VERIFIED || s.exposed == s.certified);
      exposed += s.exposed;
      cert += s.certified;
      fail += s.failures;
      tests += s.tests;
      blocked += role == LIMITED && s.failures == cap;
      paid += s.paid;
      people << key.str() << ',' << u << ',' << role << ',' << t.served << ',' << t.lost << ','
             << s.exposed << ',' << s.certified << ',' << s.failures << ',' << s.tests << ','
             << s.direct << ',' << s.denied << ',' << s.paid << '\n';
    }
    assert(total == submitted && w.failed == fail && tests == w.verifiedActions &&
           abs(paid - w.spent) < 1e-5);
    out << key.str() << ',' << submitted << ',' << w.delivered << ',' << w.p95() << ',' << w.spent
        << ',' << w.ticks << ',' << w.rounds << ',' << tests << ',' << w.unverifiedActions << ','
        << w.late << ',' << exposed << ',' << cert << ',' << fail << ',' << blocked << ','
        << w.selected << ',' << w.competitive << '\n';
  }
}
