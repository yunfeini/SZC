#define SZC_STREAM_LIBRARY
#include <stream/sim.cpp>
int main(int argc, char **argv) {
  sg::Engine engine(&argc, argv);
  assert(argc == 7);
  string root = argv[1], source = argv[2], prefix = argv[6];
  int period = stoi(argv[3]), slots = stoi(argv[4]), rotation = stoi(argv[5]);
  ifstream in(root + "/static.txt"), trace("stream/evidence/" + source + ".txt");
  read_tensor_tables();
  snapshot();
  array<array<int, 13>, 5> masks{};
  double cost[5][13];
  for (int i = 0; i < 13; i++)
    for (int a = 0; a < 5; a++)
      in >> masks[a][i] >> cost[a][i];
  assert(in && trace);
  vector<World> worlds;
  ofstream detail, stats(prefix + ".csv"), persons(prefix + ".users");
  bool audit = source == "pai" && period == 60 && rotation == 0;
  if (audit) {
    detail.open(prefix + ".log");
    detail << setprecision(14)
           << "priority,rule,tick,pending,users,base,action,initial,chosen,cost,credit,assignment\n";
  }
  auto add = [&](Rule rule, string name, int ttl, bool step = false) {
    worlds.emplace_back(rule, 0, 2., period);
    auto &w = worlds.back();
    w.variant = name + "/" + to_string(ttl);
    w.ttl = ttl;
    w.greedy = step;
    if (audit && ((name == "replan") ||
                  (ttl == -1 && (name == "stop" || name == "hint" || name == "refresh" ||
                                 name == "positive" || name == "step_replan")) ||
                  rule == MENU))
      w.log = &detail;
  };
  add(MENU, "menu", 0);
  for (int a = 0; a < 5; a++) {
    add(MENU, a < 2 ? (a ? "offline" : "static8") : "warm" + to_string(a - 2), 0);
    worlds.back().static_masks = &masks[a];
  }
  for (int ttl : {0, 1, 8, 64, -1}) {
    for (Rule r : {STOP, FIXED, REPLAN})
      add(r, labels[r], ttl);
    add(STOP, "step_stop", ttl, true);
    add(REPLAN, "step_replan", ttl, true);
    if (ttl) {
      add(REPLAN, "hint", ttl);
      worlds.back().hints = true;
      add(STOP, "hint_stop", ttl);
      worlds.back().hints = true;
    }
    if (ttl == 0 || ttl == -1) {
      for (Rule r : {FOUR, QUOTA, OUTSIDE})
        add(r, labels[r], ttl);
      if (ttl) {
        for (Rule r : {REPLAN, STOP}) {
          add(r, r == REPLAN ? "refresh" : "refresh_stop", ttl);
          worlds.back().hints = worlds.back().refresh = true;
        }
        add(STOP, "refresh_step", ttl, true);
        worlds.back().hints = worlds.back().refresh = true;
        add(REPLAN, "positive", ttl);
        worlds.back().negative = false;
      }
    }
  }
  int submitted = drive(engine, trace, worlds, period, slots, rotation);
  stats << setprecision(14);
  for (auto &w : worlds) {
    stringstream key;
    key << source << ',' << period << ',' << slots << ',' << rotation << ','
        << w.variant.substr(0, w.variant.find('/')) << ',' << w.ttl;
    double reg = 0;
    int total = 0;
    for (int i = 0; i < int(w.users.size()); i++) {
      auto &u = w.users[i];
      total += u.served + u.lost;
      persons << key.str() << ',' << i << ',' << u.served << ',' << u.lost << '\n';
      if (w.static_masks)
        reg += cost[w.static_masks - masks.data()][(mix(i + 1931) % 13 + rotation) % 13];
    }
    assert(total == submitted);
    stats << key.str() << ',' << submitted << ',' << w.delivered << ',' << w.spent << ',' << reg
          << ',' << w.p95() << ',' << w.ticks << ',' << w.rounds << ',' << w.choices << ',' << w.late
          << ',' << w.changed << ',' << w.wins << ',' << w.selected << ',' << w.hit << ',' << w.pos
          << ',' << w.neg << ',' << w.cached << ',' << w.current << ',' << w.avoided << ','
          << w.retries << ',' << w.expanded << '\n';
  }
}
