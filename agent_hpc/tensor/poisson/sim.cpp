#define SZC_STREAM_LIBRARY
#include "../stream/sim.cpp"
int main(int argc, char **argv) {
  sg::Engine engine(&argc, argv);
  assert(argc == 7 || argc == 8);
  bool search = argc == 8, tensor = search && string(argv[7]) == "tensor";
  string dir = argv[1], source = argv[2], prefix = argv[6];
  int period = stoi(argv[3]), slots = stoi(argv[4]), rotation = stoi(argv[5]);
  ifstream input(dir + "/tables.txt"), trace("stream/evidence/" + source + ".txt");
  assert((tensor || input) && trace);
  array<array<int, 13>, 4> masks{};
  array<Acceptance, 4> checks{};
  if (tensor)
    read_tensor_tables();
  else
    for (int i = 0; i < 13; i++) {
      for (int a = 0; a < 4; a++) {
        input >> masks[a][i];
        for (int t = 0; t < 3; t++)
          input >> checks[a][t][i][0];
      }
      for (int q = 0; q < 3; q++) {
        auto &p = pub[1][i][q];
        p.base = masks[0][i];
        input >> p.pred >> p.forecast;
        assert(!(p.base & p.pred));
        for (int t = 0; t < 3; t++) {
          auto &f = measured[t][1][i][q];
          input >> f.fresh >> f.cpu >> f.cpuMask >> f.cpuEst >> f.tail >> f.actual >>
              checks[0][t][i][1 + q];
          assert(input && !(p.base & f.actual) && !(p.base & f.cpuMask));
        }
      }
    }
  ofstream stats(prefix + ".csv"), users(prefix + ".users"), detail;
  bool audit = !search && source == "pai" && period == 60 && rotation == 0;
  if (audit) {
    detail.open(prefix + ".log");
    detail << setprecision(14)
           << "priority,rule,tick,pending,users,base,action,initial,chosen,cost,credit,assignment\n";
  }
  vector<World> worlds;
  auto add = [&](Rule a, string name, int kind) {
    worlds.emplace_back(a, 0, 2., period);
    World &w = worlds.back();
    w.variant = name;
    if (!tensor)
      w.acceptance = &checks[kind];
    if (kind)
      w.static_masks = &masks[kind];
    if (audit)
      w.log = &detail;
  };
  if (search) {
    for (Rule a : {BLIND, REPLAN})
      for (bool g : {false, true}) {
        add(a, labels[a] + (g ? "_greedy" : "_joint"), 0);
        worlds.back().greedy = g;
      }
  } else {
    for (Rule a : {MENU, BLIND, STOP, BACKUP, FIXED, QUOTA, OUTSIDE, FOUR, REPLAN})
      add(a, labels[a], 0);
    add(MENU, "compact", 1);
    add(MENU, "pair", 2);
    add(MENU, "library", 3);
  }
  int submitted = drive(engine, trace, worlds, period, slots, rotation);
  stats << setprecision(14);
  for (auto &w : worlds) {
    stringstream name;
    name << source << ',' << period << ',' << slots << ',' << rotation << ',' << w.variant;
    stats << name.str() << ',' << submitted << ',' << w.delivered << ',' << w.spent << ',' << w.p95()
          << ',' << w.ticks << ',' << w.rounds << ',' << w.choices << ',' << w.late << ','
          << w.changed << ',' << w.failed << ',' << w.wins << ',' << w.selected << ',' << w.hit << ','
          << w.possible << ',' << w.strict << '\n';
    int total = 0;
    for (int i = 0; i < (int)w.users.size(); ++i) {
      auto &u = w.users[i];
      users << name.str() << ',' << i << ',' << u.served << ',' << u.lost << '\n';
      total += u.served + u.lost;
    }
    assert(total == submitted);
  }
}
